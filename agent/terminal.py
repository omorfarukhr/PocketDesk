"""Interactive Windows terminal session (ConPTY via pywinpty with pipe fallback)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from typing import Callable, Awaitable

try:
    from winpty import PtyProcess  # type: ignore
    HAS_WINPTY = True
except Exception:
    PtyProcess = None
    HAS_WINPTY = False


class TerminalSession:
    """Wraps a shell session for bidirectional WebSocket streaming."""

    def __init__(self, shell: str = "powershell.exe", cols: int = 100, rows: int = 30) -> None:
        self.shell = shell
        self.cols = cols
        self.rows = rows
        self._pty = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._closed = False

    def start(self) -> None:
        if HAS_WINPTY and os.name == "nt":
            self._pty = PtyProcess.spawn(self.shell, dimensions=(self.rows, self.cols))
        else:
            cmd = ["powershell.exe", "-NoLogo"] if os.name == "nt" else ["/bin/sh"]
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )

    def write(self, data: str) -> None:
        if self._closed:
            return
        if self._pty is not None:
            self._pty.write(data)
        elif self._proc is not None and self._proc.stdin is not None:
            self._proc.stdin.write(data.encode("utf-8", errors="ignore"))
            self._proc.stdin.flush()

    def resize(self, cols: int, rows: int) -> None:
        if self._pty is not None:
            try:
                self._pty.setwinsize(max(10, rows), max(20, cols))
            except Exception:
                pass

    async def stream_output(self, on_output: Callable[[str], Awaitable[None]]) -> None:
        loop = asyncio.get_running_loop()
        while not self._closed:
            if self._pty is not None:
                try:
                    chunk = await loop.run_in_executor(None, self._pty.read, 4096)
                    if chunk:
                        await on_output(chunk)
                    else:
                        await asyncio.sleep(0.05)
                except EOFError:
                    break
                except Exception:
                    await asyncio.sleep(0.05)
                    if not self._pty.isalive():
                        break
            elif self._proc is not None and self._proc.stdout is not None:
                chunk_bytes = await loop.run_in_executor(None, self._proc.stdout.read1, 4096)  # type: ignore[attr-defined]
                if not chunk_bytes:
                    break
                await on_output(chunk_bytes.decode("utf-8", errors="replace"))
            else:
                break

    def close(self) -> None:
        self._closed = True
        if self._pty is not None:
            try:
                self._pty.close(force=True)
            except Exception:
                pass
            self._pty = None
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
            self._proc = None
