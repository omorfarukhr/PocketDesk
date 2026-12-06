"""Authentication, device binding, rate limiting, sudo-mode, and WebSocket origin security."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import jwt

from agent.audit import AuditLogger
from agent.config import Settings

PBKDF2_ITERATIONS = 600_000


def _hash_passphrase(passphrase: str, salt: bytes | None = None) -> dict[str, str]:
    actual_salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), actual_salt, PBKDF2_ITERATIONS)
    return {
        "salt": base64.b64encode(actual_salt).decode("ascii"),
        "hash": base64.b64encode(digest).decode("ascii"),
        "iterations": str(PBKDF2_ITERATIONS),
    }


def _verify_passphrase(passphrase: str, stored: dict[str, str]) -> bool:
    try:
        salt = base64.b64decode(stored["salt"])
        expected = base64.b64decode(stored["hash"])
        iters = int(stored.get("iterations", PBKDF2_ITERATIONS))
    except (KeyError, ValueError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iters)
    return hmac.compare_digest(actual, expected)


@dataclass
class PairingChallenge:
    code: str
    expires_at: float
    used: bool = False


class SecurityManager:
    """Manages host credentials, pairing codes, JWT sessions, device revocation, and sudo grants."""

    def __init__(self, settings: Settings, audit: AuditLogger) -> None:
        self.settings = settings
        self.audit = audit
        self._lock = threading.Lock()
        self._auth_file = settings.data_dir / "auth.json"
        self._devices_file = settings.data_dir / "devices.json"
        self._jwt_key_file = settings.data_dir / "jwt_secret.key"

        self._jwt_secret = self._load_or_create_jwt_secret()
        self._auth_data = self._load_json(self._auth_file, default={})
        self._devices: dict[str, dict[str, Any]] = self._load_json(self._devices_file, default={})

        self._pairing: PairingChallenge | None = None
        self._failures: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}
        self._sudo_grants: dict[str, float] = {}
        self._active_tunnel_origins: set[str] = set()
        self._kill_switch_engaged = False

    def _load_or_create_jwt_secret(self) -> bytes:
        if self._jwt_key_file.exists():
            raw = self._jwt_key_file.read_bytes()
            if len(raw) >= 32:
                return raw
        secret = secrets.token_bytes(32)
        self._jwt_key_file.write_bytes(secret)
        return secret

    def _load_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default

    def _save_json(self, path: Path, payload: Any) -> None:
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def register_tunnel_url(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            origin = f"{parsed.scheme}://{parsed.netloc}".lower()
            with self._lock:
                self._active_tunnel_origins.add(origin)

    def is_initialized(self) -> bool:
        return "passphrase" in self._auth_data

    def is_kill_switch_engaged(self) -> bool:
        with self._lock:
            return self._kill_switch_engaged

    def engage_kill_switch(self) -> None:
        """Immediately invalidate all active sessions and block new requests until reset locally."""
        with self._lock:
            self._kill_switch_engaged = True
            self._sudo_grants.clear()
            for dev in self._devices.values():
                dev["token_version"] = int(dev.get("token_version", 1)) + 1
            self._save_json(self._devices_file, self._devices)
        self.audit.log("kill_switch_activated")

    def reset_kill_switch(self) -> None:
        with self._lock:
            self._kill_switch_engaged = False
        self.audit.log("kill_switch_reset")

    def create_pairing_code(self, ttl_sec: int = 180) -> PairingChallenge:
        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge = PairingChallenge(code=code, expires_at=time.time() + ttl_sec)
        with self._lock:
            self._pairing = challenge
        self.audit.log("pairing_code_created", details={"ttl_sec": ttl_sec})
        return challenge

    def get_active_pairing_code(self) -> PairingChallenge | None:
        with self._lock:
            if self._pairing and not self._pairing.used and time.time() < self._pairing.expires_at:
                return self._pairing
        return None

    def _check_rate_limit(self, client_key: str) -> tuple[bool, int]:
        now = time.time()
        with self._lock:
            until = self._locked_until.get(client_key, 0.0)
            if now < until:
                return False, int(until - now)
        return True, 0

    def _record_failure(self, client_key: str) -> bool:
        now = time.time()
        window = 300.0
        locked = False
        with self._lock:
            attempts = [t for t in self._failures.get(client_key, []) if now - t < window]
            attempts.append(now)
            self._failures[client_key] = attempts
            if len(attempts) >= self.settings.max_auth_failures:
                self._locked_until[client_key] = now + self.settings.lockout_sec
                self._failures[client_key] = []
                locked = True
        self.audit.log("login_failed", details={"locked_out": locked})
        if locked:
            self.audit.log("lockout_triggered", details={"duration_sec": self.settings.lockout_sec})
        return locked

    def _clear_failures(self, client_key: str) -> None:
        with self._lock:
            self._failures.pop(client_key, None)
            self._locked_until.pop(client_key, None)

    def pair_device(
        self,
        pairing_code: str,
        passphrase: str,
        device_name: str,
        client_key: str,
    ) -> dict[str, Any]:
        allowed, wait_sec = self._check_rate_limit(client_key)
        if not allowed:
            raise PermissionError(f"Too many failed attempts. Retry in {wait_sec}s.")
        if self.is_kill_switch_engaged():
            raise PermissionError("Host panic kill-switch is active.")
        if len(passphrase) < 8:
            raise ValueError("Master passphrase must be at least 8 characters.")

        with self._lock:
            challenge = self._pairing
            if (
                challenge is None
                or challenge.used
                or time.time() > challenge.expires_at
                or not hmac.compare_digest(challenge.code, pairing_code.strip())
            ):
                pass_ok = False
            else:
                pass_ok = True

        if not pass_ok:
            self._record_failure(client_key)
            raise PermissionError("Invalid or expired pairing code.")

        with self._lock:
            if "passphrase" not in self._auth_data:
                self._auth_data["passphrase"] = _hash_passphrase(passphrase)
                self._save_json(self._auth_file, self._auth_data)
            elif not _verify_passphrase(passphrase, self._auth_data["passphrase"]):
                passphrase_match = False
            else:
                passphrase_match = True
            if "passphrase_match" in locals() and not passphrase_match:
                raise_bad_pass = True
            else:
                raise_bad_pass = False
                if self._pairing:
                    self._pairing.used = True

        if raise_bad_pass:
            self._record_failure(client_key)
            raise PermissionError("Incorrect master passphrase.")

        self._clear_failures(client_key)
        device_id = str(uuid.uuid4())
        safe_name = (device_name or "Phone").strip()[:48] or "Phone"
        now = int(time.time())
        with self._lock:
            self._devices[device_id] = {
                "device_id": device_id,
                "name": safe_name,
                "created_at": now,
                "last_seen": now,
                "revoked": False,
                "token_version": 1,
            }
            self._save_json(self._devices_file, self._devices)

        token = self._issue_jwt(device_id, token_version=1)
        self.audit.log("device_paired", device_id=device_id, details={"name": safe_name})
        return {"token": token, "device_id": device_id, "device_name": safe_name}

    def login_device(self, device_id: str, passphrase: str, client_key: str) -> dict[str, Any]:
        allowed, wait_sec = self._check_rate_limit(client_key)
        if not allowed:
            raise PermissionError(f"Too many failed attempts. Retry in {wait_sec}s.")
        if self.is_kill_switch_engaged():
            raise PermissionError("Host panic kill-switch is active.")
        if not self.is_initialized():
            raise PermissionError("Host is not paired yet. Use the 6-digit pairing code first.")

        with self._lock:
            dev = self._devices.get(device_id)
            pass_ok = _verify_passphrase(passphrase, self._auth_data["passphrase"])

        if not dev or dev.get("revoked") or not pass_ok:
            self._record_failure(client_key)
            raise PermissionError("Invalid credentials or device revoked.")

        self._clear_failures(client_key)
        with self._lock:
            dev["last_seen"] = int(time.time())
            version = int(dev.get("token_version", 1))
            self._save_json(self._devices_file, self._devices)

        token = self._issue_jwt(device_id, token_version=version)
        self.audit.log("login_success", device_id=device_id)
        return {"token": token, "device_id": device_id, "device_name": dev["name"]}

    def _issue_jwt(self, device_id: str, token_version: int) -> str:
        now = int(time.time())
        payload = {
            "sub": device_id,
            "ver": token_version,
            "iat": now,
            "exp": now + (self.settings.access_token_ttl_min * 60),
            "jti": secrets.token_hex(12),
        }
        return jwt.encode(payload, self._jwt_secret, algorithm="HS256")

    def verify_token(self, token: str) -> dict[str, Any]:
        if self.is_kill_switch_engaged():
            raise PermissionError("Host panic kill-switch is active.")
        try:
            payload = jwt.decode(token, self._jwt_secret, algorithms=["HS256"])
        except jwt.PyJWTError as exc:
            raise PermissionError("Invalid or expired session token.") from exc

        device_id = str(payload.get("sub", ""))
        version = int(payload.get("ver", 0))
        with self._lock:
            dev = self._devices.get(device_id)
            if not dev or dev.get("revoked") or int(dev.get("token_version", 1)) != version:
                raise PermissionError("Device session has been revoked.")
            dev["last_seen"] = int(time.time())
            self._save_json(self._devices_file, self._devices)
        return payload

    def grant_sudo(self, device_id: str, passphrase: str, client_key: str) -> int:
        allowed, wait_sec = self._check_rate_limit(client_key)
        if not allowed:
            raise PermissionError(f"Too many failed attempts. Retry in {wait_sec}s.")
        if not self.is_initialized() or not _verify_passphrase(passphrase, self._auth_data["passphrase"]):
            self._record_failure(client_key)
            raise PermissionError("Incorrect master passphrase.")
        self._clear_failures(client_key)
        expires_at = time.time() + self.settings.sudo_ttl_sec
        with self._lock:
            self._sudo_grants[device_id] = expires_at
        self.audit.log("sudo_unlocked", device_id=device_id, details={"ttl_sec": self.settings.sudo_ttl_sec})
        return self.settings.sudo_ttl_sec

    def has_sudo(self, device_id: str) -> bool:
        with self._lock:
            exp = self._sudo_grants.get(device_id, 0.0)
            return time.time() < exp

    def list_devices(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "device_id": d["device_id"],
                    "name": d["name"],
                    "created_at": d["created_at"],
                    "last_seen": d["last_seen"],
                    "revoked": bool(d.get("revoked", False)),
                }
                for d in self._devices.values()
            ]

    def revoke_device(self, target_device_id: str, actor_device_id: str) -> bool:
        with self._lock:
            dev = self._devices.get(target_device_id)
            if not dev:
                return False
            dev["revoked"] = True
            dev["token_version"] = int(dev.get("token_version", 1)) + 1
            self._sudo_grants.pop(target_device_id, None)
            self._save_json(self._devices_file, self._devices)
        self.audit.log("device_revoked", device_id=actor_device_id, details={"target_device_id": target_device_id})
        return True

    def is_allowed_ws_origin(self, origin: str | None, host_header: str | None) -> bool:
        """Prevent Cross-Site WebSocket Hijacking (CSWSH) via strict Origin validation."""
        if not origin:
            return False
        parsed = urlparse(origin)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return False
        normalized = f"{parsed.scheme}://{parsed.netloc}".lower()

        if host_header:
            host_clean = host_header.strip().lower()
            if parsed.netloc.lower() == host_clean:
                return True

        with self._lock:
            if normalized in self._active_tunnel_origins:
                return True

        if normalized in {o.lower() for o in self.settings.allowed_origins}:
            return True

        # Allow local loopback development origins explicitly
        if parsed.hostname in {"127.0.0.1", "localhost", "::1"}:
            return True

        return False
