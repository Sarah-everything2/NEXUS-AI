
"""Read-only NFT collection intelligence.

OpenSea API access is optional and requires OPENSEA_API_KEY.
No purchasing, selling, wallet signing, or transaction execution.
"""

from __future__ import annotations

import os
import requests


BASE_URL = "https://api.opensea.io/api/v2"


class NFTProviderError(RuntimeError):
    pass


class OpenSeaAdapter:
    def __init__(self, api_key=None, timeout=15):
        self.api_key = api_key or os.getenv("OPENSEA_API_KEY")
        self.timeout = timeout

    def _get(self, path):
        if not self.api_key:
            raise NFTProviderError("OPENSEA_API_KEY is not configured.")

        response = requests.get(
            BASE_URL + path,
            headers={"x-api-key": self.api_key},
            timeout=self.timeout,
        )

        if response.status_code == 429:
            raise NFTProviderError("OpenSea rate limit reached.")

        response.raise_for_status()
        return response.json()

    def collection_stats(self, slug):
        if not isinstance(slug, str) or not slug.strip():
            raise ValueError("A valid collection slug is required.")

        data = self._get(
            "/collections/" + requests.utils.quote(slug.strip(), safe="")
            + "/stats"
        )

        stats = data.get("total", data)

        return {
            "collection": slug.strip(),
            "floor_price": stats.get("floor_price"),
            "volume": stats.get("volume"),
            "sales": stats.get("sales"),
            "num_owners": stats.get("num_owners"),
            "source": "opensea",
            "execution": False,
        }

    def collection(self, slug):
        if not isinstance(slug, str) or not slug.strip():
            raise ValueError("A valid collection slug is required.")

        data = self._get(
            "/collections/" + requests.utils.quote(slug.strip(), safe="")
        )

        return {
            "collection": slug.strip(),
            "data": data,
            "source": "opensea",
            "execution": False,
        }


def analyze_collection_stats(stats):
    """Return descriptive market observations, not price predictions."""

    floor = stats.get("floor_price")
    volume = stats.get("volume")
    sales = stats.get("sales")

    warnings = []

    if floor is None:
        warnings.append("FLOOR_PRICE_UNAVAILABLE")

    if volume is None:
        warnings.append("VOLUME_UNAVAILABLE")

    if sales is None:
        warnings.append("SALES_COUNT_UNAVAILABLE")

    return {
        "status": "NFT_COLLECTION_ANALYSIS",
        "collection": stats.get("collection"),
        "floor_price": floor,
        "volume": volume,
        "sales": sales,
        "owners": stats.get("num_owners"),
        "warnings": warnings,
        "investment_guarantee": False,
        "purchase_execution": False,
        "sale_execution": False,
    }
