"""Tests for FileManager safe boundaries, chunked upload with SHA-256, and zip download."""

from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient

from agent.app import create_app
from agent.config import Settings


def test_chunked_upload_download_and_root_jail(tmp_path: Path) -> None:
    file_root = tmp_path / "sandbox_files"
    file_root.mkdir(parents=True, exist_ok=True)
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir(parents=True, exist_ok=True)

    cfg = Settings(
        host="127.0.0.1",
        port=8765,
        data_dir=tmp_path / "appdata",
        tunnel_mode="quick",
        tunnel_token=None,
        allowed_origins=(),
        file_root=file_root,
        access_token_ttl_min=60,
        sudo_ttl_sec=300,
        max_auth_failures=5,
        lockout_sec=900,
    )
    app = create_app(settings=cfg)
    challenge = app.state.security.create_pairing_code(ttl_sec=120)

    with TestClient(app) as client:
        pair = client.post(
            "/api/auth/pair",
            json={"pairing_code": challenge.code, "passphrase": "StrongPassword123", "device_name": "PhoneA"},
        )
        headers = {"Authorization": f"Bearer {pair.json()['token']}"}

        # Traversal outside file_root is blocked
        trav = client.get(f"/api/files/list?path={outside_dir}", headers=headers)
        assert trav.status_code == 403

        # Chunked upload with SHA-256 verification
        payload = b"PocketDesk secure file transfer chunk test payload!" * 100
        digest = hashlib.sha256(payload).hexdigest()
        mid = len(payload) // 2

        r1 = client.post(
            "/api/files/upload/chunk",
            data={"upload_id": "upload123abc", "chunk_index": "0"},
            files={"chunk": ("sample.bin", payload[:mid], "application/octet-stream")},
            headers=headers,
        )
        assert r1.status_code == 200

        r2 = client.post(
            "/api/files/upload/chunk",
            data={"upload_id": "upload123abc", "chunk_index": "1"},
            files={"chunk": ("sample.bin", payload[mid:], "application/octet-stream")},
            headers=headers,
        )
        assert r2.status_code == 200

        done = client.post(
            "/api/files/upload/complete",
            json={
                "upload_id": "upload123abc",
                "dest_dir": str(file_root),
                "filename": "sample.bin",
                "expected_sha256": digest,
            },
            headers=headers,
        )
        assert done.status_code == 200
        assert done.json()["sha256"] == digest

        # Download back and verify byte-for-byte match
        dl = client.get(f"/api/files/download?path={file_root / 'sample.bin'}", headers=headers)
        assert dl.status_code == 200
        assert dl.content == payload

        # Zip download works
        zdl = client.get(f"/api/files/download-zip?path={file_root}", headers=headers)
        assert zdl.status_code == 200
        assert zdl.content[:2] == b"PK"
