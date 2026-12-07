from __future__ import annotations

from typing import Any


class EbayError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        body: str | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.body = body
        self.payload = payload


def format_ebay_error(payload: Any, fallback: str = "eBay API error") -> str:
    """Pull human messages from Inventory/Account style error JSON."""
    if payload is None:
        return fallback
    if isinstance(payload, str):
        return payload[:800] or fallback
    if not isinstance(payload, dict):
        return str(payload)[:800]

    parts: list[str] = []
    for key in ("errors", "warnings"):
        for err in payload.get(key) or []:
            if not isinstance(err, dict):
                continue
            eid = err.get("errorId") or err.get("error_id")
            msg = err.get("message") or err.get("longMessage") or err.get("shortMessage")
            if msg:
                parts.append(f"[{eid}] {msg}" if eid else str(msg))
    for resp in payload.get("responses") or []:
        if isinstance(resp, dict) and resp.get("errors"):
            parts.append(format_ebay_error(resp))
    return "; ".join(parts) if parts else fallback
