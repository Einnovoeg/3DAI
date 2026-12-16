"""3DAI HTTP API and web UI server."""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import shutil
import socket
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import qrcode
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import APP_NAME, PACKAGE_VERSION, __version__, config, inputs, model_setup, pipeline
from .errors import ForgeError, UserError
from .exporters import MIME as FORMAT_MIME, formats_catalog
from .headset import tunnel
from .jobs import JobManager
from .options import DEFAULT_OPTIONS, normalize_options
from .util import (
    JOBS_DIR,
    WEB_DIR,
    ensure_dirs,
    file_kind,
    human_size,
    now_iso,
    safe_filename,
    unique_path,
    within,
)

MAX_UPLOAD = 500 * 1024 * 1024
ALLOWED_MODES = {
    "auto",
    "ai3d",
    "relief",
    "lithophane",
    "procedural",
    "designer",
    "cloud",
    "command",
    "import",
    "convert",
    "voice",
}

ensure_dirs()
manager = JobManager()
MODEL_TASKS = model_setup.DownloadTasks()
app = FastAPI(title=APP_NAME, version=PACKAGE_VERSION)
app.state.port = int(os.environ.get("FORGE_PORT", "7860"))


LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}


def _is_local_request(request: Request) -> bool:
    host = (request.headers.get("host") or "").split(":")[0].strip("[]").lower()
    forwarded = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for")
    return host in LOCAL_HOSTS and not forwarded


@app.middleware("http")
async def api_headers(request: Request, call_next):
    expected = tunnel.token
    supplied = (
        request.query_params.get("token")
        or request.headers.get("x-forge-token")
        or request.cookies.get("forge_tunnel")
    )
    authorized = bool(
        expected and supplied and secrets.compare_digest(supplied, expected)
    )
    local = _is_local_request(request)
    if (
        tunnel.running
        and not local
        and request.url.path.startswith("/api/")
        and request.url.path != "/api/health"
    ):
        if not authorized:
            return JSONResponse(
                {"detail": "This tunnel link is missing or has an invalid access token."},
                status_code=401,
            )
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            return JSONResponse(
                {
                    "detail": (
                        "Headset sessions are view-only. Generate or export on the computer."
                    )
                },
                status_code=403,
            )
    # State-changing requests must come from this app, not from another
    # website open in the same browser (CSRF protection). Browsers always send
    # an Origin header on cross-origin POST/PUT/DELETE requests.
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = request.headers.get("origin")
        if origin:
            origin_host = (urlparse(origin).hostname or "").lower()
            if origin_host not in LOCAL_HOSTS:
                return JSONResponse(
                    {"detail": "Cross-origin requests are not allowed."}, status_code=403
                )
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_UPLOAD:
                return JSONResponse({"detail": "Uploads are limited to 500 MB."}, status_code=413)
        except ValueError:
            pass
    response = await call_next(request)
    if authorized and request.query_params.get("token"):
        response.set_cookie(
            "forge_tunnel",
            expected or "",
            max_age=12 * 3600,
            httponly=True,
            samesite="lax",
            secure=not local,
        )
    # Baseline security headers for every local page and API response.
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "script-src 'self' 'unsafe-inline'; "
        "worker-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ForgeError)
