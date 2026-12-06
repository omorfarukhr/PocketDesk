"""CLI and standalone EXE entry point for PocketDesk Host Agent, Tunnel, QR, and Tray UI."""

from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path

import qrcode
import uvicorn

from agent.app import create_app
from agent.config import load_settings
from agent.tray import TrayController
from agent.tunnel import TunnelManager, ensure_cloudflared


def _configure_console_encoding() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _print_qr(url: str, qr_png_path: Path | None = None) -> None:
    qr = qrcode.QRCode(border=2)
    qr.add_data(url)
    qr.make(fit=True)

    if qr_png_path is not None:
        try:
            img = qr.make_image(fill_color="black", back_color="white")
            img.save(qr_png_path)
        except Exception:
            pass

    try:
        qr.print_ascii(invert=True)
    except UnicodeEncodeError:
        # Pure-ASCII fallback for cp1252/legacy Windows consoles
        matrix = qr.get_matrix()
        for row in matrix:
            print("".join("  " if cell else "##" for cell in row))
    sys.stdout.flush()


def main() -> int:
    multiprocessing.freeze_support()
    _configure_console_encoding()
    settings = load_settings()
    tray_ref: list[TrayController | None] = [None]
    qr_png_path = settings.data_dir / "pairing_qr.png"

    def on_ws_change(count: int) -> None:
        if tray_ref[0]:
            tray_ref[0].set_connected(count)

    app = create_app(settings=settings, on_connections_change=on_ws_change)
    security = app.state.security

    challenge = security.create_pairing_code(ttl_sec=180)
    local_url = f"http://{settings.host}:{settings.port}"

    print("=" * 60, flush=True)
    print("PocketDesk Host Agent", flush=True)
    print("=" * 60, flush=True)
    print(f"Local Loopback URL : {local_url}", flush=True)
    print(f"Runtime State Dir  : {settings.data_dir}", flush=True)
    print(f"6-Digit Pair Code  : {challenge.code}  (valid 3 minutes)", flush=True)
    print("-" * 60, flush=True)

    def on_tunnel_url(public_url: str) -> None:
        security.register_tunnel_url(public_url)
        pair_qr_url = f"{public_url.rstrip('/')}/#pair={challenge.code}"
        print(f"\n[VPN-Proof Tunnel Ready] Open on your phone or scan QR:\n  {public_url}\n", flush=True)
        _print_qr(pair_qr_url, qr_png_path=qr_png_path)
        print(f"\nPairing Code : {challenge.code}", flush=True)
        print(f"QR Image     : {qr_png_path}\n", flush=True)

    cloudflared_exe = ensure_cloudflared(settings.data_dir)
    tunnel = TunnelManager(
        local_port=settings.port,
        mode=settings.tunnel_mode,
        token=settings.tunnel_token,
        on_url=on_tunnel_url,
        exe_path=cloudflared_exe,
    )
    if tunnel.start():
        print("Starting outbound Cloudflare Tunnel (cloudflared)...", flush=True)
    else:
        print("[Notice] cloudflared unavailable. Running locally at", local_url, flush=True)

    config = uvicorn.Config(app, host=settings.host, port=settings.port, log_level="warning")
    server = uvicorn.Server(config)

    def new_pairing() -> str:
        c = security.create_pairing_code(ttl_sec=180)
        print(f"\n[New Pairing Code] {c.code} (valid 3 minutes)", flush=True)
        if tunnel.public_url:
            _print_qr(f"{tunnel.public_url.rstrip('/')}/#pair={c.code}", qr_png_path=qr_png_path)
        print(flush=True)
        return c.code

    def show_qr() -> None:
        if qr_png_path.exists() and os.name == "nt":
            os.startfile(str(qr_png_path))  # type: ignore[attr-defined]

    def retry_tunnel() -> None:
        print("\nRestarting Cloudflare Tunnel...", flush=True)
        tunnel.restart()

    def shutdown_all() -> None:
        tunnel.stop()
        server.should_exit = True

    if "--no-tray" not in sys.argv:
        tray = TrayController(
            on_new_pairing=new_pairing,
            on_kill_switch=security.engage_kill_switch,
            on_reset_kill=security.reset_kill_switch,
            on_exit=shutdown_all,
            on_show_qr=show_qr,
            on_retry_tunnel=retry_tunnel,
        )
        tray_ref[0] = tray
        tray.start()

    try:
        server.run()
    except Exception as exc:
        print(f"\n[Error] Server stopped unexpectedly: {exc}", flush=True)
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
