"""Generate clean PNG app icons for PocketDesk PWA manifest."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

ICONS_DIR = Path(__file__).resolve().parent.parent / "web" / "icons"


def make_icon(size: int, out_path: Path) -> None:
    img = Image.new("RGBA", (size, size), (11, 17, 32, 255))
    draw = ImageDraw.Draw(img)
    pad = int(size * 0.10)
    radius = int(size * 0.22)
    stroke = max(4, int(size * 0.045))

    # Outer rounded frame
    draw.rounded_rectangle(
        (pad, pad, size - pad, size - pad),
        radius=radius,
        fill=(15, 23, 42, 255),
        outline=(56, 189, 248, 255),
        width=stroke,
    )
    # Monitor silhouette
    m_left = int(size * 0.24)
    m_top = int(size * 0.27)
    m_right = int(size * 0.76)
    m_bottom = int(size * 0.62)
    draw.rounded_rectangle(
        (m_left, m_top, m_right, m_bottom),
        radius=max(4, int(size * 0.04)),
        outline=(226, 232, 240, 255),
        width=max(3, int(size * 0.035)),
    )
    # Monitor stand
    cx = size // 2
    draw.rectangle(
        (cx - int(size * 0.05), m_bottom, cx + int(size * 0.05), int(size * 0.71)),
        fill=(56, 189, 248, 255),
    )
    draw.rounded_rectangle(
        (cx - int(size * 0.16), int(size * 0.70), cx + int(size * 0.16), int(size * 0.75)),
        radius=max(2, int(size * 0.02)),
        fill=(56, 189, 248, 255),
    )
    # Inner accent dot representing mobile link
    dot_r = max(4, int(size * 0.045))
    draw.ellipse((cx - dot_r, int(size * 0.445) - dot_r, cx + dot_r, int(size * 0.445) + dot_r), fill=(34, 197, 94, 255))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")


def main() -> int:
    make_icon(192, ICONS_DIR / "icon-192.png")
    make_icon(512, ICONS_DIR / "icon-512.png")
    ico_src = Image.open(ICONS_DIR / "icon-512.png")
    ico_src.save(
        ICONS_DIR / "pocketdesk.ico",
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("Generated icon-192.png, icon-512.png, and pocketdesk.ico")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
