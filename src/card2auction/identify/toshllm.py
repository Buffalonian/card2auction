from __future__ import annotations

import base64
import json
import logging
import mimetypes
import re
from pathlib import Path

import httpx

from card2auction.config import Settings
from card2auction.models import CardIdentity, Sport

log = logging.getLogger(__name__)

SYSTEM = """You identify sports trading cards from photos.
Sports allowed: hockey, baseball, basketball only.
Read the front and back carefully. Prefer the back for player name, year, set, and card number.
Respond with ONLY a JSON object (no markdown) using this schema:
{
  "sport": "hockey" | "baseball" | "basketball",
  "player_first": "string",
  "player_last": "string",
  "year": "string or null",
  "brand": "string or null",
  "set_name": "string or null",
  "card_number": "string or null",
  "parallel": "string or null",
  "team": "string or null",
  "confidence": 0.0-1.0
}
If unsure, still guess the best values and lower confidence.
"""


def _data_url(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise
        return json.loads(match.group(0))


class ToshLLMIdentify:
    name = "toshllm"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.base = settings.toshllm_base_url.rstrip("/")
        self.api_key = settings.toshllm_api_key
        self.model = settings.toshllm_model

    async def health(self) -> tuple[bool, str]:
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                r = await client.get(f"{self.base}/v1/models")
                if r.status_code >= 400:
                    return False, f"ToshLLM /v1/models HTTP {r.status_code}"
                models = r.json().get("data") or r.json().get("models") or []
                ids = [m.get("id") or m.get("name") for m in models if isinstance(m, dict)]
                return True, f"ok models={ids[:5]}"
        except Exception as exc:  # noqa: BLE001
            return False, f"ToshLLM unreachable: {exc}"

    async def _resolve_model(self, client: httpx.AsyncClient) -> str:
        if self.model:
            return self.model
        r = await client.get(f"{self.base}/v1/models")
        r.raise_for_status()
        data = r.json().get("data") or []
        if not data:
            raise RuntimeError("ToshLLM returned no models; set TOSHLLM_MODEL")
        return data[0]["id"]

    async def identify(self, front: Path, back: Path | None) -> CardIdentity:
        content: list[dict] = [
            {
                "type": "text",
                "text": "Identify this sports card. Front image first"
                + (", then back." if back else "."),
            },
            {"type": "image_url", "image_url": {"url": _data_url(front)}},
        ]
        if back is not None:
            content.append({"type": "image_url", "image_url": {"url": _data_url(back)}})

        headers = {"Authorization": f"Bearer {self.api_key}"}
        last_err: Exception | None = None
        async with httpx.AsyncClient(timeout=600.0) as client:
            model = await self._resolve_model(client)
            for attempt in range(2):
                payload = {
                    "model": model,
                    "temperature": 0.1,
                    "messages": [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": content},
                    ],
                }
                try:
                    r = await client.post(
                        f"{self.base}/v1/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                    r.raise_for_status()
                    body = r.json()
                    text = body["choices"][0]["message"]["content"]
                    raw = _extract_json(text)
                    raw["sport"] = str(raw.get("sport", "")).lower().strip()
                    if raw["sport"] not in {s.value for s in Sport}:
                        raise ValueError(f"unsupported sport: {raw.get('sport')}")
                    if not raw.get("player_last"):
                        raise ValueError("player_last required")
                    identity = CardIdentity.model_validate(raw)
                    identity.raw_json = raw
                    return identity
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    log.warning("toshllm identify attempt %s failed: %s", attempt + 1, exc)
        raise RuntimeError(f"ToshLLM identify failed: {last_err}")
