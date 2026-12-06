"""Append-only structured JSONL audit logging stored in AppData outside the repository."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class AuditLogger:
    """Thread-safe JSONL audit logger for security and remote-control actions."""

    def __init__(self, data_dir: Path) -> None:
        self._path = data_dir / "audit.log"
        self._lock = threading.Lock()
        data_dir.mkdir(parents=True, exist_ok=True)

    @property
    def path(self) -> Path:
        return self._path

    def log(self, event: str, device_id: str | None = None, details: dict[str, Any] | None = None) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "device_id": device_id or "anonymous",
            "details": details or {},
        }
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def recent(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self._path.exists():
            return []
        with self._lock:
            lines = self._path.read_text(encoding="utf-8", errors="ignore").splitlines()
        items: list[dict[str, Any]] = []
        for raw in lines[-max(1, min(limit, 200)) :]:
            try:
                items.append(json.loads(raw))
            except json.JSONDecodeError:
                continue
        items.reverse()
        return items
