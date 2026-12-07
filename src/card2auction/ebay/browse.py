from __future__ import annotations

import base64
import mimetypes
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.client import EbayHttp
from card2auction.models import CardIdentity

SPORT_CATEGORY = "261328"


@dataclass
class CompSummary:
    query: str
    count: int
    min_price: float | None
    median_price: float | None
    max_price: float | None
    items: list[dict[str, Any]]


class EbayBrowse:
    """Buy Browse API — comps / research (from ebay-mcp patterns)."""

    def __init__(self, auth: EbayAuth) -> None:
        self.auth = auth
        self.http = EbayHttp(auth)

    def _search_url(self, path: str, params: dict[str, str]) -> str:
        return f"{self.auth.hosts.api}{path}?{urlencode(params)}"

    @staticmethod
    def query_from_identity(identity: CardIdentity) -> str:
        parts = [
            identity.year,
            identity.brand or identity.set_name,
            identity.player_full,
            identity.card_number,
            identity.sport.value,
            "card",
        ]
        return " ".join(str(p) for p in parts if p)

    async def search_by_keyword(
        self,
        query: str,
        *,
        category_id: str = SPORT_CATEGORY,
        limit: int = 50,
        filter_expr: str | None = None,
    ) -> dict[str, Any]:
        params = {"q": query, "limit": str(limit), "category_ids": category_id}
        if filter_expr:
            params["filter"] = filter_expr
        return await self.http.request(
            "GET",
            self._search_url("/buy/browse/v1/item_summary/search", params),
        )

    async def search_by_image(
        self,
        image_path: Path,
        *,
        category_id: str = SPORT_CATEGORY,
        limit: int = 20,
    ) -> dict[str, Any]:
        mime = mimetypes.guess_type(image_path.name)[0] or "image/jpeg"
        raw = image_path.read_bytes()
        b64 = base64.b64encode(raw).decode("ascii")
        body: dict[str, Any] = {"image": b64}
        # Browse accepts category_ids as query param on some envs; keep in body too
        params = {"limit": str(limit), "category_ids": category_id}
        url = self._search_url("/buy/browse/v1/item_summary/search_by_image", params)
        return await self.http.request("POST", url, json=body, timeout=120.0)

    async def get_item(self, item_id: str) -> dict[str, Any]:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/buy/browse/v1/item/{item_id}",
        )

    @staticmethod
    def summarize(query: str, payload: dict[str, Any], *, top: int = 12) -> CompSummary:
        items = payload.get("itemSummaries") or []
        prices: list[float] = []
        slim: list[dict[str, Any]] = []
        for it in items[:top]:
            price = None
            pv = (it.get("price") or {}).get("value")
            if pv is not None:
                try:
                    price = float(pv)
                    prices.append(price)
                except (TypeError, ValueError):
                    price = None
            slim.append(
                {
                    "title": it.get("title"),
                    "price": price,
                    "currency": (it.get("price") or {}).get("currency"),
                    "condition": it.get("condition"),
                    "itemWebUrl": it.get("itemWebUrl"),
                    "itemId": it.get("itemId"),
                }
            )
        return CompSummary(
            query=query,
            count=len(items),
            min_price=min(prices) if prices else None,
            median_price=float(statistics.median(prices)) if prices else None,
            max_price=max(prices) if prices else None,
            items=slim,
        )

    async def comps_for_identity(self, identity: CardIdentity) -> CompSummary:
        query = self.query_from_identity(identity)
        payload = await self.search_by_keyword(query)
        return self.summarize(query, payload)
