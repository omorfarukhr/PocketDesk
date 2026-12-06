"""Windows System Tray indicator and 1-click Panic Kill Switch."""

from __future__ import annotations

import threading
from typing import Callable

from PIL import Image, ImageDraw
import pystray


def _make_icon_image(color: str) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((6, 6, 58, 58), radius=14, outline=color, width=4)
    draw.rectangle((18, 20, 46, 38), outline=color, width=3)
    draw.rectangle((26, 42, 38, 46), fill=color)
    return img


class TrayController:
    """Runs a system tray icon showing active status and allowing instant session termination."""

    def __init__(
        self,
        on_new_pairing: Callable[[], str],
        on_kill_switch: Callable[[], None],
        on_reset_kill: Callable[[], None],
        on_exit: Callable[[], None],
        on_show_qr: Callable[[], None] | None = None,
        on_retry_tunnel: Callable[[], None] | None = None,
    ) -> None:
        self.on_new_pairing = on_new_pairing
        self.on_kill_switch = on_kill_switch
        self.on_reset_kill = on_reset_kill
        self.on_exit = on_exit
        self.on_show_qr = on_show_qr
        self.on_retry_tunnel = on_retry_tunnel
        self._icon: pystray.Icon | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        items = [
            pystray.MenuItem("New Pairing Code", self._handle_pairing),
        ]
        if self.on_show_qr is not None:
            items.append(pystray.MenuItem("Show Pairing QR", self._handle_show_qr))
        if self.on_retry_tunnel is not None:
            items.append(pystray.MenuItem("Retry Tunnel", self._handle_retry_tunnel))
        items.extend(
            [
                pystray.MenuItem("Panic Kill Switch (Disconnect All)", self._handle_kill),
                pystray.MenuItem("Reset Kill Switch", self._handle_reset),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Exit PocketDesk", self._handle_exit),
            ]
        )
        menu = pystray.Menu(*items)
        self._icon = pystray.Icon("PocketDesk", _make_icon_image("#38bdf8"), "PocketDesk Agent (Ready)", menu)
        self._thread = threading.Thread(target=self._icon.run, daemon=True)
        self._thread.start()

    def set_connected(self, active_count: int) -> None:
        if not self._icon:
            return
        if active_count > 0:
            self._icon.icon = _make_icon_image("#22c55e")
            self._icon.title = f"PocketDesk Agent (Connected: {active_count})"
        else:
            self._icon.icon = _make_icon_image("#38bdf8")
            self._icon.title = "PocketDesk Agent (Ready)"

    def _handle_pairing(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        code = self.on_new_pairing()
        try:
            icon.notify(f"6-digit Pairing Code: {code} (valid 3 min)", "PocketDesk Pairing")
        except Exception:
            pass

    def _handle_show_qr(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        if self.on_show_qr:
            self.on_show_qr()

    def _handle_retry_tunnel(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        if self.on_retry_tunnel:
            self.on_retry_tunnel()

    def _handle_kill(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self.on_kill_switch()
        icon.icon = _make_icon_image("#ef4444")
        icon.title = "PocketDesk Agent (LOCKED)"
        try:
            icon.notify("All remote sessions terminated.", "PocketDesk Kill Switch")
        except Exception:
            pass

    def _handle_reset(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        self.on_reset_kill()
        icon.icon = _make_icon_image("#38bdf8")
        icon.title = "PocketDesk Agent (Ready)"

    def _handle_exit(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        icon.stop()
        self.on_exit()

    def stop(self) -> None:
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass
