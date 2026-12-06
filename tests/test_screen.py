"""Tests for screen capture and cursor overlay rendering."""

from __future__ import annotations

from types import SimpleNamespace

from PIL import Image

from agent import screen as screen_mod
from agent.screen import ScreenController


def test_draw_cursor_overlay_marks_pointer_pixels() -> None:
    img = Image.new("RGB", (320, 180), (0, 0, 0))
    ScreenController.draw_cursor_overlay(img, 100, 90)
    found_white = False
    for dx in range(1, 12):
        for dy in range(1, 16):
            if img.getpixel((100 + dx, 90 + dy)) == (255, 255, 255):
                found_white = True
                break
        if found_white:
            break
    assert found_white


def test_capture_jpeg_with_cursor_overlay(monkeypatch) -> None:
    width, height = 640, 360
    bgra = bytes([0, 0, 0, 255] * (width * height))

    class FakeSct:
        monitors = [
            {"left": 0, "top": 0, "width": width, "height": height},
            {"left": 0, "top": 0, "width": width, "height": height},
        ]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def grab(self, mon):
            return SimpleNamespace(size=(width, height), bgra=bgra)

    monkeypatch.setattr(screen_mod.mss, "MSS", lambda: FakeSct())
    ctrl = ScreenController()
    monkeypatch.setattr(ctrl, "_get_cursor_pos", lambda: (160, 90))

    jpeg, src_w, src_h = ctrl.capture_jpeg(monitor_index=1, max_width=320, quality=60)
    assert (src_w, src_h) == (width, height)
    assert jpeg[:2] == b"\xff\xd8"
