import re

SECRET_PATTERNS = [
    re.compile(
        r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret)\b"
        r"(\s*[:=]\s*)([^\s,;]+)"
    ),
    re.compile(r"(?i)\b(bearer)\s+([a-z0-9._~+/=-]+)"),
    re.compile(
        r"(?is)-----BEGIN [A-Z ]*PRIVATE KEY-----.*?"
        r"-----END [A-Z ]*PRIVATE KEY-----"
    ),
]

SENSITIVE_KEY_PARTS = (
    "password",
    "token",
    "secret",
    "apikey",
    "accesskey",
    "privatekey",
    "credential",
    "authorization",
)


def _sensitive_key(key):
    normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
    return any(part in normalized for part in SENSITIVE_KEY_PARTS)


def redact(value):
    if isinstance(value, dict):
        return {
            str(key): (
                "[REDACTED]" if _sensitive_key(key) else redact(item)
            )
            for key, item in value.items()
        }

    if isinstance(value, list):
        return [redact(item) for item in value]

    if isinstance(value, tuple):
        return tuple(redact(item) for item in value)

    if isinstance(value, str):
        for pattern in SECRET_PATTERNS:
            if pattern.pattern.startswith("(?i)\\b(bearer)"):
                value = pattern.sub(
                    lambda match: match.group(1) + " [REDACTED]",
                    value,
                )
            elif "PRIVATE KEY" in pattern.pattern:
                value = pattern.sub("[REDACTED PRIVATE KEY]", value)
            else:
                value = pattern.sub(
                    lambda match: (
                        match.group(1) + match.group(2) + "[REDACTED]"
                    ),
                    value,
                )
        return value

    return value
