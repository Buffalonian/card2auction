from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class CardStatus(StrEnum):
    PENDING = "pending"
    IDENTIFYING = "identifying"
    IDENTIFIED = "identified"
    LISTING = "listing"
    LISTED = "listed"
    FAILED_IDENTIFY = "failed_identify"
    FAILED_LIST = "failed_list"
    FAILED_MOVE = "failed_move"


class Sport(StrEnum):
    HOCKEY = "hockey"
    BASEBALL = "baseball"
    BASKETBALL = "basketball"


class CardIdentity(BaseModel):
    sport: Sport
    player_first: str = ""
    player_last: str
    year: str | None = None
    brand: str | None = None
    set_name: str | None = None
    card_number: str | None = None
    parallel: str | None = None
    team: str | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    raw_json: dict[str, Any] = Field(default_factory=dict)

    @property
    def player_full(self) -> str:
        parts = [p for p in (self.player_first, self.player_last) if p]
        return " ".join(parts)
