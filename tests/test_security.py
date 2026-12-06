"""Security tests for PocketDesk authentication, lockout, sudo, kill-switch, and WS guards."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from agent.app import create_app
from agent.config import Settings


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8765,
        data_dir=tmp_path / "appdata",
        tunnel_mode="quick",
        tunnel_token=None,
        allowed_origins=(),
        file_root=tmp_path / "files",
        access_token_ttl_min=60,
        sudo_ttl_sec=300,
        max_auth_failures=3,
        lockout_sec=60,
    )


def test_pairing_auth_sudo_and_revocation(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    cfg.file_root.mkdir(parents=True, exist_ok=True)
    app = create_app(settings=cfg)
    challenge = app.state.security.create_pairing_code(ttl_sec=120)

    with TestClient(app) as client:
        # Security headers present on root HTML
        root_res = client.get("/")
        assert root_res.status_code == 200
        assert root_res.headers["X-Frame-Options"] == "DENY"
        assert root_res.headers["X-Content-Type-Options"] == "nosniff"
        assert "frame-ancestors 'none'" in root_res.headers["Content-Security-Policy"]

        # Unauthenticated API blocked
        assert client.get("/api/system/stats").status_code == 401

        # Wrong pairing code fails
        bad = client.post(
            "/api/auth/pair",
            json={"pairing_code": "000000", "passphrase": "StrongPassword123", "device_name": "PhoneA"},
        )
        assert bad.status_code == 403

        # Correct pairing succeeds
        ok = client.post(
            "/api/auth/pair",
            json={"pairing_code": challenge.code, "passphrase": "StrongPassword123", "device_name": "PhoneA"},
        )
        assert ok.status_code == 200
        data = ok.json()
        token = data["token"]
        device_id = data["device_id"]
        headers = {"Authorization": f"Bearer {token}"}

        # Pairing code cannot be reused
        reuse = client.post(
            "/api/auth/pair",
            json={"pairing_code": challenge.code, "passphrase": "StrongPassword123", "device_name": "PhoneB"},
        )
        assert reuse.status_code == 403

        # Sudo required for power/revoke
        assert client.post("/api/system/power", json={"action": "lock"}, headers=headers).status_code == 403
        assert client.post("/api/auth/sudo", json={"passphrase": "StrongPassword123"}, headers=headers).status_code == 200

        # Revoking own device invalidates token immediately
        rev = client.post(f"/api/auth/devices/{device_id}/revoke", headers=headers)
        assert rev.status_code == 200
        assert client.get("/api/auth/status", headers=headers).status_code == 401


def test_bruteforce_lockout_and_kill_switch(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    cfg.file_root.mkdir(parents=True, exist_ok=True)
    app = create_app(settings=cfg)
    challenge = app.state.security.create_pairing_code(ttl_sec=120)

    with TestClient(app) as client:
        ok = client.post(
            "/api/auth/pair",
            json={"pairing_code": challenge.code, "passphrase": "StrongPassword123", "device_name": "PhoneA"},
        )
        assert ok.status_code == 200
        token = ok.json()["token"]
        device_id = ok.json()["device_id"]

        # Engage Panic Kill Switch
        app.state.security.engage_kill_switch()
        assert client.get("/api/auth/status", headers={"Authorization": f"Bearer {token}"}).status_code == 401
        app.state.security.reset_kill_switch()

        # Trigger lockout after 3 bad logins
        for _ in range(3):
            res = client.post("/api/auth/login", json={"device_id": device_id, "passphrase": "WrongPassword99"})
            assert res.status_code == 403

        locked = client.post("/api/auth/login", json={"device_id": device_id, "passphrase": "StrongPassword123"})
        assert locked.status_code == 403
        assert "Too many failed attempts" in locked.json()["detail"]


def test_websocket_origin_and_first_message_auth(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path)
    cfg.file_root.mkdir(parents=True, exist_ok=True)
    app = create_app(settings=cfg)
    challenge = app.state.security.create_pairing_code(ttl_sec=120)

    with TestClient(app) as client:
        ok = client.post(
            "/api/auth/pair",
            json={"pairing_code": challenge.code, "passphrase": "StrongPassword123", "device_name": "PhoneA"},
        )
        token = ok.json()["token"]

        # Cross-origin WebSocket rejected
        with pytest.raises(Exception):
            with client.websocket_connect("/ws/control", headers={"Origin": "https://evil.example"}):
                pass

        # Valid same-origin WebSocket authenticates via first message
        with client.websocket_connect("/ws/control", headers={"Origin": "http://testserver"}) as ws:
            ws.send_json({"type": "auth", "token": token})
            reply = ws.receive_json()
            assert reply["type"] == "auth_ok"
