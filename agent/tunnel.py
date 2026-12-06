"""VPN-proof outbound tunnel manager using Cloudflare Tunnel (cloudflared)."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import threading
import urllib.request
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

TRYCLOUDFLARE_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com", re.IGNORECASE)
CLOUDFLARED_WIN_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"


def find_cloudflared() -> str | None:
    """Locate cloudflared binary on PATH, PocketDesk AppData bin, or standard Windows install locations."""
    found = shutil.which("cloudflared")
    if found:
        return found
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        candidates = [
            local_app / "PocketDesk" / "bin" / "cloudflared.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "cloudflared" / "cloudflared.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "cloudflared" / "cloudflared.exe",
            local_app / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe",
        ]
        winget_pkgs = local_app / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.exists():
            candidates.extend(winget_pkgs.glob("Cloudflare.cloudared*/*cloudflared*.exe"))
        for cand in candidates:
            if cand.exists():
                return str(cand)
    return None


def ensure_cloudflared(data_dir: Path) -> str | None:
    """Ensure cloudflared exists, downloading the official Windows binary into AppData if needed."""
    found = find_cloudflared()
    if found:
        return found
    if os.name != "nt":
        return None
    bin_dir = data_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe_path = bin_dir / "cloudflared.exe"
    tmp_path = bin_dir / "cloudflared.exe.tmp"
    try:
        print("Downloading official cloudflared binary (first run only)...")
        urllib.request.urlretrieve(CLOUDFLARED_WIN_URL, tmp_path)
        tmp_path.replace(exe_path)
        return str(exe_path)
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        print(f"[Notice] Could not download cloudflared automatically: {exc}")
        return None


class TunnelManager:
    """Starts and supervises an outbound-only cloudflared tunnel to localhost."""

    def __init__(
        self,
        local_port: int,
        mode: str = "quick",
        token: str | None = None,
        on_url: Callable[[str], None] | None = None,
        exe_path: str | None = None,
    ) -> None:
        self.local_port = local_port
        self.mode = mode
        self.token = token
        self.on_url = on_url
        self.exe_path = exe_path
        self.public_url: str | None = None
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(self) -> bool:
        exe = self.exe_path or find_cloudflared()
        if not exe:
            return False

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._supervise_loop, daemon=True)
        self._thread.start()
        return True

    def _spawn_process(self) -> subprocess.Popen[str]:
        exe = self.exe_path or find_cloudflared()
        if not exe:
            raise FileNotFoundError("cloudflared not found")
        target = f"http://127.0.0.1:{self.local_port}"
        if self.mode == "named" and self.token:
            cmd = [exe, "tunnel", "--no-autoupdate", "run", "--token", self.token]
        else:
            cmd = [exe, "tunnel", "--no-autoupdate", "--url", target]
        popen_kwargs: dict[str, object] = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        return subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **popen_kwargs,  # type: ignore[arg-type]
        )

    def _supervise_loop(self) -> None:
        max_attempts = 5
        for attempt in range(1, max_attempts + 1):
            if self._stop_event.is_set():
                return
            try:
                self._proc = self._spawn_process()
            except Exception as exc:
                print(f"\n[Tunnel Error] Failed to start cloudflared: {exc}", flush=True)
                return

            self.public_url = None
            pending_url: str | None = None
            notified = False
            recent_lines: list[str] = []
            try:
                assert self._proc.stdout is not None
                for line in self._proc.stdout:
                    if self._stop_event.is_set():
                        return
                    stripped = line.strip()
                    if stripped:
                        recent_lines.append(stripped)
                        if len(recent_lines) > 10:
                            recent_lines.pop(0)
                    match = TRYCLOUDFLARE_RE.search(line)
                    if match and not pending_url:
                        pending_url = match.group(0)
                        print(f"Tunnel assigned: {pending_url} (waiting for edge registration & DNS...)", flush=True)
                    if pending_url and not notified and "Registered tunnel connection" in line:
                        self._wait_dns_ready(pending_url)
                        self.public_url = pending_url
                        notified = True
                        if self.on_url:
                            self.on_url(self.public_url)
            except Exception as exc:
                print(f"\n[Tunnel Monitor Error] {exc}", flush=True)

            if self._stop_event.is_set() or self.public_url:
                return

            print("\n[Tunnel Notice] cloudflared exited before providing a URL:", flush=True)
            for err_line in recent_lines[-3:]:
                print(f"  {err_line}", flush=True)
            if attempt < max_attempts:
                wait_sec = 15 * attempt
                print(f"Retrying tunnel in {wait_sec}s (attempt {attempt + 1}/{max_attempts})...", flush=True)
                if self._stop_event.wait(wait_sec):
                    return

    def _wait_dns_ready(self, url: str, timeout_sec: float = 10.0) -> None:
        host = urlparse(url).hostname
        if not host:
            return
        deadline = threading.Event()
        elapsed = 0.0
        while elapsed < timeout_sec and not self._stop_event.is_set():
            try:
                socket.getaddrinfo(host, 443)
                return
            except OSError:
                if deadline.wait(0.8):
                    return
                elapsed += 0.8

    def restart(self) -> bool:
        self.stop()
        return self.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        self.public_url = None
