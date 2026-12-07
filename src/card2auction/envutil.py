from __future__ import annotations

from pathlib import Path

from card2auction.config import ROOT, Settings
from card2auction.ebay.auth import EbayAuth, Hosts


def env_path() -> Path:
    return ROOT / ".env"


def upsert_env(key: str, value: str, path: Path | None = None) -> None:
    path = path or env_path()
    lines: list[str] = []
    found = False
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith(f"{key}="):
                lines.append(f"{key}={value}")
                found = True
            else:
                lines.append(line)
    if not found:
        lines.append(f"{key}={value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def upsert_many(values: dict[str, str], path: Path | None = None) -> None:
    for key, value in values.items():
        upsert_env(key, value, path=path)


def apply_to_runtime(settings: Settings, auth: EbayAuth, updates: dict[str, str | bool]) -> None:
    """Write .env and patch live Settings + EbayAuth (no restart required)."""
    env_updates: dict[str, str] = {}
    for key, value in updates.items():
        if isinstance(value, bool):
            env_updates[key] = "true" if value else "false"
        else:
            env_updates[key] = str(value)
    upsert_many(env_updates)

    mapping = {
        "EBAY_APP_ID": "ebay_app_id",
        "EBAY_CERT_ID": "ebay_cert_id",
        "EBAY_RU_NAME": "ebay_ru_name",
        "EBAY_REFRESH_TOKEN": "ebay_refresh_token",
        "EBAY_FULFILLMENT_POLICY_ID": "ebay_fulfillment_policy_id",
        "EBAY_PAYMENT_POLICY_ID": "ebay_payment_policy_id",
        "EBAY_RETURN_POLICY_ID": "ebay_return_policy_id",
        "EBAY_LOCATION_KEY": "ebay_location_key",
        "EBAY_MARKETPLACE": "ebay_marketplace",
        "EBAY_SANDBOX": "ebay_sandbox",
    }
    for env_key, attr in mapping.items():
        if env_key not in updates:
            continue
        raw = updates[env_key]
        if attr == "ebay_sandbox":
            setattr(settings, attr, str(raw).lower() in {"1", "true", "yes", "on"})
        else:
            setattr(settings, attr, str(raw))

    auth.settings = settings
    auth.hosts = Hosts.from_settings(settings)
    auth._access = None
    auth._expires_at = 0.0


def setup_state(settings: Settings, auth: EbayAuth) -> dict:
    connected = bool(settings.ebay_refresh_token)
    return {
        "keyset_ok": auth.keyset_ok(),
        "connected": connected,
        "policies_ok": auth.policies_ok(),
        "sandbox": settings.ebay_sandbox,
        "ready": auth.keyset_ok() and connected and auth.policies_ok(),
        "step": (
            1
            if not auth.keyset_ok()
            else 2
            if not connected
            else 3
            if not auth.policies_ok()
            else 4
        ),
    }
