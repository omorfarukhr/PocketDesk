"""FastAPI application for PocketDesk Host Agent (API, WebSockets, Security Headers, PWA)."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from fastapi import (
    Cookie,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from agent.audit import AuditLogger
from agent.config import Settings, load_settings
from agent.files import FileManager
from agent.screen import ScreenController
from agent.security import SecurityManager
from agent.system import SystemController
from agent.terminal import TerminalSession

SESSION_COOKIE_NAME = "pocketdesk_session"


def _resolve_web_dir() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")) / "web"
    return Path(__file__).resolve().parent.parent / "web"


WEB_DIR = _resolve_web_dir()


class PairRequest(BaseModel):
    pairing_code: str = Field(min_length=6, max_length=12)
    passphrase: str = Field(min_length=8, max_length=128)
    device_name: str = Field(default="Mobile Phone", max_length=48)


class LoginRequest(BaseModel):
    device_id: str = Field(min_length=8, max_length=64)
    passphrase: str = Field(min_length=8, max_length=128)


class SudoRequest(BaseModel):
    passphrase: str = Field(min_length=8, max_length=128)


class VolumeRequest(BaseModel):
    level: int | None = Field(default=None, ge=0, le=100)
    muted: bool | None = None


class MediaRequest(BaseModel):
    action: str


class ClipboardRequest(BaseModel):
    text: str = Field(max_length=100_000)


class PowerRequest(BaseModel):
    action: str


class LaunchRequest(BaseModel):
    command: str = Field(min_length=1, max_length=512)


class UploadCompleteRequest(BaseModel):
    upload_id: str
    dest_dir: str
    filename: str
    expected_sha256: str | None = None


class MkdirRequest(BaseModel):
    parent_path: str
    folder_name: str


class DeleteRequest(BaseModel):
    path: str


def _client_key(request: Request) -> str:
    cf_ip = request.headers.get("CF-Connecting-IP")
    if cf_ip:
        return cf_ip.strip()
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _is_https_request(request: Request) -> bool:
    proto = request.headers.get("X-Forwarded-Proto", "").lower()
    return proto == "https" or request.url.scheme == "https"


def _set_session_cookie(response: Response, request: Request, token: str, max_age: int) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        path="/",
    )


def create_app(
    settings: Settings | None = None,
    on_connections_change: Any = None,
) -> FastAPI:
    cfg = settings or load_settings()
    audit = AuditLogger(cfg.data_dir)
    security = SecurityManager(cfg, audit)
    screen = ScreenController()
    files = FileManager(file_root=cfg.file_root, staging_dir=cfg.data_dir / "uploads_staging")
    system = SystemController(screen)

    app = FastAPI(title="PocketDesk Host Agent", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = cfg
    app.state.audit = audit
    app.state.security = security
    app.state.screen = screen
    app.state.files = files
    app.state.system = system
    app.state.active_ws = set()

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next: Any) -> Response:
        # Fetch Metadata resource isolation for non-navigation cross-site requests
        sec_site = request.headers.get("Sec-Fetch-Site")
        sec_mode = request.headers.get("Sec-Fetch-Mode")
        if sec_site and sec_site == "cross-site":
            if not (sec_mode == "navigate" and request.method == "GET"):
                return JSONResponse({"detail": "Cross-site request blocked"}, status_code=403)

        response: Response = await call_next(request)
        response.headers["Vary"] = "Sec-Fetch-Dest, Sec-Fetch-Mode, Sec-Fetch-Site"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self'; "
            "img-src 'self' blob: data:; "
            "font-src 'self'; "
            "connect-src 'self' wss: ws:; "
            "object-src 'none'; "
            "base-uri 'none'; "
            "frame-ancestors 'none'; "
            "form-action 'self'"
        )
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=()"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
        return response

    def get_current_device(
        authorization: str | None = Header(default=None),
        pocketdesk_session: str | None = Cookie(default=None),
    ) -> dict[str, Any]:
        token = None
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        elif pocketdesk_session:
            token = pocketdesk_session
        if not token:
            raise HTTPException(status_code=401, detail="Authentication required.")
        try:
            return security.verify_token(token)
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    def require_sudo(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        device_id = str(device["sub"])
        if not security.has_sudo(device_id):
            raise HTTPException(status_code=403, detail="Sudo confirmation required. Re-enter passphrase.")
        return device

    # --- Auth Endpoints ---
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "initialized": security.is_initialized(),
            "kill_switch": security.is_kill_switch_engaged(),
        }

    @app.post("/api/auth/pair")
    def pair(req: PairRequest, request: Request, response: Response) -> dict[str, Any]:
        try:
            result = security.pair_device(
                pairing_code=req.pairing_code,
                passphrase=req.passphrase,
                device_name=req.device_name,
                client_key=_client_key(request),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        _set_session_cookie(response, request, result["token"], cfg.access_token_ttl_min * 60)
        return result

    @app.post("/api/auth/login")
    def login(req: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        try:
            result = security.login_device(
                device_id=req.device_id,
                passphrase=req.passphrase,
                client_key=_client_key(request),
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        _set_session_cookie(response, request, result["token"], cfg.access_token_ttl_min * 60)
        return result

    @app.post("/api/auth/logout")
    def logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(SESSION_COOKIE_NAME, path="/")
        response.headers["Clear-Site-Data"] = '"cookies", "storage"'
        return {"ok": True}

    @app.post("/api/auth/sudo")
    def sudo_unlock(
        req: SudoRequest,
        request: Request,
        device: dict[str, Any] = Depends(get_current_device),
    ) -> dict[str, Any]:
        try:
            ttl = security.grant_sudo(str(device["sub"]), req.passphrase, _client_key(request))
            return {"ok": True, "ttl_sec": ttl}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @app.get("/api/auth/status")
    def auth_status(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        dev_id = str(device["sub"])
        devices = {d["device_id"]: d for d in security.list_devices()}
        info = devices.get(dev_id, {})
        return {
            "device_id": dev_id,
            "device_name": info.get("name", "Device"),
            "sudo_active": security.has_sudo(dev_id),
        }

    @app.get("/api/auth/devices")
    def list_devices(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        return {"current_device_id": device["sub"], "devices": security.list_devices()}

    @app.post("/api/auth/devices/{target_device_id}/revoke")
    def revoke_device(
        target_device_id: str,
        device: dict[str, Any] = Depends(require_sudo),
    ) -> dict[str, bool]:
        ok = security.revoke_device(target_device_id, str(device["sub"]))
        if not ok:
            raise HTTPException(status_code=404, detail="Device not found.")
        return {"ok": True}

    @app.get("/api/audit")
    def get_audit(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        return {"events": audit.recent(50)}

    # --- Monitor & System Endpoints ---
    @app.get("/api/monitors")
    def monitors(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        return {"monitors": screen.list_monitors()}

    @app.get("/api/system/stats")
    def system_stats(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        return system.get_stats()

    @app.post("/api/system/volume")
    def set_volume(req: VolumeRequest, device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        try:
            return system.set_volume(level=req.level, muted=req.muted)
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/system/media")
    def media_action(req: MediaRequest, device: dict[str, Any] = Depends(get_current_device)) -> dict[str, bool]:
        try:
            system.media_action(req.action)
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/system/clipboard")
    def get_clipboard(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, str]:
        return {"text": system.get_clipboard()}

    @app.post("/api/system/clipboard")
    def set_clipboard(req: ClipboardRequest, device: dict[str, Any] = Depends(get_current_device)) -> dict[str, bool]:
        system.set_clipboard(req.text)
        return {"ok": True}

    @app.get("/api/system/processes")
    def list_processes(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        return {"processes": system.list_processes()}

    @app.post("/api/system/processes/{pid}/kill")
    def kill_process(pid: int, device: dict[str, Any] = Depends(require_sudo)) -> dict[str, bool]:
        try:
            system.kill_process(pid)
            audit.log("process_killed", device_id=str(device["sub"]), details={"pid": pid})
            return {"ok": True}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/system/power")
    def power_action(req: PowerRequest, device: dict[str, Any] = Depends(require_sudo)) -> dict[str, str]:
        try:
            msg = system.power_action(req.action)
            audit.log("power_action", device_id=str(device["sub"]), details={"action": req.action})
            return {"message": msg}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/system/launch")
    def launch_app(req: LaunchRequest, device: dict[str, Any] = Depends(require_sudo)) -> dict[str, bool]:
        try:
            system.launch_app(req.command)
            audit.log("app_launched", device_id=str(device["sub"]), details={"command": req.command})
            return {"ok": True}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- File Manager & Transfer Endpoints ---
    @app.get("/api/files/roots")
    def file_roots(device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        return {"roots": files.list_roots()}

    @app.get("/api/files/list")
    def file_list(path: str = "", device: dict[str, Any] = Depends(get_current_device)) -> dict[str, Any]:
        try:
            return files.list_dir(path)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/files/download")
    def file_download(path: str, device: dict[str, Any] = Depends(get_current_device)) -> FileResponse:
        try:
            target = files.resolve_safe(path)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not target.is_file():
            raise HTTPException(status_code=404, detail="File not found.")
        audit.log("file_downloaded", device_id=str(device["sub"]), details={"name": target.name})
        return FileResponse(path=target, filename=target.name, media_type="application/octet-stream")

    @app.get("/api/files/download-zip")
    def file_download_zip(path: str, device: dict[str, Any] = Depends(get_current_device)) -> FileResponse:
        try:
            source = files.resolve_safe(path)
            zip_path = files.create_zip_temp(path)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        audit.log("file_downloaded_zip", device_id=str(device["sub"]), details={"name": source.name})
        return FileResponse(
            path=zip_path,
            filename=f"{source.name}.zip",
            media_type="application/zip",
            background=BackgroundTask(lambda p=zip_path: p.unlink(missing_ok=True)),
        )

    @app.post("/api/files/upload/chunk")
    async def upload_chunk(
        upload_id: str = Form(...),
        chunk_index: int = Form(...),
        chunk: UploadFile = File(...),
        device: dict[str, Any] = Depends(get_current_device),
    ) -> dict[str, Any]:
        data = await chunk.read()
        try:
            written = files.save_chunk(upload_id=upload_id, chunk_index=chunk_index, data=data)
            return {"ok": True, "bytes_staged": written}
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/files/upload/complete")
    def upload_complete(
        req: UploadCompleteRequest,
        device: dict[str, Any] = Depends(get_current_device),
    ) -> dict[str, Any]:
        try:
            res = files.finalize_upload(
                upload_id=req.upload_id,
                dest_dir=req.dest_dir,
                filename=req.filename,
                expected_sha256=req.expected_sha256,
            )
            audit.log("file_uploaded", device_id=str(device["sub"]), details={"name": Path(res["path"]).name, "size": res["size"]})
            return res
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except (ValueError, FileNotFoundError, NotADirectoryError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/files/mkdir")
    def make_dir(req: MkdirRequest, device: dict[str, Any] = Depends(get_current_device)) -> dict[str, str]:
        try:
            created = files.mkdir(req.parent_path, req.folder_name)
            return {"path": str(created)}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/files/delete")
    def delete_file(req: DeleteRequest, device: dict[str, Any] = Depends(require_sudo)) -> dict[str, bool]:
        try:
            files.delete_path(req.path)
            audit.log("file_deleted", device_id=str(device["sub"]), details={"name": Path(req.path).name})
            return {"ok": True}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # --- WebSocket Authentication Helper (Origin + First-Message / Cookie) ---
    async def authenticate_ws(websocket: WebSocket, require_sudo_flag: bool = False) -> dict[str, Any] | None:
        origin = websocket.headers.get("origin")
        host_header = websocket.headers.get("host")
        if not security.is_allowed_ws_origin(origin, host_header):
            await websocket.close(code=4403)
            return None

        await websocket.accept()
        token = websocket.cookies.get(SESSION_COOKIE_NAME)
        if not token:
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=5.0)
                msg = json.loads(raw)
                if msg.get("type") == "auth":
                    token = str(msg.get("token", ""))
            except Exception:
                await websocket.close(code=4401)
                return None

        if not token:
            await websocket.close(code=4401)
            return None

        try:
            payload = security.verify_token(token)
        except PermissionError:
            await websocket.close(code=4401)
            return None

        if require_sudo_flag and not security.has_sudo(str(payload["sub"])):
            await websocket.send_json({"type": "error", "detail": "Sudo confirmation required."})
            await websocket.close(code=4403)
            return None

        await websocket.send_json({"type": "auth_ok", "device_id": payload["sub"]})
        return payload

    # --- Live Screen & Mouse/Keyboard Control WebSocket ---
    @app.websocket("/ws/control")
    async def ws_control(websocket: WebSocket) -> None:
        device = await authenticate_ws(websocket)
        if not device:
            return

        app.state.active_ws.add(websocket)
        if on_connections_change:
            on_connections_change(len(app.state.active_ws))

        streaming = False
        monitor_idx = 1
        fps = 10
        quality = 84
        max_width = 1920
        stop_flag = False

        async def stream_loop() -> None:
            loop = asyncio.get_running_loop()
            while not stop_flag:
                if streaming:
                    try:
                        jpeg, _, _ = await loop.run_in_executor(
                            None, screen.capture_jpeg, monitor_idx, max_width, quality
                        )
                        await websocket.send_bytes(jpeg)
                    except Exception:
                        break
                    await asyncio.sleep(max(0.05, 1.0 / max(1, min(20, fps))))
                else:
                    await asyncio.sleep(0.15)

        async def heartbeat_loop() -> None:
            while not stop_flag:
                await asyncio.sleep(15)
                try:
                    await websocket.send_json({"type": "ping"})
                except Exception:
                    break

        stream_task = asyncio.create_task(stream_loop())
        hb_task = asyncio.create_task(heartbeat_loop())

        try:
            while True:
                raw = await websocket.receive_text()
                msg = json.loads(raw)
                mtype = msg.get("type")

                if mtype == "pong":
                    continue
                if mtype == "screen_start":
                    monitor_idx = int(msg.get("monitor", 1))
                    fps = int(msg.get("fps", 10))
                    quality = int(msg.get("quality", 84))
                    max_width = int(msg.get("max_width", 1920))
                    streaming = True
                elif mtype == "screen_stop":
                    streaming = False
                elif mtype == "screen_config":
                    monitor_idx = int(msg.get("monitor", monitor_idx))
                    fps = int(msg.get("fps", fps))
                    quality = int(msg.get("quality", quality))
                    max_width = int(msg.get("max_width", max_width))
                elif mtype == "mouse_move":
                    screen.move_relative(int(msg.get("dx", 0)), int(msg.get("dy", 0)))
                elif mtype == "mouse_abs":
                    screen.move_normalized(float(msg.get("nx", 0.5)), float(msg.get("ny", 0.5)), monitor_idx)
                elif mtype == "mouse_click":
                    screen.click(str(msg.get("button", "left")), bool(msg.get("double", False)))
                elif mtype == "mouse_btn":
                    screen.mouse_button(str(msg.get("button", "left")), bool(msg.get("down", True)))
                elif mtype == "mouse_scroll":
                    screen.scroll(int(msg.get("delta", 0)))
                elif mtype == "type_text":
                    screen.type_text(str(msg.get("text", "")))
                elif mtype == "hotkey":
                    keys = msg.get("keys", [])
                    if isinstance(keys, list):
                        screen.hotkey([str(k) for k in keys])
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            stop_flag = True
            stream_task.cancel()
            hb_task.cancel()
            app.state.active_ws.discard(websocket)
            if on_connections_change:
                on_connections_change(len(app.state.active_ws))

    # --- Interactive Terminal WebSocket (Sudo Required) ---
    @app.websocket("/ws/terminal")
    async def ws_terminal(websocket: WebSocket) -> None:
        device = await authenticate_ws(websocket, require_sudo_flag=True)
        if not device:
            return

        audit.log("terminal_session_started", device_id=str(device["sub"]))
        term = TerminalSession()
        term.start()

        async def send_out(chunk: str) -> None:
            await websocket.send_json({"type": "output", "data": chunk})

        out_task = asyncio.create_task(term.stream_output(send_out))
        try:
            while True:
                raw = await websocket.receive_text()
                msg = json.loads(raw)
                mtype = msg.get("type")
                if mtype == "input":
                    term.write(str(msg.get("data", "")))
                elif mtype == "resize":
                    term.resize(int(msg.get("cols", 100)), int(msg.get("rows", 30)))
                elif mtype == "pong":
                    continue
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            out_task.cancel()
            term.close()

    # --- Serve PWA Static Files ---
    @app.get("/manifest.webmanifest")
    def manifest() -> FileResponse:
        return FileResponse(WEB_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    @app.get("/sw.js")
    def service_worker() -> FileResponse:
        return FileResponse(WEB_DIR / "sw.js", media_type="application/javascript")

    @app.get("/")
    def index() -> HTMLResponse:
        html_path = WEB_DIR / "index.html"
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

    return app
