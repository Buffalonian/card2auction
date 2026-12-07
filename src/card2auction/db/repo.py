from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from card2auction.db.schema import SCHEMA
from card2auction.models import CardIdentity, CardStatus


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Repo:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA foreign_keys = ON")
        await self._db.executescript(SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if not self._db:
            raise RuntimeError("database not connected")
        return self._db

    async def add_event(self, kind: str, detail: str | None = None, card_id: int | None = None) -> None:
        await self.db.execute(
            "INSERT INTO events (card_id, kind, detail, created_at) VALUES (?, ?, ?, ?)",
            (card_id, kind, detail, utcnow()),
        )
        await self.db.commit()

    async def image_known(self, source_path: str) -> bool:
        cur = await self.db.execute(
            "SELECT 1 FROM images WHERE source_path = ?",
            (str(Path(source_path).resolve()),),
        )
        return await cur.fetchone() is not None

    async def create_card(self, front: Path, back: Path | None) -> int:
        now = utcnow()
        cur = await self.db.execute(
            "INSERT INTO cards (status, created_at, updated_at) VALUES (?, ?, ?)",
            (CardStatus.PENDING.value, now, now),
        )
        card_id = int(cur.lastrowid)
        await self.db.execute(
            "INSERT INTO images (card_id, side, source_path, created_at) VALUES (?, ?, ?, ?)",
            (card_id, "front", str(front.resolve()), now),
        )
        if back is not None:
            await self.db.execute(
                "INSERT INTO images (card_id, side, source_path, created_at) VALUES (?, ?, ?, ?)",
                (card_id, "back", str(back.resolve()), now),
            )
        await self.add_event("ingested", f"front={front.name}", card_id)
        await self.db.commit()
        return card_id

    async def claim_next(self, from_status: CardStatus, to_status: CardStatus) -> dict[str, Any] | None:
        await self.db.execute("BEGIN IMMEDIATE")
        cur = await self.db.execute(
            "SELECT * FROM cards WHERE status = ? ORDER BY id ASC LIMIT 1",
            (from_status.value,),
        )
        row = await cur.fetchone()
        if row is None:
            await self.db.execute("COMMIT")
            return None
        await self.db.execute(
            "UPDATE cards SET status = ?, updated_at = ?, error = NULL WHERE id = ?",
            (to_status.value, utcnow(), row["id"]),
        )
        await self.db.commit()
        return dict(row)

    async def get_card(self, card_id: int) -> dict[str, Any] | None:
        cur = await self.db.execute("SELECT * FROM cards WHERE id = ?", (card_id,))
        row = await cur.fetchone()
        return dict(row) if row else None

    async def get_images(self, card_id: int) -> list[dict[str, Any]]:
        cur = await self.db.execute(
            "SELECT * FROM images WHERE card_id = ? ORDER BY side ASC",
            (card_id,),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def save_identity(self, card_id: int, identity: CardIdentity, title: str) -> None:
        await self.db.execute(
            """
            UPDATE cards SET
              status = ?, sport = ?, player_first = ?, player_last = ?, year = ?,
              brand = ?, set_name = ?, card_number = ?, parallel = ?, team = ?,
              confidence = ?, identity_json = ?, title = ?, error = NULL, updated_at = ?
            WHERE id = ?
            """,
            (
                CardStatus.IDENTIFIED.value,
                identity.sport.value,
                identity.player_first,
                identity.player_last,
                identity.year,
                identity.brand,
                identity.set_name,
                identity.card_number,
                identity.parallel,
                identity.team,
                identity.confidence,
                json.dumps(identity.model_dump(mode="json")),
                title,
                utcnow(),
                card_id,
            ),
        )
        await self.add_event("identified", identity.player_full, card_id)
        await self.db.commit()

    async def mark_failed(self, card_id: int, status: CardStatus, error: str) -> None:
        await self.db.execute(
            "UPDATE cards SET status = ?, error = ?, updated_at = ? WHERE id = ?",
            (status.value, error[:2000], utcnow(), card_id),
        )
        await self.add_event("failed", error[:500], card_id)
        await self.db.commit()

    async def get_listing(self, card_id: int) -> dict[str, Any] | None:
        cur = await self.db.execute("SELECT * FROM listings WHERE card_id = ?", (card_id,))
        row = await cur.fetchone()
        return dict(row) if row else None

    async def upsert_listing_draft(
        self,
        card_id: int,
        sku: str,
        start_price: float,
        duration: str,
    ) -> None:
        existing = await self.get_listing(card_id)
        now = utcnow()
        if existing:
            return
        await self.db.execute(
            """
            INSERT INTO listings (card_id, sku, start_price, duration, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """,
            (card_id, sku, start_price, duration, now, now),
        )
        await self.db.commit()

    async def save_listing_success(
        self,
        card_id: int,
        offer_id: str,
        listing_id: str,
    ) -> None:
        await self.db.execute(
            """
            UPDATE listings SET offer_id = ?, listing_id = ?, status = 'listed',
              raw_error = NULL, updated_at = ? WHERE card_id = ?
            """,
            (offer_id, listing_id, utcnow(), card_id),
        )
        await self.db.execute(
            "UPDATE cards SET status = ?, error = NULL, updated_at = ? WHERE id = ?",
            (CardStatus.LISTED.value, utcnow(), card_id),
        )
        await self.add_event("listed", listing_id, card_id)
        await self.db.commit()

    async def save_listing_error(self, card_id: int, error: str) -> None:
        await self.db.execute(
            "UPDATE listings SET status = 'failed', raw_error = ?, updated_at = ? WHERE card_id = ?",
            (error[:2000], utcnow(), card_id),
        )
        await self.mark_failed(card_id, CardStatus.FAILED_LIST, error)

    async def save_archived_paths(self, card_id: int, mapping: dict[str, str]) -> None:
        for side, archived in mapping.items():
            await self.db.execute(
                "UPDATE images SET archived_path = ? WHERE card_id = ? AND side = ?",
                (archived, card_id, side),
            )
        await self.add_event("moved", json.dumps(mapping), card_id)
        await self.db.commit()

    async def reset_for_retry(self, card_id: int, status: CardStatus) -> None:
        await self.db.execute(
            "UPDATE cards SET status = ?, error = NULL, updated_at = ? WHERE id = ?",
            (status.value, utcnow(), card_id),
        )
        await self.add_event("retry", status.value, card_id)
        await self.db.commit()

    async def list_cards(self, limit: int = 200) -> list[dict[str, Any]]:
        cur = await self.db.execute(
            "SELECT * FROM cards ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def status_counts(self) -> dict[str, int]:
        cur = await self.db.execute(
            "SELECT status, COUNT(*) AS n FROM cards GROUP BY status"
        )
        rows = await cur.fetchall()
        return {r["status"]: r["n"] for r in rows}

    async def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        cur = await self.db.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        return [dict(r) for r in rows]
