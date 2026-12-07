from __future__ import annotations

from card2auction.models import CardIdentity

MAX_TITLE = 80


def build_title(identity: CardIdentity) -> str:
    parts: list[str] = []
    if identity.year:
        parts.append(str(identity.year))
    if identity.brand:
        parts.append(identity.brand)
    if identity.set_name and identity.set_name.lower() not in (identity.brand or "").lower():
        parts.append(identity.set_name)
    if identity.parallel:
        parts.append(identity.parallel)
    parts.append(identity.player_full)
    if identity.card_number:
        num = identity.card_number.lstrip("#")
        parts.append(f"#{num}")
    sport = identity.sport.value.title()
    title = " ".join(p for p in parts if p).strip()
    if sport.lower() not in title.lower():
        title = f"{title} {sport}".strip()
    if len(title) <= MAX_TITLE:
        return title
    # Drop least important first: parallel, brand, sport tag already appended
    slim = " ".join(
        p
        for p in [
            identity.year,
            identity.set_name or identity.brand,
            identity.player_full,
            f"#{identity.card_number.lstrip('#')}" if identity.card_number else None,
        ]
        if p
    )
    return slim[:MAX_TITLE].rstrip()
