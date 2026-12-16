"""Small shared helpers for 3DAI."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import numpy as np

from . import APP_NAME, PACKAGE_VERSION

APP_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = APP_DIR / "web"
DATA_DIR = Path(os.environ.get("FORGE_DATA", str(APP_DIR / "data"))).resolve()
JOBS_DIR = DATA_DIR / "jobs"
CONFIG_PATH = DATA_DIR / "config.json"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def models_root() -> Path:
    """Per-user folder for optional local model weights.

    Use THREEDAI_MODELS_DIR to relocate it (tests and custom installs).
    """
    override = os.environ.get("THREEDAI_MODELS_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "3DAI" / "models"
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else home / "AppData" / "Local") / "3DAI" / "models"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else home / ".local" / "share") / "3DAI" / "models"


def interchange_from_print(
    vertices: np.ndarray, normals: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Millimetres/Z-up (print) to metres/Y-up (glTF, USD and Blender interchange)."""
    vertices = np.asarray(vertices, dtype=np.float32)
    normals = np.asarray(normals, dtype=np.float32)
    positions = np.empty_like(vertices)
    positions[:, 0] = vertices[:, 0] * 0.001
    positions[:, 1] = vertices[:, 2] * 0.001
    positions[:, 2] = -vertices[:, 1] * 0.001
    output_normals = np.empty_like(normals)
    output_normals[:, 0] = normals[:, 0]
    output_normals[:, 1] = normals[:, 2]
    output_normals[:, 2] = -normals[:, 1]
    lengths = np.linalg.norm(output_normals, axis=1, keepdims=True)
    np.divide(output_normals, np.maximum(lengths, 1e-6), out=output_normals)
    return positions, output_normals


