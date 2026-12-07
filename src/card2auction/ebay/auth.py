from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

from card2auction.config import Settings

log = logging.getLogger(__name__)

# Broader scopes so Browse / Fulfillment / Account work from the same connect flow
# (aligned with ebay-mcp + flipdesk).
SCOPES = [
    "https://api.ebay.com/oauth/api_scope",
    "https://api.ebay.com/oauth/api_scope/sell.inventory",
    "https://api.ebay.com/oauth/api_scope/sell.account",
    "https://api.ebay.com/oauth/api_scope/sell.fulfillment",
    "https://api.ebay.com/oauth/api_scope/sell.finances",
    "https://api.ebay.com/oauth/api_scope/sell.marketing",
    "https://api.ebay.com/oauth/api_scope/commerce.identity.readonly",
]


@dataclass
class Hosts:
    api: str
    apiz: str
    media: str
    auth: str
    web: str

    @classmethod
    def from_settings(cls, settings: Settings) -> Hosts:
        env = ".sandbox" if settings.ebay_sandbox else ""
        return cls(
            api=f"https://api{env}.ebay.com",
            apiz=f"https://apiz{env}.ebay.com",
            media=f"https://apim{env}.ebay.com",
            auth=f"https://auth{env}.ebay.com",
            web="https://sandbox.ebay.com" if settings.ebay_sandbox else "https://www.ebay.com",
        )


class EbayAuth:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.hosts = Hosts.from_settings(settings)
        self._access: str | None = None
        self._expires_at = 0.0

    def keyset_ok(self) -> bool:
        s = self.settings
        return bool(s.ebay_app_id and s.ebay_cert_id and s.ebay_ru_name)

    def policies_ok(self) -> bool:
        s = self.settings
        return bool(
            s.ebay_fulfillment_policy_id
            and s.ebay_payment_policy_id
            and s.ebay_return_policy_id
            and s.ebay_location_key
        )

    def authorize_url(self, state: str = "card2auction") -> str:
        q = urlencode(
            {
                "client_id": self.settings.ebay_app_id,
                "redirect_uri": self.settings.ebay_ru_name,
                "response_type": "code",
                "scope": " ".join(SCOPES),
                "state": state,
            }
        )
        return f"{self.hosts.auth}/oauth2/authorize?{q}"

    def _basic(self) -> str:
        raw = f"{self.settings.ebay_app_id}:{self.settings.ebay_cert_id}".encode()
        return base64.b64encode(raw).decode()

    async def exchange_code(self, code: str) -> str:
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.settings.ebay_ru_name,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                f"{self.hosts.api}/identity/v1/oauth2/token",
                headers={
                    "Authorization": f"Basic {self._basic()}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data=data,
            )
            r.raise_for_status()
            body = r.json()
        refresh = body["refresh_token"]
        self._access = body["access_token"]
        self._expires_at = time.time() + int(body.get("expires_in", 7200)) - 300
        self.settings.ebay_refresh_token = refresh
        return refresh

    async def access_token(self) -> str:
        if self._access and time.time() < self._expires_at:
            return self._access
        if not self.settings.ebay_refresh_token:
            raise RuntimeError("EBAY_REFRESH_TOKEN missing — connect eBay first")
        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.settings.ebay_refresh_token,
            "scope": " ".join(SCOPES),
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                f"{self.hosts.api}/identity/v1/oauth2/token",
                headers={
                    "Authorization": f"Basic {self._basic()}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data=data,
            )
            r.raise_for_status()
            body = r.json()
        self._access = body["access_token"]
        self._expires_at = time.time() + int(body.get("expires_in", 7200)) - 300
        return self._access

    async def health(self) -> tuple[bool, str]:
        if not self.keyset_ok():
            return False, "missing EBAY_APP_ID / EBAY_CERT_ID / EBAY_RU_NAME"
        if not self.settings.ebay_refresh_token:
            return False, "not connected — open /ebay/connect"
        try:
            token = await self.access_token()
            return True, f"token ok ({'sandbox' if self.settings.ebay_sandbox else 'production'}) len={len(token)}"
        except Exception as exc:  # noqa: BLE001
            return False, f"token refresh failed: {exc}"
