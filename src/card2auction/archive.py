from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path

from card2auction.models import CardIdentity

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize(value: str) -> str:
    value = _SAFE.sub("-", value.strip())
    return value.strip("-_.") or "unknown"


def archive_dirname(identity: CardIdentity, listing_id: str, when: datetime | None = None) -> str:
    when = when or datetime.now()
    month = when.strftime("%B")  # March
    day = when.strftime("%d")
    yy = when.strftime("%y")
    last = sanitize(identity.player_last)
    sport = sanitize(identity.sport.value)
    return f"{month}-{day}-{yy}-{listing_id}-{last}-{sport}"


def move_card_images(
    listed_root: Path,
    identity: CardIdentity,
    listing_id: str,
    images: dict[str, Path],
) -> dict[str, str]:
    """Move source images into listed/{dirname}/. Returns side -> archived path."""
    folder = listed_root / archive_dirname(identity, listing_id)
    folder.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, str] = {}
    for side, src in images.items():
        dest = folder / f"{side}{src.suffix.lower()}"
        if dest.exists():
            dest = folder / f"{side}-{src.name}"
        shutil.move(str(src), str(dest))
        mapping[side] = str(dest.resolve())
    return mapping