def print_from_interchange(
    vertices: np.ndarray, normals: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Metres/Y-up (glTF, USD and Blender interchange) back to millimetres/Z-up."""
    vertices = np.asarray(vertices, dtype=np.float64)
    normals = np.asarray(normals, dtype=np.float64)
    positions = np.empty_like(vertices)
    positions[:, 0] = vertices[:, 0] * 1000.0
    positions[:, 1] = -vertices[:, 2] * 1000.0
    positions[:, 2] = vertices[:, 1] * 1000.0
    output_normals = np.empty_like(normals)
    output_normals[:, 0] = normals[:, 0]
    output_normals[:, 1] = -normals[:, 2]
    output_normals[:, 2] = normals[:, 1]
    lengths = np.linalg.norm(output_normals, axis=1, keepdims=True)
    np.divide(output_normals, np.maximum(lengths, 1e-6), out=output_normals)
    return positions, output_normals


def new_job_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def ensure_dirs() -> None:
    for path in (DATA_DIR, JOBS_DIR, WEB_DIR):
        path.mkdir(parents=True, exist_ok=True)


def safe_filename(name: str, fallback: str = "file") -> str:
    """Return a filesystem-safe version of a user supplied name."""
    name = (name or "").strip().replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^A-Za-z0-9._ ()\-\u00c0-\uffff]+", "_", name).strip(" .")
    name = re.sub(r"\s+", " ", name)
    if not name or name in {".", ".."}:
        name = fallback
    if len(name) > 120:
        stem, dot, suffix = name.rpartition(".")
        if dot and len(suffix) <= 12:
            name = stem[: 120 - len(suffix) - 1] + "." + suffix
        else:
            name = name[:120]
    return name


def unique_path(directory: Path, filename: str) -> Path:
    """Pick a non-colliding path inside directory."""
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / filename
    stem = candidate.stem
    suffix = candidate.suffix
    index = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{index}{suffix}"
        index += 1
    return candidate


def human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return default


def within(base: Path, target: Path) -> bool:
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except Exception:
        return False


def find_binary(*names: str) -> Optional[str]:
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


_BLENDER_CACHE: Optional[str] = None
_BLENDER_LOOKED = False


def find_blender() -> Optional[str]:
    """Locate Blender, caching the result. Used for FBX/BLEND support."""
    global _BLENDER_CACHE, _BLENDER_LOOKED
    if _BLENDER_LOOKED:
        return _BLENDER_CACHE
    _BLENDER_LOOKED = True
    candidates = []
    for env_name in ("FORGE_BLENDER", "BLENDER"):
        value = os.environ.get(env_name)
        if value:
            candidates.append(value)
    found = shutil.which("blender")
    if found:
        candidates.append(found)
    candidates.extend(
        [
            "/Applications/Blender.app/Contents/MacOS/Blender",
            "/usr/local/bin/blender",
            "/usr/bin/blender",
        ]
    )
    import glob

    candidates.extend(
        sorted(
            glob.glob("/Applications/Blender*.app/Contents/MacOS/Blender")
            + glob.glob(os.path.expanduser("~/Applications/Blender*.app/Contents/MacOS/Blender"))
            + glob.glob("/Volumes/*/Applications/Blender*.app/Contents/MacOS/Blender")
        )
    )
    if os.name == "nt":
        for pattern in (
            r"C:\Program Files\Blender Foundation\Blender*\blender.exe",
            r"C:\Program Files\Blender Foundation\Blender*\blender.exe",
        ):
            candidates.extend(sorted(glob.glob(pattern), reverse=True))
    for candidate in candidates:
        if not candidate:
            continue
        # A symlink such as /opt/homebrew/bin/blender can break Blender's
        # relative resource lookup; always use the real executable.
        resolved = os.path.realpath(candidate)
        if os.path.isfile(resolved) and os.access(resolved, os.X_OK):
            _BLENDER_CACHE = resolved
            return resolved
    _BLENDER_CACHE = None
    return None


_BLENDER_PROBE: Optional[tuple[bool, str]] = None
_BLENDER_PROBE_BINARY: Optional[str] = None


def probe_blender(binary: Optional[str] = None, timeout: int = 45) -> tuple[bool, str]:
    """Check that Blender can actually run Python, not merely that it exists."""
    global _BLENDER_PROBE, _BLENDER_PROBE_BINARY
    candidate = binary or find_blender()
    if not candidate:
        return False, "Blender was not found on this computer."
    candidate = os.path.realpath(candidate)
    if _BLENDER_PROBE is not None and _BLENDER_PROBE_BINARY == candidate:
        return _BLENDER_PROBE
    try:
        proc = run_process(
            [
                candidate,
                "--background",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python-expr",
                "import bpy; print('BLENDER_OK')",
            ],
            timeout=timeout,
        )
        output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        ok = proc.returncode == 0 and "BLENDER_OK" in output
        if ok:
            result = (True, "")
        else:
            tail = "\n".join(output.splitlines()[-6:])
            result = (
                False,
                "Blender exists but its bundled Python could not start. "
                "Reinstall or repair Blender on this computer."
                + ((" " + tail) if tail else ""),
            )
    except Exception as exc:
        result = (False, f"Blender could not be probed: {exc}")
    _BLENDER_PROBE = result
    _BLENDER_PROBE_BINARY = candidate
    return result


def run_process(
    args: Iterable[str],
    cwd: Optional[Path] = None,
    timeout: int = 120,
    env: Optional[Dict[str, str]] = None,
    shell: bool = False,
) -> subprocess.CompletedProcess:
    merged_env = os.environ.copy()
    merged_env.update(
        {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    if env:
        merged_env.update({str(k): str(v) for k, v in env.items()})
    return subprocess.run(
        args if not shell else str(args),
        cwd=str(cwd) if cwd else None,
        timeout=timeout,
        env=merged_env,
        capture_output=True,
        text=True,
        shell=shell,
    )


def detect_lan_ip() -> Optional[str]:
    """Best-effort LAN IP without making an actual network request."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return None
    finally:
        sock.close()


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "•" * len(value)
    return value[:3] + "•" * 10 + value[-3:]


def temp_workdir(prefix: str = "forge-") -> tempfile.TemporaryDirectory:
    return tempfile.TemporaryDirectory(prefix=prefix)


def file_kind(name: str, content_type: str = "") -> str:
    """Coarse input classification used by the UI and pipeline."""
    ext = Path(name).suffix.lower().lstrip(".")
    if ext in {"png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff", "heic", "heif", "avif"}:
        return "image"
    if ext in {"mp4", "mov", "m4v", "webm", "avi", "mkv", "ogv"}:
        return "video"
    if ext in {"mp3", "wav", "m4a", "aac", "flac", "ogg", "oga", "opus", "aiff", "aif"}:
        return "audio"
    if ext in {"stl", "obj", "ply", "glb", "gltf", "3mf", "off", "amf", "x3d", "fbx", "blend", "usdz", "usd", "usda", "usdc", "dae"}:
        return "mesh"
    if (content_type or "").startswith("image/"):
        return "image"
    if (content_type or "").startswith("video/"):
        return "video"
    if (content_type or "").startswith("audio/"):
        return "audio"
    return "file"


def render_template(template: str, values: Dict[str, str]) -> str:
    """Tiny {placeholder} renderer (does not touch Python-style braces)."""
    result = template
    for key, value in values.items():
        result = result.replace("{" + key + "}", value)
    return result


def short_prompt(text: str, limit: int = 82) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def app_banner() -> str:
    return f"{APP_NAME} {PACKAGE_VERSION}"
