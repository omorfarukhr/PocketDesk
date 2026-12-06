"""Fast screen capture and Windows SendInput mouse/keyboard controller."""

from __future__ import annotations

import ctypes
import io
import os
import threading
import time
from ctypes import wintypes
from typing import Any

import mss
from PIL import Image

IS_WINDOWS = os.name == "nt"

# Windows SendInput structures and virtual-key codes
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_MAP: dict[str, int] = {
    "BACKSPACE": 0x08,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "SHIFT": 0x10,
    "CTRL": 0x11,
    "ALT": 0x12,
    "PAUSE": 0x13,
    "CAPSLOCK": 0x14,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "END": 0x23,
    "HOME": 0x24,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
    "PRINTSCREEN": 0x2C,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "WIN": 0x5B,
    "LWIN": 0x5B,
    "F1": 0x70,
    "F2": 0x71,
    "F3": 0x72,
    "F4": 0x73,
    "F5": 0x74,
    "F6": 0x75,
    "F7": 0x76,
    "F8": 0x77,
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
    "VOLUME_MUTE": 0xAD,
    "VOLUME_DOWN": 0xAE,
    "VOLUME_UP": 0xAF,
    "MEDIA_NEXT": 0xB0,
    "MEDIA_PREV": 0xB1,
    "MEDIA_STOP": 0xB2,
    "MEDIA_PLAY_PAUSE": 0xB3,
}

for _ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK_MAP[_ch] = ord(_ch)


