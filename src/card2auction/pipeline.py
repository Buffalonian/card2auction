from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from card2auction.archive import move_card_images
from card2auction.config import Settings
from card2auction.db.repo import Repo
from card2auction.ebay.auction import EbayAuctionClient
from card2auction.ebay.auth import EbayAuth
from card2auction.ebay.titles import build_title
from card2auction.identify.plugin import IdentifyPlugin
from card2auction.models import CardIdentity, CardStatus

log = logging.getLogger(__name__)


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        repo: Repo,
        identifier: IdentifyPlugin,
        ebay: EbayAuctionClient,
        auth: EbayAuth,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.identifier = identifier
        self.ebay = ebay
        self.auth = auth
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        self._stop.clear()
        self._task = asyncio.create_task(self._loop(), name="pipeline")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            await self._task
            self._task = None

    async def _loop(self) -> None:
        while not self._stop.is_set():
            did = False
            did = await self._step_identify() or did
            if self.settings.auto_list:
                did = await self._step_list() or did
            if not did:
                try:
                    await asyncio.wait_for(
                        self._stop.wait(),
                        timeout=self.settings.pipeline_idle_seconds,
                    )
                except TimeoutError:
                    pass

    async def _step_identify(self) -> bool:
        # Failures stay failed until monitor "Retry" — avoids hot-looping overnight.
        row = await self.repo.claim_next(CardStatus.PENDING, CardStatus.IDENTIFYING)
        if not row:
            return False
        card_id = int(row["id"])
        try:
            images = await self.repo.get_images(card_id)
            front = next(Path(i["source_path"]) for i in images if i["side"] == "front")
            back_paths = [Path(i["source_path"]) for i in images if i["side"] == "back"]
            back = back_paths[0] if back_paths else None
            identity = await self.identifier.identify(front, back)
            title = build_title(identity)
            await self.repo.save_identity(card_id, identity, title)
            log.info("identified card %s as %s", card_id, title)
        except Exception as exc:  # noqa: BLE001
            log.exception("identify failed card %s", card_id)
            await self.repo.mark_failed(card_id, CardStatus.FAILED_IDENTIFY, str(exc))
        return True

    async def _step_list(self) -> bool:
        row = await self.repo.claim_next(CardStatus.IDENTIFIED, CardStatus.LISTING)
        if not row:
            return False
        card_id = int(row["id"])
        try:
            if not row.get("identity_json") or not row.get("player_last"):
                raise RuntimeError("card missing identity")
            identity = CardIdentity.model_validate_json(row["identity_json"])
            title = row.get("title") or build_title(identity)
            sku = f"c2a-{card_id}"
            existing = await self.repo.get_listing(card_id)
            if existing and existing.get("listing_id"):
                listing_id = existing["listing_id"]
            else:
                await self.repo.upsert_listing_draft(
                    card_id,
                    sku=(existing["sku"] if existing else sku),
                    start_price=self.settings.auction_start_price,
                    duration=self.settings.auction_duration,
                )
                existing = await self.repo.get_listing(card_id)
                images = await self.repo.get_images(card_id)
                paths: list[Path] = []
                for side in ("front", "back"):
                    for img in images:
                        if img["side"] == side:
                            paths.append(Path(img["archived_path"] or img["source_path"]))
                result = await self.ebay.list_card(
                    sku=existing["sku"] if existing else sku,
                    title=title,
                    identity=identity,
                    image_paths=paths,
                    existing_offer_id=(existing or {}).get("offer_id"),
                    existing_listing_id=None,
                )
                await self.repo.save_listing_success(
                    card_id, result.offer_id, result.listing_id
                )
                listing_id = result.listing_id
                log.info("listed card %s as %s offer=%s", card_id, listing_id, result.offer_id)

            await self._move(card_id, identity, listing_id)
        except Exception as exc:  # noqa: BLE001
            log.exception("list failed card %s", card_id)
            await self.repo.save_listing_error(card_id, str(exc))
        return True

    async def _move(self, card_id: int, identity: CardIdentity, listing_id: str) -> None:
        images = await self.repo.get_images(card_id)
        to_move: dict[str, Path] = {}
        for img in images:
            if img.get("archived_path"):
                continue
            to_move[img["side"]] = Path(img["source_path"])
        if not to_move:
            return
        try:
            mapping = move_card_images(
                self.settings.listed_dir,
                identity,
                listing_id,
                to_move,
            )
            await self.repo.save_archived_paths(card_id, mapping)
        except Exception as exc:  # noqa: BLE001
            await self.repo.mark_failed(card_id, CardStatus.FAILED_MOVE, str(exc))
            raise
