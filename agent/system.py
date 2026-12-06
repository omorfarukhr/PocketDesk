"""System telemetry, audio control, clipboard sync, process management, and power actions."""

from __future__ import annotations

import os
import subprocess
from typing import Any

import psutil
import pyperclip

from agent.screen import ScreenController

IS_WINDOWS = os.name == "nt"


class SystemController:
    """Provides A-to-Z Windows system control without exposing sensitive NIC/MAC/IP identifiers."""

    def __init__(self, screen: ScreenController) -> None:
        self.screen = screen

    def get_stats(self) -> dict[str, Any]:
        mem = psutil.virtual_memory()
        battery = psutil.sensors_battery()
        disks: list[dict[str, Any]] = []
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disks.append(
                    {
                        "mount": part.mountpoint,
                        "total_gb": round(usage.total / (1024**3), 1),
                        "used_gb": round(usage.used / (1024**3), 1),
                        "percent": usage.percent,
                    }
                )
            except OSError:
                continue

        return {
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "cpu_cores": psutil.cpu_count(logical=True),
            "memory_percent": mem.percent,
            "memory_used_gb": round(mem.used / (1024**3), 2),
            "memory_total_gb": round(mem.total / (1024**3), 2),
            "battery": (
                {
                    "percent": round(battery.percent, 1),
                    "plugged": bool(battery.power_plugged),
                }
                if battery
                else None
            ),
            "disks": disks,
            "volume": self.get_volume(),
        }

    def get_volume(self) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"level": None, "muted": False}
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL, CoInitialize, CoUninitialize
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            CoInitialize()
            try:
                devices = AudioUtilities.GetSpeakers()
                interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
                level = round(volume.GetMasterVolumeLevelScalar() * 100)
                muted = bool(volume.GetMute())
                return {"level": level, "muted": muted}
            finally:
                CoUninitialize()
        except Exception:
            return {"level": None, "muted": False}

    def set_volume(self, level: int | None = None, muted: bool | None = None) -> dict[str, Any]:
        if not IS_WINDOWS:
            return {"level": None, "muted": False}
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL, CoInitialize, CoUninitialize
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            CoInitialize()
            try:
                devices = AudioUtilities.GetSpeakers()
                interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                volume = cast(interface, POINTER(IAudioEndpointVolume))
                if level is not None:
                    scalar = max(0.0, min(1.0, float(level) / 100.0))
                    volume.SetMasterVolumeLevelScalar(scalar, None)
                if muted is not None:
                    volume.SetMute(1 if muted else 0, None)
                return {
                    "level": round(volume.GetMasterVolumeLevelScalar() * 100),
                    "muted": bool(volume.GetMute()),
                }
            finally:
                CoUninitialize()
        except Exception as exc:
            raise RuntimeError(f"Audio control failed: {exc}") from exc

    def media_action(self, action: str) -> None:
        mapping = {
            "play_pause": ["MEDIA_PLAY_PAUSE"],
            "next": ["MEDIA_NEXT"],
            "prev": ["MEDIA_PREV"],
            "stop": ["MEDIA_STOP"],
            "vol_up": ["VOLUME_UP"],
            "vol_down": ["VOLUME_DOWN"],
            "vol_mute": ["VOLUME_MUTE"],
        }
        keys = mapping.get(action)
        if not keys:
            raise ValueError("Unsupported media action.")
        self.screen.hotkey(keys)

    def get_clipboard(self) -> str:
        try:
            return pyperclip.paste() or ""
        except Exception:
            return ""

    def set_clipboard(self, text: str) -> None:
        pyperclip.copy(text)

    def list_processes(self, limit: int = 40) -> list[dict[str, Any]]:
        procs: list[dict[str, Any]] = []
        for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            try:
                info = proc.info
                mem_mb = round((info["memory_info"].rss if info.get("memory_info") else 0) / (1024 * 1024), 1)
                procs.append(
                    {
                        "pid": info["pid"],
                        "name": info["name"] or "unknown",
                        "mem_mb": mem_mb,
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        procs.sort(key=lambda p: p["mem_mb"], reverse=True)
        return procs[: max(1, min(limit, 100))]

    def kill_process(self, pid: int) -> None:
        if pid <= 4 or pid == os.getpid():
            raise PermissionError("Refusing to terminate protected or host agent process.")
        proc = psutil.Process(pid)
        proc.terminate()

    def power_action(self, action: str) -> str:
        if not IS_WINDOWS:
            raise NotImplementedError("Power actions are implemented for Windows.")
        act = action.lower()
        if act == "lock":
            subprocess.Popen(["rundll32.exe", "user32.dll,LockWorkStation"])
            return "Workstation locked."
        if act == "sleep":
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
            return "Sleep triggered."
        if act == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "5"])
            return "Restart scheduled in 5 seconds."
        if act == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "5"])
            return "Shutdown scheduled in 5 seconds."
        if act == "abort":
            subprocess.Popen(["shutdown", "/a"])
            return "Scheduled shutdown/restart aborted."
        raise ValueError("Unsupported power action.")

    def launch_app(self, command: str) -> None:
        cmd = command.strip()
        if not cmd:
            raise ValueError("Command cannot be empty.")
        if IS_WINDOWS:
            subprocess.Popen(cmd, shell=True)
        else:
            raise NotImplementedError("App launcher is designed for Windows.")
