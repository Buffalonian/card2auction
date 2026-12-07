from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.errors import EbayError, format_ebay_error

log = logging.getLogger(__name__)


class EbayHttp:
    """Shared authenticated REST helper (retry on 429/5xx)."""

    def __init__(self, auth: EbayAuth) -> None:
        self.auth = auth

    def headers(self, token: str, *, marketplace: str | None = None) -> dict[str, str]:
        market = marketplace or self.auth.settings.ebay_marketplace
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Content-Language": "en-US",
            "X-EBAY-C-MARKETPLACE-ID": market,
        }

    async def request(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        ok: tuple[int, ...] = (200, 201, 204),
        timeout: float = 60.0,
        retries: int = 3,
    ) -> Any:
        token = await self.auth.access_token()
        last_text = ""
        last_status = 0
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(retries + 1):
                r = await client.request(
                    method,
                    url,
                    headers=self.headers(token),
                    json=json,
                    params=params,
                )
                last_status = r.status_code
                last_text = r.text
                if r.status_code in (429,) or r.status_code >= 500:
                    await asyncio.sleep(2**attempt)
                    token = await self.auth.access_token()
                    continue
                if r.status_code not in ok:
                    payload: Any
                    try:
                        payload = r.json()
                    except Exception:  # noqa: BLE001
                        payload = last_text
                    raise EbayError(
                        format_ebay_error(payload, f"eBay {method} {url} → {r.status_code}"),
                        status=r.status_code,
                        body=last_text[:2000],
                        payload=payload,
                    )
                if r.status_code == 204 or not r.content:
                    return {}
                try:
                    return r.json()
                except Exception:  # noqa: BLE001
                    return {}
        raise EbayError(
            f"eBay {method} {url} failed after retries ({last_status})",
            status=last_status,
            body=last_text[:2000],
        )
