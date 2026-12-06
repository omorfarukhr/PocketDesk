"""Tests for screen capture and cursor overlay rendering."""

from __future__ import annotations

from PIL import Image

from agent.screen import ScreenController


def test_draw_cursor_overlay_marks_pointer_pixels() -> None:
    img = Image.new("RGB", (320, 180), (0, 0, 0))
    ScreenController.draw_cursor_overlay(img, 100, 90)
    # Interior of the drawn cursor arrow must contain bright white pixels
    found_white = False
    for dx in range(1, 12):
        for dy in range(1, 16):
            if img.getpixel((100 + dx, 90 + dy)) == (255, 255, 255):
                found_white = True
                break
        if found_white:
            break
    assert found_white


def test_capture_jpeg_returns_valid_jpeg() -> None:
    ctrl = ScreenController()
    jpeg, src_w, src_h = ctrl.capture_jpeg(monitor_index=1, max_width=640, quality=50)
    assert src_w > 0
    assert src_h > 0
    assert jpeg[:2] == b"\xff\xd8"
