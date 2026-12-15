"""Persistent job records and a single-threaded generation queue."""
from __future__ import annotations

import copy
import shutil
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from .util import (
    JOBS_DIR,
    atomic_write_json,
    ensure_dirs,
    new_job_id,
    now_iso,
    read_json,
    short_prompt,
)


class JobManager:
    def __init__(self) -> None:
        ensure_dirs()
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._jobs: Dict[str, Dict[str, Any]] = {}
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="3dai")
        self._load()

    # -- persistence -----------------------------------------------------
    def _load(self) -> None:
        if not JOBS_DIR.exists():
            return
        for folder in JOBS_DIR.iterdir():
            if not folder.is_dir():
                continue
            record = read_json(folder / "job.json")
            if not isinstance(record, dict):
                continue
            job_id = folder.name
            record["id"] = job_id
            if record.get("status") in {"queued", "running"}:
                record["status"] = "error"
                record["stage"] = "Interrupted"
                record["error"] = "The app was closed before this job finished."
                record["finished_at"] = now_iso()
                atomic_write_json(folder / "job.json", record)
            record.setdefault("logs", [])
            record.setdefault("inputs", [])
            record.setdefault("outputs", [])
            self._jobs[job_id] = record

    def job_dir(self, job_id: str) -> Path:
        return JOBS_DIR / job_id

    def _save(self, job: Dict[str, Any]) -> None:
        folder = self.job_dir(job["id"])
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_json(folder / "job.json", job)

    # -- queries ---------------------------------------------------------
    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            return copy.deepcopy(job) if job else None

    def list(self, limit: int = 60) -> List[Dict[str, Any]]:
        with self._lock:
            items = sorted(
                self._jobs.values(), key=lambda job: job.get("created_at", ""), reverse=True
            )
        return [self.public(job, include_logs=False) for job in items[:limit]]

    def public(self, job: Dict[str, Any], include_logs: bool = True) -> Dict[str, Any]:
        payload = copy.deepcopy(job)
        job_id = payload.get("id", "")
        for item in payload.get("inputs", []):
            self._decorate_file(job_id, item)
        for item in payload.get("outputs", []):
            self._decorate_file(job_id, item)
        media = payload.get("media")
        if isinstance(media, dict):
            for frame in media.get("frames", []):
                self._decorate_file(job_id, frame)
            for key in ("contact_sheet", "best_frame"):
                value = media.get(key)
                if isinstance(value, dict):
                    self._decorate_file(job_id, value)
        preview = payload.get("preview")
        if isinstance(preview, str) and preview:
            payload["preview_url"] = self.file_url(job_id, preview)
        thumbnail = payload.get("thumbnail")
        if isinstance(thumbnail, str) and thumbnail:
            payload["thumbnail_url"] = self.file_url(job_id, thumbnail)
        if not include_logs:
            payload["logs"] = []
        payload["queue"] = "single" if payload.get("status") in {"queued", "running"} else None
        return payload

    def file_url(self, job_id: str, name: str) -> str:
        return f"/api/jobs/{job_id}/files/{quote(str(name), safe='/')}"

    def _decorate_file(self, job_id: str, item: Dict[str, Any]) -> None:
        name = item.get("name")
        if not isinstance(name, str):
            return
        item["url"] = self.file_url(job_id, name)
        item["download_url"] = item["url"] + "?download=1"

    # -- mutations -------------------------------------------------------
    def create(
        self,
        kind: str,
        mode: str,
        prompt: str,
        options: Dict[str, Any],
    ) -> Dict[str, Any]:
        job_id = new_job_id()
        folder = self.job_dir(job_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "in").mkdir(exist_ok=True)
        (folder / "out").mkdir(exist_ok=True)
        now = now_iso()
        job: Dict[str, Any] = {
            "id": job_id,
            "kind": kind,
            "mode": mode,
            "engine": mode,
            "prompt": prompt or "",
            "title": short_prompt(prompt or "", 78),
            "status": "queued",
            "stage": "Queued",
            "progress": 0,
            "error": None,
            "created_at": now,
            "updated_at": now,
            "started_at": None,
            "finished_at": None,
            "inputs": [],
            "outputs": [],
            "logs": [{"time": now, "level": "info", "message": "Job created."}],
            "report": None,
            "preview": None,
            "thumbnail": None,
            "options": options,
            "media": {},
            "generator": {},
            "spatial": {"status": "idle"},
            "units": "millimeters",
        }
        with self._lock:
            self._jobs[job_id] = job
            self._save(job)
        return self.public(job)

    def update(self, job_id: str, **fields: Any) -> Optional[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            for key, value in fields.items():
                if key == "id":
                    continue
                job[key] = value
            job["updated_at"] = now_iso()
            self._save(job)
            return copy.deepcopy(job)

    def log(self, job_id: str, message: str, level: str = "info") -> None:
        message = str(message)
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            logs = job.setdefault("logs", [])
            logs.append({"time": now_iso(), "level": level, "message": message[:4000]})
            if len(logs) > 300:
                job["logs"] = logs[-300:]
            job["updated_at"] = now_iso()
            self._save(job)
        print(f"[{job_id}] {level.upper()}: {message}", flush=True)

    def set_inputs(self, job_id: str, inputs: List[Dict[str, Any]]) -> None:
        self.update(job_id, inputs=inputs)

    def append_outputs(self, job_id: str, outputs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return []
            existing = {item.get("name"): item for item in job.get("outputs", [])}
            for item in outputs:
                if item.get("name"):
                    existing[item["name"]] = item
            job["outputs"] = list(existing.values())
            job["updated_at"] = now_iso()
            self._save(job)
            return copy.deepcopy(job["outputs"])

    def replace_outputs(self, job_id: str, outputs: List[Dict[str, Any]]) -> None:
        self.update(job_id, outputs=outputs)

    # -- execution -------------------------------------------------------
    def submit(self, job_id: str, function: Callable[[str, "JobManager"], None]) -> None:
        self.update(job_id, status="queued", stage="Queued", progress=0)

        def runner() -> None:
            try:
                function(job_id, self)
            except Exception as exc:  # safety net; pipelines normally catch
                self.log(job_id, f"Unhandled pipeline error: {exc}", "error")
                self.log(job_id, traceback.format_exc()[-3000:], "error")
                self.update(
                    job_id,
                    status="error",
                    stage="Failed",
                    progress=100,
                    error=str(exc) or exc.__class__.__name__,
                    finished_at=now_iso(),
                )

        self._executor.submit(runner)

    def delete(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False
            if job.get("status") in {"queued", "running"}:
                raise RuntimeError("This job is still running.")
            self._jobs.pop(job_id, None)
        folder = self.job_dir(job_id)
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)
        return True

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
