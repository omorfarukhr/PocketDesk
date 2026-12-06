"""CLI and standalone EXE entry point for PocketDesk Host Agent, Tunnel, QR, and Tray UI."""

from __future__ import annotations

import multiprocessing
import sys

import qrcode
import uvicorn

from agent.app import create_app
from agent.config import load_settings
from agent.tray import TrayController
from agent.tunnel import TunnelManager, ensure_cloudflared


def _print_qr(url: str) -> None:
    qr = qrcode.QRCode(border=1)
    qr.add_data(url)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


def main() -> int:
    multiprocessing.freeze_support()
    settings = load_settings()
    tray_ref: list[TrayController | None] = [None]

    def on_ws_change(count: int) -> None:
        if tray_ref[0]:
            tray_ref[0].set_connected(count)

    app = create_app(settings=settings, on_connections_change=on_ws_change)
    security = app.state.security

    challenge = security.create_pairing_code(ttl_sec=180)
    local_url = f"http://{settings.host}:{settings.port}"

    print("=" * 60)
    print("PocketDesk Host Agent")
    print("=" * 60)
    print(f"Local Loopback URL : {local_url}")
    print(f"Runtime State Dir  : {settings.data_dir}")
    print(f"6-Digit Pair Code  : {challenge.code}  (valid 3 minutes)")
    print("-" * 60)

    def on_tunnel_url(public_url: str) -> None:
        security.register_tunnel_url(public_url)
        pair_qr_url = f"{public_url.rstrip('/')}/#pair={challenge.code}"
        print(f"\n[VPN-Proof Tunnel Ready] Open on your phone or scan QR:\n  {public_url}\n")
        _print_qr(pair_qr_url)
        print(f"\nPairing Code: {challenge.code}\n")

    cloudflared_exe = ensure_cloudflared(settings.data_dir)
    tunnel = TunnelManager(
        local_port=settings.port,
        mode=settings.tunnel_mode,
        token=settings.tunnel_token,
        on_url=on_tunnel_url,
        exe_path=cloudflared_exe,
    )
    if tunnel.start():
        print("Starting outbound Cloudflare Tunnel (cloudflared)...")
    else:
        print("[Notice] cloudflared unavailable. Running locally at", local_url)

    config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning")
    server = uvicorn.Server(config)

    def new_pairing() -> str:
        c = security.create_pairing_code(ttl_sec=180)
        print(f"\n[New Pairing Code] {c.code} (valid 3 minutes)")
        if tunnel.public_url:
            _print_qr(f"{tunnel.public_url.rstrip('/')}/#pair={c.code}")
        print()
        return c.code

    def shutdown_all() -> None:
        tunnel.stop()
        server.should_exit = True

    if "--no-tray" not in sys.argv:
        tray = TrayController(
            on_new_pairing=new_pairing,
            on_kill_switch=security.engage_kill_switch,
            on_reset_kill=security.reset_kill_switch,
            on_exit=shutdown_all,
        )
        tray_ref[0] = tray
        tray.start()

    try:
        server.run()
    except Exception as exc:
        print(f"\n[Error] Server stopped unexpectedly: {exc}")
        if getattr(sys, "frozen", False):
            input("Press Enter to exit...")
        return 1
    finally:
        tunnel.stop()
        if tray_ref[0]:
            tray_ref[0].stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