if IS_WINDOWS:
    ULONG_PTR = ctypes.POINTER(ctypes.c_ulong)

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUTunion(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [
            ("type", wintypes.DWORD),
            ("union", _INPUTunion),
        ]

    _user32 = ctypes.windll.user32
    _SendInput = _user32.SendInput
    _GetSystemMetrics = _user32.GetSystemMetrics


class ScreenController:
    """Captures monitor frames and injects mouse/keyboard events."""

    def __init__(self) -> None:
        self._input_lock = threading.Lock()

    def list_monitors(self) -> list[dict[str, Any]]:
        with mss.mss() as sct:
            return [
                {
                    "index": idx,
                    "width": mon["width"],
                    "height": mon["height"],
                    "left": mon["left"],
                    "top": mon["top"],
                }
                for idx, mon in enumerate(sct.monitors)
                if idx > 0
            ]

    def capture_jpeg(self, monitor_index: int = 1, max_width: int = 1280, quality: int = 65) -> tuple[bytes, int, int]:
        """Capture screen as compressed JPEG bytes and return (jpeg_bytes, src_w, src_h)."""
        with mss.mss() as sct:
            monitors = sct.monitors
            idx = monitor_index if 1 <= monitor_index < len(monitors) else 1
            mon = monitors[idx]
            raw = sct.grab(mon)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            src_w, src_h = img.size
            if max_width > 0 and src_w > max_width:
                ratio = max_width / float(src_w)
                img = img.resize((max_width, max(1, int(src_h * ratio))), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=max(20, min(95, quality)), optimize=False)
            return buf.getvalue(), src_w, src_h

    def _send_inputs(self, *inputs: Any) -> None:
        if not IS_WINDOWS or not inputs:
            return
        arr = (INPUT * len(inputs))(*inputs)
        with self._input_lock:
            _SendInput(len(inputs), arr, ctypes.sizeof(INPUT))

    def move_relative(self, dx: int, dy: int) -> None:
        if not IS_WINDOWS:
            return
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(dx=int(dx), dy=int(dy), mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=None)
        self._send_inputs(inp)

    def move_normalized(self, nx: float, ny: float, monitor_index: int = 1) -> None:
        """Move pointer using normalized coordinates [0.0..1.0] across the chosen monitor."""
        if not IS_WINDOWS:
            return
        nx = max(0.0, min(1.0, float(nx)))
        ny = max(0.0, min(1.0, float(ny)))
        with mss.mss() as sct:
            idx = monitor_index if 1 <= monitor_index < len(sct.monitors) else 1
            mon = sct.monitors[idx]
            target_x = mon["left"] + int(nx * mon["width"])
            target_y = mon["top"] + int(ny * mon["height"])

        v_left = _GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        v_top = _GetSystemMetrics(77)   # SM_YVIRTUALSCREEN
        v_w = max(1, _GetSystemMetrics(78))  # SM_CXVIRTUALSCREEN
        v_h = max(1, _GetSystemMetrics(79))  # SM_CYVIRTUALSCREEN

        abs_x = int(((target_x - v_left) * 65535) / max(1, v_w - 1))
        abs_y = int(((target_y - v_top) * 65535) / max(1, v_h - 1))

        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=abs_x,
            dy=abs_y,
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | 0x4000,  # MOUSEEVENTF_VIRTUALDESK
            time=0,
            dwExtraInfo=None,
        )
        self._send_inputs(inp)

    def click(self, button: str = "left", double: bool = False) -> None:
        if not IS_WINDOWS:
            return
        btn = button.lower()
        if btn == "right":
            down_f, up_f = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
        elif btn == "middle":
            down_f, up_f = MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP
        else:
            down_f, up_f = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP

        count = 2 if double else 1
        for i in range(count):
            d = INPUT(type=INPUT_MOUSE)
            d.union.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=down_f, time=0, dwExtraInfo=None)
            u = INPUT(type=INPUT_MOUSE)
            u.union.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=up_f, time=0, dwExtraInfo=None)
            self._send_inputs(d, u)
            if i == 0 and count > 1:
                time.sleep(0.04)

    def mouse_button(self, button: str, down: bool) -> None:
        if not IS_WINDOWS:
            return
        btn = button.lower()
        if btn == "right":
            flag = MOUSEEVENTF_RIGHTDOWN if down else MOUSEEVENTF_RIGHTUP
        elif btn == "middle":
            flag = MOUSEEVENTF_MIDDLEDOWN if down else MOUSEEVENTF_MIDDLEUP
        else:
            flag = MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=flag, time=0, dwExtraInfo=None)
        self._send_inputs(inp)

    def scroll(self, delta: int) -> None:
        if not IS_WINDOWS:
            return
        # Windows wheel clicks are multiples of 120; positive scrolls up.
        amt = int(delta) * 120
        inp = INPUT(type=INPUT_MOUSE)
        inp.union.mi = MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=ctypes.c_ulong(amt).value,
            dwFlags=MOUSEEVENTF_WHEEL,
            time=0,
            dwExtraInfo=None,
        )
        self._send_inputs(inp)

    def type_text(self, text: str) -> None:
        if not IS_WINDOWS or not text:
            return
        inputs: list[INPUT] = []
        for ch in text[:500]:
            if ch == "\n":
                self.hotkey(["ENTER"])
                continue
            code = ord(ch)
            down = INPUT(type=INPUT_KEYBOARD)
            down.union.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=None)
            up = INPUT(type=INPUT_KEYBOARD)
            up.union.ki = KEYBDINPUT(
                wVk=0,
                wScan=code,
                dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=None,
            )
            inputs.extend((down, up))
        if inputs:
            self._send_inputs(*inputs)

    def hotkey(self, keys: list[str]) -> None:
        if not IS_WINDOWS or not keys:
            return
        vks = [VK_MAP[k.upper()] for k in keys if k.upper() in VK_MAP]
        if not vks:
            return
        downs = []
        ups = []
        for vk in vks:
            d = INPUT(type=INPUT_KEYBOARD)
            d.union.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=None)
            downs.append(d)
        for vk in reversed(vks):
            u = INPUT(type=INPUT_KEYBOARD)
            u.union.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=None)
            ups.append(u)
        self._send_inputs(*downs, *ups)
