# PocketDesk

VPN-proof Windows PC remote control and file transfer Progressive Web App (PWA) with defense-in-depth security.

## Architecture

1. **Windows Host Agent (`agent/`)**: FastAPI + WebSocket server bound strictly to `127.0.0.1` (loopback only).
2. **Outbound Tunnel (`cloudflared`)**: Opens an outbound-only encrypted TLS 1.3 connection (`443`) to Cloudflare Edge, allowing access from any phone even when commercial VPNs are active on the phone or PC.
3. **Mobile PWA (`web/`)**: Served directly by the Host Agent using local Bootstrap 5 and Bootstrap Icons assets (no external CDNs).

## Key Features

- **Live Screen and Touch Control**: Adaptive JPEG streaming (`mss`), direct screen tap, relative touchpad gestures, virtual text typing, and Windows shortcut keys.
- **File Manager and Chunked Transfer**: Drive and folder navigation, streaming downloads, on-the-fly folder ZIP downloads, and 1 MB chunked uploads with SHA-256 verification.
- **Interactive Terminal**: PowerShell / ConPTY over WebSocket (requires Sudo verification).
- **System Controls**: CPU/RAM/Disk/Battery telemetry, volume and media keys, bidirectional clipboard sync, process manager, and power actions.

## Security Model

- **Zero Public Exposure**: Listens only on `127.0.0.1` by default.
- **Out-of-Repo Secrets**: JWT keys, PBKDF2 passphrase hashes, paired device registry, and `audit.log` are stored in `%LOCALAPPDATA%\PocketDesk`, never inside the repository.
- **Short-Lived Pairing + Device Binding**: Requires a 6-digit one-time pairing code (3-minute TTL) plus a Master Passphrase (min 8 chars). Each phone receives a unique `device_id` that can be revoked individually.
- **Sudo Mode**: Sensitive operations (power actions, terminal, file deletion, process kill, device revocation) require passphrase re-verification.
- **Brute-Force Lockout and Panic Kill Switch**: Automatic lockout after repeated auth failures plus a 1-click System Tray Kill Switch.
- **Web Security Hardening**: Strict CSP, `X-Frame-Options: DENY`, Fetch Metadata isolation, WebSocket `Origin` validation, and first-message WebSocket authentication (no tokens in query URLs).
- **Pre-Commit Leak Scanner**: `scripts/check_leaks.py` scans for IP addresses, MAC addresses, user profile paths, and secrets before commits.

## Quick Start (Windows)

1. Ensure Python 3.11+ is installed.
2. Run the launcher script (it automatically installs Python dependencies and downloads the official `cloudflared` binary into `%LOCALAPPDATA%\PocketDesk\bin` if missing):
   ```powershell
   .\scripts\start_pocketdesk.ps1
   ```
3. Scan the printed QR code (or open the tunnel URL) on your phone, enter the 6-digit pairing code and a Master Passphrase, and optionally install the PWA to your home screen.

## Standalone Windows EXE

Build a single-file Windows executable that automatically starts the server, downloads `cloudflared` if missing, shows the System Tray icon, and prints the QR code and pairing code on double-click:

```powershell
.\scripts\build_exe.ps1
```

The executable is output to `dist\PocketDesk-v<version>.exe` (gitignored).

## Android APK (`android/`)

You can also build the native Kotlin Android app (`PocketDesk.apk`) which wraps the HTTPS session with file upload/download support, saved hosts, and strict same-origin locking:

```powershell
.\scripts\build_apk.ps1
# Or automatically bump versionCode and patch version:
.\scripts\build_apk.ps1 -BumpPatch
```

The compiled APK is output to `dist\PocketDesk-v<version>.apk` (gitignored).

## Running Tests and Leak Check

```powershell
python scripts\check_leaks.py
pytest
```
