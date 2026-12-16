#!/usr/bin/env python3
"""Local geometry worker for the native 3DAI app.

Speaks JSON lines over stdin/stdout. It is not a server: no sockets, no ports,
no HTTP. The SwiftUI app owns the process and stops it when the window closes.

Request   {"id": 1, "cmd": "state"}
Response  {"id": 1, "ok": true, "result": {...}}
Events    {"event": "ready", "pid": 123}
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Keep the protocol channel clean: everything that would normally print
# (JobManager logs, tracebacks) goes to stderr, which the app reads for its log.
_PROTOCOL_FD = os.dup(1)
os.dup2(2, 1)
sys.stdout = sys.stderr

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import config, inputs, model_setup, pipeline  # noqa: E402
from forge.errors import ForgeError, UserError  # noqa: E402
from forge.exporters import formats_catalog  # noqa: E402
from forge.jobs import JobManager  # noqa: E402
from forge.mesh_ops import load_mesh, mesh_report  # noqa: E402
from forge.options import DEFAULT_OPTIONS, normalize_options  # noqa: E402
from forge.util import (  # noqa: E402
    DATA_DIR,
    JOBS_DIR,
    file_kind,
    now_iso,
    safe_filename,
    short_prompt,
    unique_path,
)

PROTOCOL = os.fdopen(_PROTOCOL_FD, "w", buffering=1, encoding="utf-8")
WRITE_LOCK = threading.Lock()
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

manager = JobManager()
pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="3dai-worker")
MODEL_TASKS = model_setup.DownloadTasks()


def send(payload: dict) -> None:
    line = json.dumps(payload, ensure_ascii=False, default=str)
    with WRITE_LOCK:
        PROTOCOL.write(line + "\n")
        PROTOCOL.flush()


def _with_paths(job: dict) -> dict:
    """Add absolute file paths so the app never needs URLs."""
    base = JOBS_DIR / str(job.get("id", ""))
    job["data_dir"] = str(DATA_DIR)
    job["job_dir"] = str(base)
    for group in ("outputs", "inputs"):
        for item in job.get(group) or []:
            name = item.get("name")
            if isinstance(name, str):
                item["path"] = str(base / name)
    media = job.get("media") or {}
    for frame in media.get("frames") or []:
        if isinstance(frame.get("name"), str):
            frame["path"] = str(base / frame["name"])
    for key in ("contact_sheet", "best_frame"):
        item = media.get(key)
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            item["path"] = str(base / item["name"])
    if isinstance(job.get("thumbnail"), str):
        job["thumbnail_path"] = str(base / job["thumbnail"])
    if isinstance(job.get("preview"), str):
        job["preview_path"] = str(base / job["preview"])
    if isinstance(job.get("spatial"), dict):
        files = []
        for name in job["spatial"].get("files") or []:
            files.append(str(base / name))
        job["spatial"]["file_paths"] = files
    return job


def _model_state() -> dict:
    return MODEL_TASKS.state()


def _state() -> dict:
    jobs = [manager.public(job, include_logs=False) for job in manager.list(limit=200)]
    return {
        "config": config.public_config(),
        "capabilities": config.capabilities(),
        "formats": formats_catalog(),
        "defaults": DEFAULT_OPTIONS,
        "model_setup": _model_state(),
        "jobs": [_with_paths(job) for job in jobs],
        "data_dir": str(DATA_DIR),
        "jobs_dir": str(JOBS_DIR),
        "app": "3DAI",
        "time": now_iso(),
    }


def _download_model(request: dict) -> dict:
    """Start one background model download and report its progress in state."""
    component = str(request.get("component") or "").strip().lower()
    try:
        summary = MODEL_TASKS.start(component, force=bool(request.get("force")))
    except model_setup.DownloadError as exc:
        raise UserError(str(exc)) from exc
    return {"model_setup": summary}


def _create_job(request: dict) -> dict:
    mode = str(request.get("mode") or "auto").lower()
    if mode not in ALLOWED_MODES:
        raise UserError("Unknown generation mode.")
    prompt = str(request.get("prompt") or "").strip()
    options = normalize_options(request.get("options") or {}, mode)
    files = [item for item in (request.get("files") or []) if item.get("path")]
    kinds = [file_kind(Path(item["path"]).name, item.get("mime") or "") for item in files]
    if len(files) > 12:
        raise UserError("Attach at most 12 input files.")
    if not files and not prompt:
        raise UserError("Add a prompt, image, video, audio clip or 3D file first.")
    if mode in {"relief", "lithophane", "cloud", "ai3d"} and not any(
        kind in {"image", "video"} for kind in kinds
    ):
        raise UserError("This engine needs an image or video input.")
    if mode in {"import", "convert"} and not any(kind == "mesh" for kind in kinds):
        raise UserError("Choose an STL, OBJ, PLY, GLB, 3MF, FBX or BLEND file to import.")

    job = manager.create(
        kind="multi" if len(files) > 1 else (kinds[0] if kinds else "text"),
        mode=mode,
        prompt=prompt,
        options=options,
    )
    job_id = job["id"]
    job_dir = manager.job_dir(job_id)
    saved = []
    for item in files:
        source = Path(item["path"]).expanduser()
        if not source.is_file():
            continue
        destination = unique_path(job_dir / "in", safe_filename(source.name))
        shutil.copy2(source, destination)
        kind = file_kind(destination.name, item.get("mime") or "")
        record = {
            "name": destination.relative_to(job_dir).as_posix(),
            "original": source.name,
            "kind": kind,
            "size": destination.stat().st_size,
            "mime": item.get("mime") or "",
        }
        if kind == "image":
            try:
                record["meta"] = inputs.image_info(destination)
            except Exception:
                pass
        elif kind == "mesh":
            record["meta"] = {"format": destination.suffix.lower().lstrip(".")}
        saved.append(record)
    if not saved and not prompt:
        raise UserError("No usable input files were received.")
    manager.update(
        job_id,
        inputs=saved,
        title=(
            short_prompt(prompt, 82)
            if prompt
            else "New model · "
            + (Path(saved[0]["original"]).stem if saved else "prompt")
        ),
    )
    manager.log(job_id, f"Received {len(saved)} input file(s).")
    manager.submit(job_id, pipeline.run_generation)
    return _with_paths(manager.public(manager.get(job_id)))


def _describe(request: dict) -> dict:
    path = Path(str(request.get("path") or ""))
    if not path.is_file():
        raise UserError("Choose a file to describe.")
    kind = str(request.get("kind") or file_kind(path.name))
    report = None
    if kind == "mesh":
        report = mesh_report(load_mesh(path))
    return inputs.describe_file(path, kind, report)


def _save_config(request: dict) -> dict:
    updates = {
        key: value
        for key, value in (request.get("updates") or {}).items()
        if key in config.ALLOWED_KEYS
    }
    if not updates:
        raise UserError("No recognized settings were provided.")
    config.save_config(updates)
    return {
        "config": config.public_config(),
        "capabilities": config.capabilities(),
        "formats": formats_catalog(),
    }


def _spatial(request: dict) -> dict:
    job_id = str(request.get("job_id") or "")
    job = manager.get(job_id)
    if not job:
        raise UserError("Job not found.")
    if job.get("status") != "done":
        raise UserError("Wait for the model to finish first.")
    current = job.get("spatial") or {}
    if current.get("status") == "running":
        return _with_paths(manager.public(job))
    options = {
        "spatial_width": request.get("width"),
        "spatial_separation": request.get("separation"),
    }
    pool.submit(pipeline.run_spatial, job_id, manager, options)
    return _with_paths(manager.public(manager.get(job_id)))


def _handle(request: dict) -> object:
    cmd = str(request.get("cmd") or "")
    if cmd == "state":
        return _state()
    if cmd == "generate":
        return _create_job(request)
    if cmd == "job":
        job = manager.get(str(request.get("job_id") or ""))
        if not job:
            raise UserError("Job not found.")
        return _with_paths(manager.public(job))
    if cmd == "jobs":
        return [_with_paths(manager.public(job, include_logs=False)) for job in manager.list(limit=200)]
    if cmd == "delete":
        if not manager.delete(str(request.get("job_id") or "")):
            raise UserError("Job not found.")
        return {"ok": True}
    if cmd == "export":
        formats = [str(item) for item in (request.get("formats") or [])]
        if not formats:
            raise UserError("Choose at least one export format.")
        return _with_paths(
            pipeline.run_export(str(request.get("job_id") or ""), manager, formats)
        )
    if cmd == "spatial":
        return _spatial(request)
    if cmd == "describe":
        return _describe(request)
    if cmd == "transcribe":
        path = Path(str(request.get("path") or ""))
        if not path.is_file():
            raise UserError("No audio file was provided.")
        return {"text": inputs.transcribe_audio(path)}
    if cmd == "config":
        return _save_config(request)
    if cmd == "download_model":
        return _download_model(request)
    if cmd == "model_status":
        return {"model_setup": _model_state()}
    if cmd == "reveal":
        return {"data_dir": str(DATA_DIR), "jobs_dir": str(JOBS_DIR)}
    raise UserError(f"Unknown command: {cmd}")


def _run(request: dict) -> None:
    request_id = request.get("id")
    try:
        result = _handle(request)
        send({"id": request_id, "ok": True, "result": result})
    except (UserError, ForgeError) as exc:
        send({"id": request_id, "ok": False, "error": str(exc)})
    except Exception as exc:  # noqa: BLE001 - report, never kill the worker
        traceback.print_exc()
        send(
            {
                "id": request_id,
                "ok": False,
                "error": f"{exc.__class__.__name__}: {exc}",
            }
        )


def main() -> None:
    send({"event": "ready", "pid": os.getpid(), "data_dir": str(DATA_DIR)})
    quitting = False
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except Exception:
            send({"ok": False, "error": "The app sent invalid JSON."})
            continue
        if not isinstance(request, dict):
            continue
        if request.get("cmd") == "quit":
            quitting = True
            send({"id": request.get("id"), "ok": True, "result": {"quitting": True}})
            break
        pool.submit(_run, request)
    if not quitting:
        pass
    pool.shutdown(wait=False, cancel_futures=True)
    manager.shutdown()


if __name__ == "__main__":
    main()
