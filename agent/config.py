"""Configuration and safe runtime directory management for PocketDesk."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path
    tunnel_mode: str
    tunnel_token: str | None
    allowed_origins: tuple[str, ...]
    file_root: Path | None
    access_token_ttl_min: int
    sudo_ttl_sec: int
    max_auth_failures: int
    lockout_sec: int


def get_default_data_dir() -> Path:
    """Store all runtime secrets, paired devices, and logs OUTSIDE the git repo."""
    custom = os.environ.get("POCKETDESK_DATA_DIR", "").strip()
    if custom:
        path = Path(custom).expanduser().resolve()
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        path = base / "PocketDesk"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        path = base / "PocketDesk"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_settings() -> Settings:
    host = os.environ.get("POCKETDESK_HOST", "127.0.0.1").strip() or "127.0.0.1"
    # Enforce loopback by default so the host agent is never accidentally exposed raw on LAN/WAN.
    if host not in {"127.0.0.1", "::1", "localhost"} and os.environ.get("POCKETDESK_ALLOW_NON_LOOPBACK") != "1":
        host = "127.0.0.1"

    port = int(os.environ.get("POCKETDESK_PORT", "8765"))
    data_dir = get_default_data_dir()
    tunnel_mode = os.environ.get("POCKETDESK_TUNNEL_MODE", "quick").strip().lower() or "quick"
    tunnel_token = os.environ.get("CLOUDFLARED_TUNNEL_TOKEN", "").strip() or None

    raw_origins = os.environ.get("POCKETDESK_ALLOWED_ORIGINS", "").strip()
    allowed_origins = tuple(o.strip().rstrip("/") for o in raw_origins.split(",") if o.strip())

    raw_root = os.environ.get("POCKETDESK_FILE_ROOT", "").strip()
    file_root = Path(raw_root).expanduser().resolve() if raw_root else None

    return Settings(
        host=host,
        port=port,
        data_dir=data_dir,
        tunnel_mode=tunnel_mode,
        tunnel_token=tunnel_token,
        allowed_origins=allowed_origins,
        file_root=file_root,
        access_token_ttl_min=int(os.environ.get("POCKETDESK_ACCESS_TOKEN_TTL_MIN", "60")),
        sudo_ttl_sec=int(os.environ.get("POCKETDESK_SUDO_TTL_SEC", "300")),
        max_auth_failures=int(os.environ.get("POCKETDESK_MAX_AUTH_FAILURES", "5")),
        lockout_sec=int(os.environ.get("POCKETDESK_LOCKOUT_SEC", "900")),
    )