async def forge_error_handler(request: Request, exc: ForgeError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.exception_handler(UserError)
async def user_error_handler(request: Request, exc: UserError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


@app.on_event("shutdown")
def shutdown() -> None:
    try:
        tunnel.stop()
    except Exception:
        pass
    manager.shutdown()


def public_state() -> Dict[str, Any]:
    return {
        "app": APP_NAME,
        "version": PACKAGE_VERSION,
        "engine_version": __version__,
        "config": config.public_config(),
        "capabilities": config.capabilities(),
        "formats": formats_catalog(),
        "model_setup": MODEL_TASKS.state(),
        "defaults": DEFAULT_OPTIONS,
        "data_dir": str(JOBS_DIR.parent),
        "max_upload_mb": MAX_UPLOAD // (1024 * 1024),
    }


@app.get("/api/health")
def health() -> Dict[str, Any]:
    return {"ok": True, "app": APP_NAME, "version": PACKAGE_VERSION, "time": now_iso()}


@app.get("/api/state")
def state() -> Dict[str, Any]:
    payload = public_state()
    payload["jobs"] = manager.list(limit=24)
    return payload


@app.get("/api/models")
def model_status() -> Dict[str, Any]:
    return MODEL_TASKS.state()


@app.post("/api/models/download")
async def model_download(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Download request must be JSON.")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Download request must be an object.")
    component = str(body.get("component") or "").strip().lower()
    try:
        return await asyncio.to_thread(
            MODEL_TASKS.start, component, bool(body.get("force"))
        )
    except model_setup.DownloadError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/jobs")
def list_jobs(limit: int = 60) -> Dict[str, Any]:
    limit = max(1, min(int(limit), 200))
    return {"jobs": manager.list(limit=limit)}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> Dict[str, Any]:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return manager.public(job)


@app.post("/api/jobs")
async def create_job(
    prompt: str = Form(""),
    mode: str = Form("auto"),
    options: str = Form("{}"),
    files: Optional[List[UploadFile]] = File(None),
) -> Dict[str, Any]:
    mode = (mode or "auto").lower()
    if mode not in ALLOWED_MODES:
        raise HTTPException(status_code=400, detail="Unknown generation mode.")
    try:
        parsed_options = json.loads(options) if isinstance(options, str) and options.strip() else {}
        if not isinstance(parsed_options, dict):
            parsed_options = {}
    except Exception:
        raise HTTPException(status_code=400, detail="Options must be valid JSON.")
    normalized = normalize_options(parsed_options, mode)
    uploads = [item for item in (files or []) if item.filename]
    if len(uploads) > 12:
        raise HTTPException(status_code=400, detail="Attach at most 12 input files.")
    if not uploads and not prompt.strip():
        raise HTTPException(
            status_code=400, detail="Add a prompt, image, video, audio clip or 3D file."
        )

    kinds = [file_kind(item.filename or "", item.content_type or "") for item in uploads]
    if mode in {"relief", "lithophane", "cloud", "ai3d"} and not any(
        kind in {"image", "video"} for kind in kinds
    ):
        raise HTTPException(
            status_code=400,
            detail="This engine needs an image or video input.",
        )
    if mode in {"import", "convert"} and not any(kind == "mesh" for kind in kinds):
        raise HTTPException(
            status_code=400,
            detail="Choose an STL, OBJ, PLY, GLB, 3MF, FBX or BLEND file to import.",
        )

    job = manager.create(
        kind="multi" if len(uploads) > 1 else (kinds[0] if kinds else "text"),
        mode=mode,
        prompt=prompt,
        options=normalized,
    )
    job_id = job["id"]
    job_dir = manager.job_dir(job_id)
    saved: List[Dict[str, Any]] = []
    total = 0
    try:
        for index, upload in enumerate(uploads):
            original = safe_filename(upload.filename or f"input-{index + 1}", f"input-{index + 1}")
            destination = unique_path(job_dir / "in", original)
            size = 0
            with destination.open("wb") as handle:
                while True:
                    chunk = await upload.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    total += len(chunk)
                    if total > MAX_UPLOAD:
                        raise UserError("Uploads are limited to 500 MB total.")
                    if size > MAX_UPLOAD:
                        raise UserError("One input file is larger than 500 MB.")
                    handle.write(chunk)
            if size == 0:
                destination.unlink(missing_ok=True)
                continue
            kind = file_kind(destination.name, upload.content_type or "")
            relative = destination.relative_to(job_dir).as_posix()
            record: Dict[str, Any] = {
                "name": relative,
                "original": upload.filename or destination.name,
                "kind": kind,
                "size": size,
                "mime": upload.content_type or "",
            }
            if kind == "image":
                try:
                    record["meta"] = inputs.image_info(destination)
                except Exception:
                    pass
            elif kind == "video":
                record["meta"] = {"file": destination.name}
            elif kind == "mesh":
                record["meta"] = {"format": destination.suffix.lower().lstrip(".")}
            saved.append(record)
        if not saved and not prompt.strip():
            raise UserError("No usable input files were received.")
        manager.update(job_id, inputs=saved)
        if not job.get("title"):
            manager.update(
                job_id,
                title=(
                    pipeline.short_prompt(prompt, 82)
                    if prompt.strip()
                    else "New model · " + (saved[0]["original"] if saved else "prompt")
                ),
            )
    except Exception as exc:
        message = str(exc) or "Could not store the upload."
        manager.update(job_id, status="error", stage="Upload failed", error=message, progress=100)
        raise HTTPException(status_code=400, detail=message)

    manager.log(
        job_id,
        f"Received {len(saved)} input file(s)"
        + (f", {human_size(total)}." if total else "."),
    )
    manager.submit(job_id, pipeline.run_generation)
    return manager.public(manager.get(job_id))


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str) -> Dict[str, Any]:
    try:
        deleted = manager.delete(job_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Job not found.")
    return {"ok": True}


@app.post("/api/jobs/{job_id}/export")
async def export_job(job_id: str, request: Request) -> Dict[str, Any]:
    body = await request.json()
    formats = body.get("formats") if isinstance(body, dict) else None
    if not isinstance(formats, list) or not formats:
        raise HTTPException(status_code=400, detail="Choose at least one export format.")
    try:
        job = await asyncio.to_thread(pipeline.run_export, job_id, manager, formats)
        return job
    except ForgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/jobs/{job_id}/spatial")
async def spatial_job(job_id: str, request: Request) -> Dict[str, Any]:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    if job.get("status") != "done":
        raise HTTPException(status_code=409, detail="Wait for the model to finish first.")
    current = job.get("spatial") or {}
    if current.get("status") == "running":
        return manager.public(job)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    options = {
        "spatial_width": body.get("width"),
        "spatial_separation": body.get("separation"),
    }
    # pipeline.run_spatial marks the job running itself; marking it here would
    # make that worker think another render is already in progress.
    task = asyncio.create_task(
        asyncio.to_thread(pipeline.run_spatial, job_id, manager, options)
    )

    def _done_callback(finished: asyncio.Task) -> None:
        try:
            finished.result()
        except Exception:
            pass

    task.add_done_callback(_done_callback)
    return manager.public(manager.get(job_id))


@app.post("/api/describe")
async def describe(file: UploadFile = File(...), kind: str = Form("")) -> Dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Choose a file to describe.")
    directory = Path(tempfile.mkdtemp(prefix="forge-describe-upload-"))
    try:
        name = safe_filename(file.filename, "input")
        path = directory / name
        written = 0
        with path.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_UPLOAD:
                    raise HTTPException(status_code=413, detail="Uploads are limited to 500 MB.")
                handle.write(chunk)
        resolved_kind = (kind or file_kind(name, file.content_type or "")).lower()
        report = None
        if resolved_kind == "mesh":
            from .mesh_ops import load_mesh, mesh_report

            mesh = await asyncio.to_thread(load_mesh, path)
            report = await asyncio.to_thread(mesh_report, mesh)
        result = await asyncio.to_thread(
            inputs.describe_file, path, resolved_kind, report
        )
        return result
    except UserError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not describe this file: {exc}")
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@app.post("/api/transcribe")
async def transcribe(file: UploadFile = File(...)) -> Dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="No audio was received.")
    directory = Path(tempfile.mkdtemp(prefix="forge-transcribe-upload-"))
    try:
        path = directory / safe_filename(file.filename, "audio.wav")
        written = 0
        with path.open("wb") as handle:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > MAX_UPLOAD:
                    raise HTTPException(status_code=413, detail="Uploads are limited to 500 MB.")
                handle.write(chunk)
        text = await asyncio.to_thread(inputs.transcribe_audio, path)
        return {"text": text}
    except UserError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@app.post("/api/config")
async def update_config(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Configuration must be JSON.")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Configuration must be an object.")
    updates: Dict[str, Any] = {}
    for key, value in body.items():
        if key in config.ALLOWED_KEYS:
            updates[key] = value
    if not updates:
        raise HTTPException(status_code=400, detail="No recognized settings were provided.")
    config.save_config(updates)
    payload = public_state()
    payload["saved"] = True
    return payload


@app.get("/api/headset")
def headset_status(request: Request) -> Dict[str, Any]:
    port = int(getattr(app.state, "port", 7860))
    status = tunnel.status(port)
    status["port"] = port
    return status


@app.post("/api/headset/tunnel")
async def headset_tunnel_start() -> Dict[str, Any]:
    port = int(getattr(app.state, "port", 7860))
    try:
        status = await asyncio.to_thread(tunnel.start, port)
    except UserError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    status["port"] = port
    return status


@app.delete("/api/headset/tunnel")
def headset_tunnel_stop() -> Dict[str, Any]:
    port = int(getattr(app.state, "port", 7860))
    tunnel.stop()
    status = tunnel.status(port)
    status["port"] = port
    return status


@app.get("/api/qr")
def qr_image(data: str) -> Response:
    if not data or len(data) > 600:
        raise HTTPException(status_code=400, detail="Invalid QR payload.")
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=9,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#101218", back_color="#f3efe7").convert("RGB")
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(
        content=buffer.getvalue(),
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/jobs/{job_id}/files/{file_path:path}")
def job_file(
    job_id: str, request: Request, file_path: str, download: bool = False
):
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    job_dir = manager.job_dir(job_id)
    target = (job_dir / file_path).resolve()
    if not within(job_dir, target) or not target.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    relative = target.relative_to(job_dir).as_posix()
    if tunnel.running and not _is_local_request(request):
        if job.get("status") != "done" or not relative.startswith("out/"):
            raise HTTPException(status_code=404, detail="File not found.")
    headers = {"Cache-Control": "private, max-age=60"}
    suffix = target.suffix.lower().lstrip(".")
    media_type = {
        **FORMAT_MIME,
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
        "mpo": "image/mpo",
        "json": "application/json",
    }.get(suffix)
    return FileResponse(
        path=str(target),
        filename=target.name if download else None,
        media_type=media_type,
        headers=headers,
        content_disposition_type="attachment" if download else "inline",
    )


@app.get("/favicon.ico")
def favicon():
    icon = WEB_DIR / "icon.png"
    if icon.exists():
        return FileResponse(str(icon))
    raise HTTPException(status_code=404)


@app.get("/manifest.webmanifest")
def pwa_manifest() -> Response:
    path = WEB_DIR / "manifest.webmanifest"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Manifest not found.")
    return FileResponse(
        str(path),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/sw.js")
def service_worker() -> Response:
    path = WEB_DIR / "sw.js"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Service worker not found.")
    return FileResponse(
        str(path),
        media_type="text/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


# Serve the single-page studio last so /api/* stays in front.
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")


def free_port() -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


def _announce_when_ready(server: Any, host: str, port: int, timeout: float = 45.0) -> None:
    """Pinokio may only show Open 3DAI after this process bound and health answers."""
    probe_host = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    url = f"http://{probe_host}:{port}"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not getattr(server, "started", False):
            if getattr(server, "should_exit", False):
                return
            time.sleep(0.05)
            continue
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=1.5) as response:
                if response.status == 200:
                    print(f"{APP_NAME} {PACKAGE_VERSION} listening on {url}", flush=True)
                    print(f"FORGE_READY {url}", flush=True)
                    return
        except Exception:
            pass
        time.sleep(0.2)
    if getattr(server, "started", False):
        print(
            f"FORGE_NOT_READY {url} did not answer /api/health within {int(timeout)} seconds.",
            flush=True,
        )


def run_server(host: str = "127.0.0.1", port: int = 7860, log_level: str = "info") -> None:
    import uvicorn

    if port == 0:
        port = free_port()
    app.state.port = port
    print(f"{APP_NAME} {PACKAGE_VERSION} starting on http://{host}:{port}", flush=True)
    config = uvicorn.Config(app, host=host, port=port, log_level=log_level)
    server = uvicorn.Server(config)
    threading.Thread(
        target=_announce_when_ready,
        args=(server, host, port),
        name="forge-readiness",
        daemon=True,
    ).start()
    server.run()
