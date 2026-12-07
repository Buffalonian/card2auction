from __future__ import annotations

from pathlib import Path
from typing import Protocol

from card2auction.config import Settings
from card2auction.models import CardIdentity


class IdentifyPlugin(Protocol):
    name: str

    async def identify(self, front: Path, back: Path | None) -> CardIdentity: ...

    async def health(self) -> tuple[bool, str]: ...


def get_plugin(settings: Settings) -> IdentifyPlugin:
    name = settings.identify_plugin.lower().strip()
    if name == "toshllm":
        from card2auction.identify.toshllm import ToshLLMIdentify

        return ToshLLMIdentify(settings)
    raise ValueError(f"unknown identify plugin: {settings.identify_plugin}")
