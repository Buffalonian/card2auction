from __future__ import annotations

import base64
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from card2auction.ebay.auction import EbayAuctionClient, ListingResult
from card2auction.models import CardIdentity, Sport

def _tiny_jpeg() -> bytes:
    # Minimal JFIF from a well-known 1x1 sample (padding-safe).
    raw = (
        "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
        "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIy"
        "MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAARCAABAAEDAREA"
        "AhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQA"
        "AAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3"
        "ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWm"
        "p6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEA"
        "AwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSEx"
        "BhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElK"
        "U1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3"
        "uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD3+iii"
        "gD//2Q=="
    )
    return base64.b64decode(raw)


_MIN_JPEG = _tiny_jpeg()


@dataclass
class VerifyResult:
    ok: bool
    sku: str
    offer_id: str | None = None
    listing_id: str | None = None
    listing_url: str | None = None
    offer_status: str | None = None
    error: str | None = None
    sandbox: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


async def publish_verify_auction(client: EbayAuctionClient) -> VerifyResult:
    """Publish a throwaway $0.99 sports auction to prove the wire works."""
    settings = client.settings
    sku = f"c2a-verify-{int(time.time())}"
    identity = CardIdentity(
        sport=Sport.HOCKEY,
        player_first="Card2Auction",
        player_last="Verify",
        year="2026",
        brand="Test",
        set_name="Onboarding",
        card_number="0",
        confidence=1.0,
    )
    title = "Card2Auction Verify Listing DO NOT BUY Hockey Card"
    tmp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as fh:
            fh.write(_MIN_JPEG)
            tmp = Path(fh.name)
        result: ListingResult = await client.list_card(
            sku=sku,
            title=title,
            identity=identity,
            image_paths=[tmp],
        )
        offer = await client.get_offer(result.offer_id)
        status = offer.get("status") or offer.get("listing", {}).get("listingStatus")
        return VerifyResult(
            ok=True,
            sku=sku,
            offer_id=result.offer_id,
            listing_id=result.listing_id,
            listing_url=client.listing_url(result.listing_id),
            offer_status=str(status) if status else "PUBLISHED",
            sandbox=settings.ebay_sandbox,
        )
    except Exception as exc:  # noqa: BLE001
        return VerifyResult(
            ok=False,
            sku=sku,
            error=str(exc),
            sandbox=settings.ebay_sandbox,
        )
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


async def end_verify_auction(client: EbayAuctionClient, offer_id: str, sku: str = "c2a-verify") -> dict:
    out: dict = {"withdraw": None, "delete": None, "error": None}
    try:
        out["withdraw"] = await client.withdraw_offer(offer_id)
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"withdraw: {exc}"
    try:
        out["delete"] = await client.delete_inventory_item(sku)
    except Exception as exc:  # noqa: BLE001
        out["error"] = (out["error"] or "") + f" delete: {exc}"
    return out
