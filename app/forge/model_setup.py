"""Status and downloads for the optional local AI models.

The models are large files hosted on Hugging Face (plus the rembg u2net model
on GitHub). Nothing here is bundled. This module checks which files are ready,
builds a download plan and downloads missing files with progress, resume and
checksum checks. It never reads or returns API keys.

Default model folder:
    ~/Library/Application Support/3DAI/models (macOS)
    ~/.local/share/3DAI/models (Linux)
    %LOCALAPPDATA%/3DAI/models (Windows)

Override the root with THREEDAI_MODELS_DIR. Settings paths in config.json
(sf3d_dir, sf3d_clip_file, depth_dir) still take priority for their model.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from . import config
from .util import models_root

HF_ENDPOINT = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
U2NET_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2net.onnx"
CHUNK_SIZE = 1024 * 1024

# Human-readable component catalog. "files" entries use either a Hugging Face
# repository + remote path or a direct URL. "name" is the local file name.
COMPONENTS: Dict[str, Dict[str, Any]] = {
    "sf3d": {
        "title": "Stable Fast 3D",
        "purpose": "Photo to textured 3D mesh (local AI)",
        "size": "about 4.0 GB",
        "subdir": "stable-fast-3d",
        "required": ("config.yaml", "model.safetensors", "dinov2-large-config.json"),
        "files": (
            {"repo": "stabilityai/stable-fast-3d", "remote": "config.yaml", "name": "config.yaml"},
            {
                "repo": "stabilityai/stable-fast-3d",
                "remote": "model.safetensors",
                "name": "model.safetensors",
            },
            {
                "repo": "facebook/dinov2-large",
                "remote": "config.json",
                "name": "dinov2-large-config.json",
            },
        ),
    },
    "clip": {
        "title": "CLIP ViT-B-32",
        "purpose": "Material prediction inside Stable Fast 3D",
        "size": "about 577 MB",
        "subdir": "clip",
        "required": ("open_clip_pytorch_model.bin",),
        "files": (
            {
                "repo": "laion/CLIP-ViT-B-32-laion2B-s34B-b79k",
                "remote": "open_clip_pytorch_model.bin",
                "name": "open_clip_pytorch_model.bin",
            },
        ),
    },
    "depth": {
        "title": "Depth Anything V2 Small",
        "purpose": "AI depth for photo reliefs",
        "size": "about 95 MB",
        "subdir": "depth-anything",
        "required": ("config.json", "model.safetensors"),
        "files": (
            {
                "repo": "depth-anything/Depth-Anything-V2-Small-hf",
                "remote": "config.json",
                "name": "config.json",
            },
            {
                "repo": "depth-anything/Depth-Anything-V2-Small-hf",
                "remote": "model.safetensors",
                "name": "model.safetensors",
            },
        ),
    },
    "u2net": {
        "title": "Background removal (u2net)",
        "purpose": "Cut out the photo subject before Stable Fast 3D",
        "size": "about 176 MB",
        "subdir": ".u2net",
        "required": ("u2net.onnx",),
        "files": (
            {"url": U2NET_URL, "name": "u2net.onnx"},
        ),
    },
}

ORDER = ("sf3d", "clip", "depth", "u2net")


class DownloadError(RuntimeError):
    """A model download could not be completed."""


def get_component(name: str) -> Dict[str, Any]:
    key = (name or "").strip().lower()
    if key not in COMPONENTS:
        raise DownloadError(
            "Unknown model component. Use one of: " + ", ".join(ORDER) + "."
        )
    return COMPONENTS[key]


def target_dir(name: str) -> Path:
    """Folder where a component's files live, honoring Settings overrides."""
    key = name.strip().lower()
    root = models_root()
    if key == "sf3d":
        configured = str(config.value("sf3d_dir") or "").strip()
        return Path(configured).expanduser() if configured else root / "stable-fast-3d"
    if key == "depth":
        configured = str(config.value("depth_dir") or "").strip()
        return Path(configured).expanduser() if configured else root / "depth-anything"
    if key == "clip":
        configured = str(config.value("sf3d_clip_file") or "").strip()
        if configured:
            return Path(configured).expanduser().parent
        return root / "clip"
    if key == "u2net":
        home = os.environ.get("U2NET_HOME") or str(Path.home() / ".u2net")
        return Path(home).expanduser()
    return root / str(COMPONENTS[key].get("subdir") or key)


def target_path(name: str, filename: str) -> Path:
    """Exact destination path for one component file."""
    key = name.strip().lower()
    if key == "clip":
        configured = str(config.value("sf3d_clip_file") or "").strip()
        if configured:
            return Path(configured).expanduser()
    return target_dir(key) / filename


