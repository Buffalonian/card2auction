from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import httpx

from card2auction.config import Settings
from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.client import EbayHttp
from card2auction.ebay.errors import EbayError, format_ebay_error
from card2auction.models import CardIdentity

log = logging.getLogger(__name__)

SPORT_CATEGORY = "261328"
# Ungraded sports Near Mint descriptor (same IDs cardloader uses)
CONDITION = "USED_VERY_GOOD"
CONDITION_DESCRIPTOR = {
    "name": "40001",
    "values": [{"content": "400010"}],
}


@dataclass
class ListingResult:
    sku: str
    offer_id: str
    listing_id: str


class EbayAuctionClient:
    def __init__(self, settings: Settings, auth: EbayAuth) -> None:
        self.settings = settings
        self.auth = auth
        self.http = EbayHttp(auth)

    async def upload_image(self, path: Path) -> str:
        token = await self.auth.access_token()
        data = path.read_bytes()
        async with httpx.AsyncClient(timeout=120.0) as client:
            r = await client.post(
                f"{self.auth.hosts.media}/commerce/media/v1_beta/image/create_image_from_file",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                },
                files={"image": (path.name, data, "image/jpeg")},
            )
            r.raise_for_status()
            body = r.json()
        url = body.get("imageUrl") or (body.get("image") or {}).get("imageUrl")
        if not url:
            raise RuntimeError(f"eBay media upload missing imageUrl: {body}")
        return url

    def _aspects(self, identity: CardIdentity) -> dict[str, list[str]]:
        aspects: dict[str, list[str]] = {
            "Sport": [identity.sport.value.title()],
            "Player/Athlete": [identity.player_full],
            "Type": ["Sports Trading Card"],
        }
        if identity.year:
            aspects["Season"] = [str(identity.year)]
        if identity.brand:
            aspects["Manufacturer"] = [identity.brand]
        if identity.set_name:
            aspects["Set"] = [identity.set_name]
        if identity.card_number:
            aspects["Card Number"] = [identity.card_number]
        if identity.parallel:
            aspects["Parallel/Variety"] = [identity.parallel]
        if identity.team:
            aspects["Team"] = [identity.team]
        return aspects

    def _description(self, identity: CardIdentity, title: str) -> str:
        bits = [
            f"<p>{title}</p>",
            "<ul>",
            f"<li>Sport: {identity.sport.value}</li>",
            f"<li>Player: {identity.player_full}</li>",
        ]
        if identity.year:
            bits.append(f"<li>Year: {identity.year}</li>")
        if identity.set_name:
            bits.append(f"<li>Set: {identity.set_name}</li>")
        if identity.card_number:
            bits.append(f"<li>Number: {identity.card_number}</li>")
        bits.append("</ul>")
        bits.append("<p>Ships as described. See shipping policy for details.</p>")
        return "".join(bits)

    async def create_or_replace_inventory(
        self,
        *,
        sku: str,
        title: str,
        identity: CardIdentity,
        image_urls: list[str],
    ) -> None:
        payload = {
            "requests": [
                {
                    "sku": sku,
                    "locale": "en_US",
                    "product": {
                        "title": title[:80],
                        "description": self._description(identity, title),
                        "aspects": self._aspects(identity),
                        "imageUrls": image_urls,
                    },
                    "condition": CONDITION,
                    "conditionDescriptors": [CONDITION_DESCRIPTOR],
                    "availability": {
                        "shipToLocationAvailability": {"quantity": 1},
                    },
                }
            ]
        }
        body = await self.http.request(
            "POST",
            f"{self.auth.hosts.api}/sell/inventory/v1/bulk_create_or_replace_inventory_item",
            json=payload,
        )
        responses = body.get("responses") or []
        if responses and responses[0].get("statusCode", 200) >= 400:
            raise EbayError(
                format_ebay_error(responses[0], "inventory item failed"),
                payload=responses[0],
            )

    async def create_auction_offer(
        self,
        *,
        sku: str,
        title: str,
        identity: CardIdentity,
    ) -> str:
        price = f"{self.settings.auction_start_price:.2f}"
        offer = {
            "sku": sku,
            "marketplaceId": self.settings.ebay_marketplace,
            "format": "AUCTION",
            "availableQuantity": 1,
            "categoryId": SPORT_CATEGORY,
            "listingDescription": self._description(identity, title),
            "listingDuration": self.settings.auction_duration,
            "listingPolicies": {
                "fulfillmentPolicyId": self.settings.ebay_fulfillment_policy_id,
                "paymentPolicyId": self.settings.ebay_payment_policy_id,
                "returnPolicyId": self.settings.ebay_return_policy_id,
            },
            "merchantLocationKey": self.settings.ebay_location_key,
            "pricingSummary": {
                "auctionStartPrice": {
                    "value": price,
                    "currency": "USD",
                }
            },
        }
        body = await self.http.request(
            "POST",
            f"{self.auth.hosts.api}/sell/inventory/v1/bulk_create_offer",
            json={"requests": [offer]},
        )
        responses = body.get("responses") or []
        if not responses:
            raise EbayError("no offer response", payload=body)
        resp = responses[0]
        if resp.get("statusCode", 200) >= 400:
            raise EbayError(
                format_ebay_error(resp, "create offer failed"),
                payload=resp,
            )
        offer_id = resp.get("offerId")
        if not offer_id:
            raise EbayError("missing offerId", payload=resp)
        return offer_id

    async def publish_offer(self, offer_id: str) -> str:
        body = await self.http.request(
            "POST",
            f"{self.auth.hosts.api}/sell/inventory/v1/bulk_publish_offer",
            json={"requests": [{"offerId": offer_id}]},
        )
        responses = body.get("responses") or []
        if not responses:
            raise EbayError("no publish response", payload=body)
        resp = responses[0]
        if resp.get("statusCode", 200) >= 400:
            raise EbayError(
                format_ebay_error(resp, "publish failed"),
                payload=resp,
            )
        listing_id = resp.get("listingId")
        if not listing_id:
            raise EbayError("missing listingId", payload=resp)
        return listing_id

    async def list_card(
        self,
        *,
        sku: str,
        title: str,
        identity: CardIdentity,
        image_paths: list[Path],
        existing_offer_id: str | None = None,
        existing_listing_id: str | None = None,
    ) -> ListingResult:
        """Idempotent-ish: if listing_id already known, return it; else publish."""
        if existing_listing_id:
            return ListingResult(
                sku=sku,
                offer_id=existing_offer_id or "",
                listing_id=existing_listing_id,
            )
        if not self.auth.policies_ok():
            raise RuntimeError(
                "eBay business policies incomplete "
                "(fulfillment/payment/return/location)"
            )

        urls: list[str] = []
        for path in image_paths:
            urls.append(await self.upload_image(path))

        await self.create_or_replace_inventory(
            sku=sku,
            title=title,
            identity=identity,
            image_urls=urls,
        )

        offer_id = existing_offer_id
        if not offer_id:
            offer_id = await self.create_auction_offer(
                sku=sku,
                title=title,
                identity=identity,
            )

        listing_id = await self.publish_offer(offer_id)
        return ListingResult(sku=sku, offer_id=offer_id, listing_id=listing_id)

    def listing_url(self, listing_id: str) -> str:
        return f"{self.auth.hosts.web}/itm/{listing_id}"

    async def get_offer(self, offer_id: str) -> dict:
        return await self.http.request(
            "GET",
            f"{self.auth.hosts.api}/sell/inventory/v1/offer/{offer_id}",
        )

    async def withdraw_offer(self, offer_id: str) -> dict:
        return await self.http.request(
            "POST",
            f"{self.auth.hosts.api}/sell/inventory/v1/offer/{offer_id}/withdraw",
        )

    async def delete_inventory_item(self, sku: str) -> dict:
        return await self.http.request(
            "DELETE",
            f"{self.auth.hosts.api}/sell/inventory/v1/inventory_item/{sku}",
            ok=(200, 204),
        )
