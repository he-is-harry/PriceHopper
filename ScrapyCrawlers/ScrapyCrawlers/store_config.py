"""Store location settings (Walmart store/postal code, No Frills store).

Values come from, in order:
1. Environment variables (e.g. CI secrets), then
2. ScrapyCrawlers/.env (gitignored - copy .env.example and fill in).

Nothing personal is hard-coded: if a setting is missing, callers get
an empty string and decide how to handle it (Walmart falls back to
IP-based location; No Frills cannot price without a store id).
"""

from __future__ import annotations

import os
from pathlib import Path

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_cache: dict[str, str] | None = None


def _load_env_file() -> dict[str, str]:
    global _cache
    if _cache is not None:
        return _cache
    values: dict[str, str] = {}
    if _ENV_FILE.exists():
        for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip("'\"")
    _cache = values
    return values


def store_setting(name: str, default: str = "") -> str:
    """Environment variable wins over .env file, which wins over default."""
    return os.environ.get(name) or _load_env_file().get(name) or default


def walmart_store_id() -> str:
    return store_setting("WALMART_STORE_ID")


def walmart_postal_code() -> str:
    return store_setting("WALMART_POSTAL_CODE").replace(" ", "").upper()


def nofrills_store_id() -> str:
    return store_setting("NOFRILLS_STORE_ID")
