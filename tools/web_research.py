import socket
import ipaddress
import asyncio
import ssl

import httpx
import httpcore
from httpcore._backends.anyio import AnyIOBackend
from bs4 import BeautifulSoup
from urllib.parse import urlparse


MAX_CONTENT_SIZE = 500_000
MAX_TEXT_LENGTH = 10_000
ALLOWED_PORT = 443

class PinnedNetworkBackend(AnyIOBackend):
    """Connect only to validated public IP addresses."""

    async def connect_tcp(
        self,
        host,
        port,
        timeout=None,
        local_address=None,
        socket_options=None,
    ):
        if port != ALLOWED_PORT:
            raise httpcore.ConnectError(
                "Only HTTPS port 443 is permitted."
            )

        hostname = host.strip("[]").rstrip(".")

        try:
            addresses = [ipaddress.ip_address(hostname)]
        except ValueError:
            try:
                loop = asyncio.get_running_loop()
                results = await loop.getaddrinfo(
                    hostname,
                    port,
                    type=socket.SOCK_STREAM,
                )
                addresses = list(dict.fromkeys(
                    ipaddress.ip_address(
                        item[4][0].split("%")[0]
                    )
                    for item in results
                ))
            except (OSError, ValueError) as exc:
                raise httpcore.ConnectError(
                    "DNS resolution failed or returned invalid addresses."
                ) from exc

        if not addresses:
            raise httpcore.ConnectError(
                "DNS returned no addresses."
            )

        # Reject mixed public/private DNS responses as well.
        if any(not address.is_global for address in addresses):
            raise httpcore.ConnectError(
                "Private or restricted network destination rejected."
            )

        last_error = None

        for address in addresses:
            try:
                return await super().connect_tcp(
                    str(address),
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except Exception as exc:
                last_error = exc

        raise httpcore.ConnectError(
            "Unable to connect to validated public addresses."
        ) from last_error


def _check_pinned_transport_compatibility():
    """Fail closed when the pinned transport dependencies change."""
    expected_httpx = "0.28.1"
    expected_httpcore = "1.0.9"

    if (
        httpx.__version__ != expected_httpx
        or httpcore.__version__ != expected_httpcore
    ):
        raise RuntimeError(
            "DNS-pinned web transport dependency mismatch. "
            f"Expected HTTPX {expected_httpx} and HTTPCore "
            f"{expected_httpcore}; found HTTPX {httpx.__version__} "
            f"and HTTPCore {httpcore.__version__}. "
            "Web research is disabled until compatibility is reviewed."
        )


class PinnedAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """HTTPX transport with a DNS-pinned HTTPCore connection pool."""

    def __init__(self):
        _check_pinned_transport_compatibility()

        super().__init__(
            verify=True,
            trust_env=False,
            retries=0,
            limits=httpx.Limits(
                max_connections=10,
                max_keepalive_connections=0,
            ),
        )

        # HTTPX 0.28.1 / HTTPCore 1.0.9.
        # The original request hostname remains available to HTTPCore
        # for TLS SNI and certificate hostname verification.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(),
            max_connections=10,
            max_keepalive_connections=0,
            keepalive_expiry=0,
            http1=True,
            http2=False,
            network_backend=PinnedNetworkBackend(),
        )



def validate_url(url):
    if not isinstance(url, str):
        raise ValueError("A valid website URL is required.")

    parsed = urlparse(url)

    if parsed.scheme.lower() != "https":
        raise ValueError("Only HTTPS websites are currently permitted.")

    if not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Invalid website address.")

    try:
        port = parsed.port
    except ValueError as error:
        raise ValueError("Invalid website port.") from error

    if port not in (None, ALLOWED_PORT):
        raise ValueError("Only HTTPS port 443 is permitted.")

    hostname = parsed.hostname.rstrip(".").lower()

    if not hostname or hostname == "localhost" or hostname.endswith(".localhost"):
        raise ValueError("Local addresses are prohibited.")

    try:
        # Handle IP-literal URLs without relying on DNS.
        try:
            literal_ip = ipaddress.ip_address(hostname)
            addresses = [literal_ip]
        except ValueError:
            resolved = socket.getaddrinfo(
                hostname, ALLOWED_PORT, type=socket.SOCK_STREAM
            )
            addresses = [
                ipaddress.ip_address(item[4][0])
                for item in resolved
            ]

        if not addresses:
            raise ValueError("Website address could not be resolved.")

        # Reject the hostname if ANY returned address is non-public.
        for address in addresses:
            if not address.is_global:
                raise ValueError(
                    "Private or restricted network addresses are prohibited."
                )

    except socket.gaierror as error:
        raise ValueError("Website address could not be resolved.") from error

    return parsed


async def fetch_page(url):
    parsed = validate_url(url)

    timeout = httpx.Timeout(20.0)

    # Do not inherit proxy settings from the host environment.
    transport = PinnedAsyncHTTPTransport()

    async with httpx.AsyncClient(
        transport=transport,
        timeout=timeout,
        follow_redirects=False,
        trust_env=False,
    ) as client:

        # Stream the response so oversized pages are rejected before
        # the complete response body is buffered in memory.
        async with client.stream(
            "GET",
            url,
            headers={"User-Agent": "NEXUS-AI/0.2"},
        ) as response:

            if response.is_redirect:
                raise ValueError("Redirects are not permitted.")

            response.raise_for_status()

            content_type = response.headers.get("content-type", "")
            if "text/html" not in content_type.lower():
                raise ValueError("Only HTML webpages are supported.")

            content_length = response.headers.get("content-length")
            if content_length:
                try:
                    if int(content_length) > MAX_CONTENT_SIZE:
                        raise ValueError(
                            "Webpage exceeds the 500 KB limit."
                        )
                except ValueError as error:
                    if "exceeds" in str(error):
                        raise
                    raise ValueError("Invalid webpage content length.") from error

            body = bytearray()

            async for chunk in response.aiter_bytes():
                body.extend(chunk)
                if len(body) > MAX_CONTENT_SIZE:
                    raise ValueError("Webpage exceeds the 500 KB limit.")

            encoding = response.encoding or "utf-8"
            html = bytes(body).decode(encoding, errors="replace")

        soup = BeautifulSoup(html, "html.parser")

        for element in soup([
            "script", "style", "nav", "footer",
            "header", "iframe", "form",
        ]):
            element.decompose()

        title = (
            soup.title.get_text(strip=True)
            if soup.title else "No title"
        )

        text = soup.get_text(separator=" ", strip=True)

        return {
            "url": str(parsed.geturl()),
            "title": title,
            "content": text[:MAX_TEXT_LENGTH],
            "status": "SUCCESS",
        }


if __name__ == "__main__":
    print("NEXUS AI WEB RESEARCH ENGINE")
    print("----------------------------")
    print("HTTPS only: ENABLED")
    print("Private address checks: ENABLED")
    print("Redirects: BLOCKED")
    print("Streaming content limit:", MAX_CONTENT_SIZE)
    print("Status: READY")
