from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".heic", ".bmp"}

# card_F / card_B, foo_front, foo-back, etc.
_SIDE_RE = re.compile(
    r"^(?P<stem>.+?)(?:[_\-\s.])(?P<side>front|back|recto|verso|f|b|a)$",
    re.IGNORECASE,
)

_SIDE_MAP = {
    "front": "front",
    "recto": "front",
    "f": "front",
    "a": "front",
    "back": "back",
    "verso": "back",
    "b": "back",
}


@dataclass
class Pair:
    front: Path
    back: Path | None = None


def is_image(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTS


def parse_side(path: Path) -> tuple[str, str] | None:
    """Return (pair_key, side) if the filename encodes a side."""
    m = _SIDE_RE.match(path.stem)
    if not m:
        return None
    side = _SIDE_MAP.get(m.group("side").lower())
    if not side:
        return None
    return m.group("stem").lower(), side


def pair_files(paths: list[Path]) -> list[Pair]:
    """Pair images by name suffix, else consecutive unnamed pairs."""
    images = sorted((p for p in paths if is_image(p)), key=lambda p: p.name.lower())
    named: dict[str, dict[str, Path]] = {}
    unnamed: list[Path] = []

    for path in images:
        parsed = parse_side(path)
        if parsed is None:
            unnamed.append(path)
            continue
        key, side = parsed
        named.setdefault(key, {})[side] = path

    pairs: list[Pair] = []
    for key in sorted(named):
        sides = named[key]
        front = sides.get("front")
        back = sides.get("back")
        if front and back:
            pairs.append(Pair(front=front, back=back))
        elif front:
            pairs.append(Pair(front=front))
        elif back:
            # lone back — treat as front so it still enters the queue
            pairs.append(Pair(front=back))

    i = 0
    while i < len(unnamed):
        if i + 1 < len(unnamed):
            pairs.append(Pair(front=unnamed[i], back=unnamed[i + 1]))
            i += 2
        else:
            pairs.append(Pair(front=unnamed[i]))
            i += 1
    return pairs


class StreamPairer:
    """Pair files as they arrive in a watch stream."""

    def __init__(self) -> None:
        self._named: dict[str, dict[str, Path]] = {}
        self._unnamed: list[Path] = []

    def push(self, path: Path) -> list[Pair]:
        if not is_image(path):
            return []
        parsed = parse_side(path)
        ready: list[Pair] = []
        if parsed is None:
            self._unnamed.append(path)
            if len(self._unnamed) >= 2:
                front = self._unnamed.pop(0)
                back = self._unnamed.pop(0)
                ready.append(Pair(front=front, back=back))
            return ready

        key, side = parsed
        bucket = self._named.setdefault(key, {})
        bucket[side] = path
        if "front" in bucket and "back" in bucket:
            ready.append(Pair(front=bucket.pop("front"), back=bucket.pop("back")))
            if not bucket:
                del self._named[key]
        return ready

    def flush(self) -> list[Pair]:
        ready: list[Pair] = []
        for key in sorted(self._named):
            sides = self._named[key]
            front = sides.get("front")
            back = sides.get("back")
            if front:
                ready.append(Pair(front=front, back=back))
            elif back:
                ready.append(Pair(front=back))
        self._named.clear()
        while len(self._unnamed) >= 2:
            ready.append(Pair(front=self._unnamed.pop(0), back=self._unnamed.pop(0)))
        if self._unnamed:
            ready.append(Pair(front=self._unnamed.pop(0)))
        return ready
