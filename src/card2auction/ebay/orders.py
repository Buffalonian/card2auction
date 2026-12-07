from __future__ import annotations

from typing import Any

from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.client import EbayHttp


class EbayOrders:
    """Sell Fulfillment API (from ebay-mcp)."""

    def __init__(self, auth: EbayAuth) -> None:
        self.auth = auth
        self.http = EbayHttp(auth)

    async def get_orders(
        self,
        *,
        limit: int = 50,
        filter_expr: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if filter_expr:
            params["filter"] = filter_expr
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/fulfillment/v1/order",
            params=params,
        )

    async def get_order(self, order_id: str) -> dict[str, Any]:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/fulfillment/v1/order/{order_id}",
        )

    async def create_shipping_fulfillment(
        self,
        order_id: str,
        *,
        line_items: list[dict[str, Any]],
        tracking_number: str,
        shipping_carrier_code: str = "USPS",
    ) -> dict[str, Any]:
        body = {
            "lineItems": line_items,
            "trackingNumber": tracking_number,
            "shippingCarrierCode": shipping_carrier_code,
        }
        return await self.http.request(
            "POST",
            f"{self.auth.hosts.api}/sell/fulfillment/v1/order/{order_id}/shipping_fulfillment",
            json=body,
        )
