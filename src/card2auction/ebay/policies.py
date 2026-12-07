from __future__ import annotations

from typing import Any

from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.client import EbayHttp


class EbayPolicies:
    """Sell Account + inventory location helpers (from ebay-mcp / cardloader)."""

    def __init__(self, auth: EbayAuth) -> None:
        self.auth = auth
        self.http = EbayHttp(auth)

    @property
    def marketplace(self) -> str:
        return self.auth.settings.ebay_marketplace

    async def get_fulfillment_policies(self) -> dict[str, Any]:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/account/v1/fulfillment_policy",
            params={"marketplace_id": self.marketplace},
        )

    async def get_payment_policies(self) -> dict[str, Any]:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/account/v1/payment_policy",
            params={"marketplace_id": self.marketplace},
        )

    async def get_return_policies(self) -> dict[str, Any]:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/account/v1/return_policy",
            params={"marketplace_id": self.marketplace},
        )

    async def get_locations(self) -> dict[str, Any]:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/inventory/v1/location",
        )

    async def summary(self) -> dict[str, Any]:
        """Compact policy/location list for the ops monitor."""
        out: dict[str, Any] = {
            "configured": {
                "fulfillment_policy_id": self.auth.settings.ebay_fulfillment_policy_id or None,
                "payment_policy_id": self.auth.settings.ebay_payment_policy_id or None,
                "return_policy_id": self.auth.settings.ebay_return_policy_id or None,
                "location_key": self.auth.settings.ebay_location_key or None,
            },
            "policies_ok": self.auth.policies_ok(),
            "fulfillment": [],
            "payment": [],
            "return": [],
            "locations": [],
            "error": None,
        }
        try:
            ful = await self.get_fulfillment_policies()
            pay = await self.get_payment_policies()
            ret = await self.get_return_policies()
            loc = await self.get_locations()
            out["fulfillment"] = [
                {"id": p.get("fulfillmentPolicyId"), "name": p.get("name")}
                for p in (ful.get("fulfillmentPolicies") or [])
            ]
            out["payment"] = [
                {"id": p.get("paymentPolicyId"), "name": p.get("name")}
                for p in (pay.get("paymentPolicies") or [])
            ]
            out["return"] = [
                {"id": p.get("returnPolicyId"), "name": p.get("name")}
                for p in (ret.get("returnPolicies") or [])
            ]
            out["locations"] = [
                {
                    "key": L.get("merchantLocationKey"),
                    "name": (L.get("name") or L.get("location") or {}).get("name")
                    if isinstance(L.get("location"), dict)
                    else L.get("name"),
                }
                for L in (loc.get("locations") or [])
            ]
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)
        return out