def component_status(name: str) -> Dict[str, Any]:
    """Describe whether one component is ready, without using the network."""
    key = (name or "").strip().lower()
    spec = get_component(key)
    files = []
    missing = []
    for file_spec in spec["files"]:
        filename = str(file_spec["name"])
        path = target_path(key, filename)
        present = path.is_file() and path.stat().st_size > 0
        entry = {
            "name": filename,
            "path": str(path),
            "present": present,
            "size": path.stat().st_size if present else 0,
        }
        files.append(entry)
        if not present:
            missing.append(filename)
    return {
        "id": key,
        "title": spec["title"],
        "purpose": spec["purpose"],
        "size": spec["size"],
        "ready": not missing,
        "dir": str(target_dir(key)),
        "missing": missing,
        "files": files,
        "command": f"app/env/bin/python app/model_setup.py download {key}",
    }


def status_summary() -> Dict[str, Any]:
    return {
        "root": str(models_root()),
        "components": [component_status(name) for name in ORDER],
    }


class DownloadTasks:
    """Run model downloads in background threads and keep their progress."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tasks: Dict[str, Dict[str, Any]] = {}

    def state(self) -> Dict[str, Any]:
        summary = status_summary()
        with self._lock:
            summary["downloads"] = {key: dict(value) for key, value in self._tasks.items()}
        return summary

    def start(self, component: str, force: bool = False) -> Dict[str, Any]:
        key = (component or "").strip().lower()
        get_component(key)
        with self._lock:
            current = self._tasks.get(key)
            if current and current.get("status") == "running":
                return self.state()
        if component_status(key)["ready"] and not force:
            with self._lock:
                self._tasks[key] = {
                    "component": key,
                    "status": "done",
                    "progress": 100,
                    "stage": "Already installed",
                }
            return self.state()
        with self._lock:
            self._tasks[key] = {
                "component": key,
                "status": "running",
                "progress": 0,
                "stage": "Starting download",
            }

        def report(percent: int, text: str) -> None:
            with self._lock:
                task = self._tasks.get(key)
                if task is not None:
                    task.update(progress=int(percent), stage=text)

        def run() -> None:
            try:
                status = download_component(key, progress=report, force=force)
            except Exception as exc:  # noqa: BLE001 - report to the caller, keep the process alive
                with self._lock:
                    task = self._tasks.get(key)
                    if task is not None:
                        task.update(status="error", stage="Download failed", error=str(exc))
                return
            with self._lock:
                task = self._tasks.get(key)
                if task is not None:
                    ready = bool(status.get("ready"))
                    task.update(
                        status="done" if ready else "error",
                        progress=100,
                        stage="Ready" if ready else "Download incomplete",
                    )

        threading.Thread(
            target=run, name=f"3dai-model-{key}", daemon=True
        ).start()
        return self.state()


def _hf_tree(repo: str, client: httpx.Client) -> Dict[str, Dict[str, Any]]:
    """Fetch name -> metadata for the main branch of a Hugging Face repo."""
    cache_key = repo
    cached = _TREE_CACHE.get(cache_key)
    if cached is not None and time.time() - cached[0] < 300:
        return cached[1]
    url = f"{HF_ENDPOINT}/api/models/{repo}/tree/main"
    try:
        response = client.get(url)
        response.raise_for_status()
        entries = response.json()
    except Exception as exc:
        raise DownloadError(
            f"Could not read the model file list for {repo}: {exc}. "
            "Check the network connection and try again."
        ) from exc
    tree: Dict[str, Dict[str, Any]] = {}
    for entry in entries if isinstance(entries, list) else []:
        if entry.get("type") != "file":
            continue
        lfs = entry.get("lfs") or {}
        oid = str(lfs.get("oid") or "")
        tree[str(entry.get("path"))] = {
            "size": int(entry.get("size") or lfs.get("size") or 0),
            "sha256": oid if len(oid) == 64 else "",
        }
    _TREE_CACHE[cache_key] = (time.time(), tree)
    return tree


_TREE_CACHE: Dict[str, Tuple[float, Dict[str, Dict[str, Any]]]] = {}


def build_plan(name: str, client: Optional[httpx.Client] = None) -> Dict[str, Any]:
    """Resolve download URLs, sizes and hashes for one component."""
    key = (name or "").strip().lower()
    spec = get_component(key)
    owns_client = client is None
    client = client or httpx.Client(timeout=30, follow_redirects=True)
    files: List[Dict[str, Any]] = []
    try:
        for file_spec in spec["files"]:
            filename = str(file_spec["name"])
            path = target_path(key, filename)
            if "url" in file_spec:
                url = str(file_spec["url"])
                size = int(file_spec.get("size") or 0)
                sha256 = str(file_spec.get("sha256") or "")
                if not size:
                    try:
                        head = client.head(url)
                        head.raise_for_status()
                        size = int(head.headers.get("content-length") or 0)
                    except Exception as exc:
                        raise DownloadError(
                            f"Could not reach the download server for {filename}: {exc}"
                        ) from exc
            else:
                repo = str(file_spec["repo"])
                remote = str(file_spec["remote"])
                tree = _hf_tree(repo, client)
                entry = tree.get(remote)
                if not entry:
                    raise DownloadError(
                        f"{filename} was not found in the model repository {repo}."
                    )
                url = f"{HF_ENDPOINT}/{repo}/resolve/main/{remote}"
                size = int(entry.get("size") or 0)
                sha256 = str(entry.get("sha256") or "")
            present = path.is_file()
            local_size = path.stat().st_size if present else 0
            up_to_date = present and (
                (size > 0 and local_size == size) or (size <= 0 and local_size > 0)
            )
            files.append(
                {
                    "name": filename,
                    "path": str(path),
                    "url": url,
                    "size": size,
                    "sha256": sha256,
                    "present": present,
                    "local_size": local_size,
                    "up_to_date": up_to_date,
                }
            )
    finally:
        if owns_client:
            client.close()
    return {
        "id": key,
        "title": spec["title"],
        "dir": str(target_dir(key)),
        "files": files,
        "bytes_needed": sum(
            int(item["size"]) for item in files if not item["up_to_date"]
        ),
        "ready": component_status(key)["ready"],
    }


def _download_file(
    url: str,
    target: Path,
    expected_size: int,
    expected_sha256: str,
    on_bytes: Optional[Callable[[int], None]],
    force: bool,
    client: httpx.Client,
) -> None:
    part = target.with_name(target.name + ".part")
    if force:
        part.unlink(missing_ok=True)
    resume = part.stat().st_size if part.exists() else 0
    if expected_size and resume > expected_size:
        part.unlink(missing_ok=True)
        resume = 0
    headers = {"User-Agent": "3DAI-model-setup"}
    if resume > 0:
        headers["Range"] = f"bytes={resume}-"
    hasher = hashlib.sha256()
    if resume > 0 and expected_sha256:
        with part.open("rb") as handle:
            for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
                hasher.update(chunk)
    if on_bytes and resume > 0:
        on_bytes(resume)
    try:
        with client.stream("GET", url, headers=headers) as response:
            if response.status_code == 416 and resume > 0:
                # The partial file may already contain the whole body.
                if expected_size and resume == expected_size:
                    response.close()
                else:
                    part.unlink(missing_ok=True)
                    raise DownloadError(
                        "The partial download could not be resumed. Try again."
                    )
            else:
                response.raise_for_status()
                append = response.status_code == 206 and resume > 0
                if not append:
                    resume = 0
                    hasher = hashlib.sha256()
                with part.open("ab" if append else "wb") as handle:
                    if on_bytes and not append:
                        on_bytes(0)
                    for chunk in response.iter_bytes(CHUNK_SIZE):
                        if not chunk:
                            continue
                        handle.write(chunk)
                        hasher.update(chunk)
                        resume += len(chunk)
                        if on_bytes:
                            on_bytes(resume)
    except httpx.HTTPError as exc:
        raise DownloadError(f"Download failed for {target.name}: {exc}") from exc
    if not part.exists():
        raise DownloadError(f"The download did not create {part.name}.")
    actual_size = part.stat().st_size
    if expected_size and actual_size != expected_size:
        part.unlink(missing_ok=True)
        raise DownloadError(
            f"{target.name} was incomplete ({actual_size} of {expected_size} bytes). "
            "Run the download again to retry."
        )
    if expected_sha256 and hasher.hexdigest() != expected_sha256:
        part.unlink(missing_ok=True)
        raise DownloadError(
            f"{target.name} failed the checksum check. The partial file was removed; "
            "run the download again."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(part, target)


def download_component(
    name: str,
    progress: Optional[Callable[[int, str], None]] = None,
    force: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Download the missing files for one component.

    Progress callbacks receive (percent 0..100, message). Returns the component
    status after the download. In dry_run mode nothing is written.
    """
    key = (name or "").strip().lower()
    spec = get_component(key)
    plan = build_plan(key)
    if dry_run:
        plan["dry_run"] = True
        return plan
    total = sum(int(item["size"] or 0) for item in plan["files"])
    completed = 0
    last_call = 0.0

    def report(force_update: bool = False) -> None:
        nonlocal last_call
        if not progress:
            return
        now = time.time()
        if not force_update and now - last_call < 0.35:
            return
        last_call = now
        percent = int(min(99, (completed * 100 / total))) if total else 0
        progress(percent, f"Downloading {spec['title']}")

    with httpx.Client(
        timeout=httpx.Timeout(connect=30, read=180, write=60, pool=30),
        follow_redirects=True,
    ) as client:
        for index, item in enumerate(plan["files"]):
            filename = str(item["name"])
            target = Path(item["path"])
            if item["up_to_date"] and not force:
                completed += int(item["size"] or 0)
                report(True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if progress:
                progress(
                    int(min(96, completed * 100 / total)) if total else 0,
                    f"Downloading {spec['title']}: {filename}",
                )

            def on_bytes(file_done: int, base: int = completed) -> None:
                nonlocal completed
                completed = base + file_done
                report(False)

            _download_file(
                str(item["url"]),
                target,
                int(item["size"] or 0),
                str(item["sha256"] or ""),
                on_bytes,
                force,
                client,
            )
            completed = sum(
                int(entry["size"] or 0) for entry in plan["files"][: index + 1]
            )
            report(True)
    if progress:
        progress(100, f"{spec['title']} is ready")
    return component_status(key)
