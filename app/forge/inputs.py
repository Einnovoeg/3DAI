"""Input handling: images, video keyframes, audio transcription and descriptions."""
from __future__ import annotations

import base64
import math
import shlex
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from . import config, llm
from .errors import UserError
from .util import find_binary, human_size, run_process

# Pillow cannot open HEIC/HEIF (iPhone photos) or AVIF on its own. Register the
# optional plugins so every entry point that decodes an uploaded image works.
try:
    from pillow_heif import register_avif_opener, register_heif_opener

    register_heif_opener()
    register_avif_opener()
except Exception:
    pass

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
    ".avif",
}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv", ".ogv"}
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".oga", ".opus", ".aiff", ".aif"}


def open_image(path: str | Path) -> Image.Image:
    image = Image.open(path)
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        background = Image.new("RGBA", image.size, (255, 255, 255, 255))
        image = Image.alpha_composite(background, image.convert("RGBA")).convert("RGB")
    elif image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    return image


def grayscale_image(path: str | Path, autocontrast: bool = True) -> Image.Image:
    image = open_image(path)
    gray = ImageOps.grayscale(image)
    if autocontrast:
        gray = ImageOps.autocontrast(gray, cutoff=0.2)
    return gray


def image_info(path: str | Path) -> Dict[str, Any]:
    image = Image.open(path)
    return {
        "width": int(image.width),
        "height": int(image.height),
        "mode": image.mode,
        "format": image.format or Path(path).suffix.lstrip(".").upper(),
    }


def _ffprobe_info(path: Path) -> Dict[str, Any]:
    ffprobe = find_binary("ffprobe")
    if not ffprobe:
        return {}
    try:
        proc = run_process(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "format=duration:stream=width,height,avg_frame_rate,nb_frames",
                "-of",
                "json",
                str(path),
            ],
            timeout=30,
        )
        if proc.returncode != 0:
            return {}
        import json

        data = json.loads(proc.stdout)
        stream = (data.get("streams") or [{}])[0]
        duration = float((data.get("format") or {}).get("duration") or 0.0)
        return {
            "duration": duration,
            "width": stream.get("width"),
            "height": stream.get("height"),
            "fps": stream.get("avg_frame_rate"),
            "frames": stream.get("nb_frames"),
        }
    except Exception:
        return {}


def _sharpness(image: Image.Image) -> float:
    gray = image.convert("L")
    gray.thumbnail((320, 320))
    array = np.asarray(gray, dtype=np.float32)
    if array.ndim != 2 or min(array.shape) < 3:
        return 0.0
    lap = (
        -4.0 * array[1:-1, 1:-1]
        + array[:-2, 1:-1]
        + array[2:, 1:-1]
        + array[1:-1, :-2]
        + array[1:-1, 2:]
    )
    return float(lap.var())


def _frame_contact_sheet(frames: List[Dict[str, Any]], out_path: Path) -> None:
    if not frames:
        return
    columns = min(4, len(frames))
    rows = int(math.ceil(len(frames) / columns))
    cell_w, cell_h = 260, 190
    sheet = Image.new("RGB", (columns * cell_w, rows * cell_h), (16, 18, 24))
    draw = ImageDraw.Draw(sheet)
    for index, frame in enumerate(frames):
        thumb = Image.open(frame["path"]).convert("RGB")
        thumb.thumbnail((cell_w - 16, cell_h - 40), Image.LANCZOS)
        x = (index % columns) * cell_w + (cell_w - thumb.width) // 2
        y = (index // columns) * cell_h + 8
        sheet.paste(thumb, (x, y))
        label = f"{frame['time']:.1f}s" + ("  ★ best" if frame.get("best") else "")
        draw.text(((index % columns) * cell_w + 10, y + thumb.height + 8), label, fill=(210, 210, 220))
    sheet.save(out_path, quality=90)


def extract_video_frames(
    path: str | Path,
    out_dir: str | Path,
    count: int = 10,
) -> Dict[str, Any]:
    """Extract evenly spaced frames and choose the sharpest representative frame."""
    path = Path(path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_binary("ffmpeg")
    if not ffmpeg:
        raise UserError("ffmpeg is required to read video inputs. Install ffmpeg and try again.")
    info = _ffprobe_info(path)
    duration = float(info.get("duration") or 0.0)
    times: List[float] = []
    if duration > 0.2:
        safe_count = max(3, min(int(count), 16))
        times = [duration * (i + 0.5) / safe_count for i in range(safe_count)]
    frames: List[Dict[str, Any]] = []
    if times:
        for index, timestamp in enumerate(times):
            frame_path = out_dir / f"frame_{index:02d}.jpg"
            proc = run_process(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    f"{timestamp:.3f}",
                    "-i",
                    str(path),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "2",
                    "-y",
                    str(frame_path),
                ],
                timeout=90,
            )
            if proc.returncode == 0 and frame_path.exists() and frame_path.stat().st_size > 0:
                try:
                    image = open_image(frame_path)
                except Exception:
                    continue
                brightness = float(np.asarray(image.convert("L"), dtype=np.float32).mean())
                frames.append(
                    {
                        "path": str(frame_path),
                        "time": timestamp,
                        "score": _sharpness(image),
                        "brightness": brightness,
                    }
                )
    if not frames:
        # Fallback: let ffmpeg pick roughly one frame per second.
        pattern = out_dir / "frame_%03d.jpg"
        proc = run_process(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-vf",
                "fps=1",
                "-frames:v",
                str(max(3, min(count, 10))),
                "-q:v",
                "2",
                "-y",
                str(pattern),
            ],
            timeout=180,
        )
        for frame_path in sorted(out_dir.glob("frame_*.jpg")):
            try:
                image = open_image(frame_path)
            except Exception:
                continue
            frames.append(
                {
                    "path": str(frame_path),
                    "time": 0.0,
                    "score": _sharpness(image),
                    "brightness": float(np.asarray(image.convert("L"), dtype=np.float32).mean()),
                }
            )
    if not frames:
        raise UserError("No video frames could be extracted from this file.")
    # Prefer sharp frames with a usable exposure.
    def rank(frame: Dict[str, Any]) -> float:
        brightness = frame.get("brightness", 128.0)
        exposure_penalty = abs(brightness - 128.0) / 128.0
        return frame.get("score", 0.0) * (1.0 - 0.65 * exposure_penalty)

    for frame in frames:
        if frame.get("brightness", 128) < 12 or frame.get("brightness", 128) > 248:
            frame["score"] *= 0.2
    frames.sort(key=rank, reverse=True)
    frames[0]["best"] = True
    frames.sort(key=lambda frame: frame.get("time", 0.0))
    contact = out_dir / "contact_sheet.jpg"
    _frame_contact_sheet(frames, contact)
    best_path = next(frame["path"] for frame in frames if frame.get("best"))
    return {
        "frames": frames,
        "best": best_path,
        "contact_sheet": str(contact),
        "duration": duration,
        "info": info,
    }


def transcribe_audio(path: str | Path) -> str:
    """Transcribe audio with a custom command or an OpenAI-compatible endpoint."""
    path = Path(path)
    custom = str(config.value("transcribe_cmd") or "").strip()
    if custom:
        if "{input}" not in custom:
            raise UserError(
                "The local transcription command must contain the {input} placeholder. "
                "Open Settings → Voice & transcription and add {input}, for example: "
                "whisper-cli -m model.bin -f {input} -nt"
            )
        command = custom.replace("{input}", shlex.quote(str(path)))
        proc = run_process(command, timeout=600, shell=True)
        if proc.returncode != 0:
            tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()[-8:]
            raise UserError("The transcription command failed:\n" + "\n".join(tail))
        text = (proc.stdout or "").strip()
        if text:
            return text
        raise UserError("The transcription command produced no text on stdout.")
    base = str(config.value("llm_base_url") or "").rstrip("/")
    key = config.secret("llm_api_key")
    if not base:
        raise UserError(
            "Voice transcription is not configured. Open Settings → Voice & transcription "
            "and add a local transcription command or an OpenAI-compatible endpoint and key, "
            "or type the prompt instead."
        )
    if not key and not config.is_local_base_url(base):
        raise UserError(
            "Voice transcription needs an API key for this endpoint. Open Settings → Voice & "
            "transcription and add an LLM API key, point the base URL at a local "
            "OpenAI-compatible endpoint (for example http://127.0.0.1:11434/v1), or add "
            "a local transcription command."
        )
    headers = {}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        with httpx.Client(timeout=httpx.Timeout(connect=20, read=180, write=180, pool=20)) as client:
            with path.open("rb") as handle:
                response = client.post(
                    f"{base}/audio/transcriptions",
                    headers=headers,
                    data={"model": str(config.value("transcribe_model") or "whisper-1")},
                    files={"file": (path.name, handle, "application/octet-stream")},
                )
            response.raise_for_status()
            data = response.json()
            text = str(data.get("text") or "").strip()
            if text:
                return text
    except httpx.TimeoutException as exc:
        raise UserError(
            "The transcription endpoint timed out. Check the base URL and network, try a "
            "shorter clip, or add a local transcription command in Settings → Voice & transcription."
        ) from exc
    except httpx.HTTPStatusError as exc:
        snippet = ""
        try:
            snippet = exc.response.text[:400]
        except Exception:
            pass
        raise UserError(
            f"Transcription returned HTTP {exc.response.status_code}. {snippet}"
        ) from exc
    except Exception as exc:
        raise UserError(f"Could not transcribe audio: {exc}") from exc
    raise UserError("The transcription service returned no text. Speak longer, check the transcription settings, or type the prompt.")


_BASIC_COLORS = {
    "black": (15, 15, 18),
    "charcoal": (45, 48, 55),
    "gray": (128, 128, 132),
    "silver": (196, 198, 204),
    "white": (245, 245, 245),
    "cream": (242, 228, 197),
    "red": (190, 55, 50),
    "orange": (220, 130, 55),
    "yellow": (226, 205, 85),
    "green": (82, 150, 92),
    "teal": (62, 160, 155),
    "blue": (65, 105, 180),
    "purple": (120, 82, 160),
    "pink": (215, 130, 160),
    "brown": (120, 85, 60),
}


def _color_name(rgb: Tuple[int, int, int]) -> str:
    best = min(
        _BASIC_COLORS.items(),
        key=lambda item: sum((item[1][i] - rgb[i]) ** 2 for i in range(3)),
    )
    return best[0]


def local_image_description(path: str | Path) -> str:
    image = open_image(path)
    width, height = image.size
    orientation = "square" if abs(width - height) <= max(width, height) * 0.08 else ("landscape" if width > height else "portrait")
    thumb = image.copy().convert("RGB")
    thumb.thumbnail((96, 96))
    quantized = thumb.quantize(colors=5, method=Image.Quantize.MEDIANCUT).convert("RGB")
    colors = quantized.getcolors(maxcolors=10000) or []
    colors.sort(reverse=True)
    names = []
    for _, rgb in colors[:3]:
        name = _color_name(rgb)
        if name not in names:
            names.append(name)
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    contrast = float(gray.std())
    mood = "high-contrast" if contrast > 62 else ("soft" if contrast < 30 else "balanced")
    palette = ", ".join(names) if names else "neutral"
    return (
        f"A {orientation} image ({width}×{height}) with a {mood} palette of {palette}. "
        "Translate the shapes and tonal variation into a sculptural bas-relief."
    )


def local_mesh_description(report: Dict[str, Any], name: str = "mesh") -> str:
    bounds = report.get("bounds_mm") or []
    dims = " × ".join(str(value) for value in bounds)
    shape = ""
    try:
        values = sorted(float(value) for value in bounds)
        if len(values) == 3 and values[0] > 0:
            if values[2] / values[0] <= 1.18:
                shape = "Its overall form is compact and box-like. "
            elif values[0] / values[2] <= 0.25:
                shape = "Its overall form is flat and plaque-like. "
            elif values[1] / values[2] >= 3.0:
                shape = "Its overall form is tall and slender. "
    except Exception:
        shape = ""
    volume = report.get("volume_cm3")
    volume_text = f" Volume {volume} cm³." if volume is not None else ""
    return (
        f"A 3D model named “{name}” measuring {dims} mm, with "
        f"{report.get('triangles', 0):,} triangles and "
        f"{report.get('components', 1)} connected body/bodies. "
        f"{shape}It is {'watertight' if report.get('watertight') else 'not watertight'}."
        f"{volume_text}"
    )


def _local_file_description(path: Path) -> str:
    """Describe any other file: text excerpt for readable files, metadata otherwise."""
    size = path.stat().st_size if path.exists() else 0
    text_suffixes = {
        ".txt",
        ".md",
        ".csv",
        ".tsv",
        ".json",
        ".xml",
        ".yaml",
        ".yml",
        ".srt",
        ".vtt",
        ".log",
        ".ini",
        ".toml",
        ".html",
        ".htm",
        ".py",
        ".js",
        ".css",
    }
    if path.suffix.lower() in text_suffixes and size > 0:
        try:
            raw = path.read_bytes()[:6000]
            if b"\x00" not in raw:
                text = raw.decode("utf-8", errors="replace")
                preview = " ".join(text.split())[:400]
                if preview:
                    return (
                        f"Text file “{path.name}” ({human_size(size)}). "
                        f"Opening text: {preview}"
                    )
        except Exception:
            pass
    return (
        f"File “{path.name}” ({human_size(size)}). "
        "Use it as a reference attachment, or attach a supported photo, video, audio clip or 3D file to describe or build from it."
    )


def describe_file(path: str | Path, kind: str, mesh_report_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    path = Path(path)
    kind = (kind or "").lower()
    if kind == "audio":
        text = transcribe_audio(path)
        return {"description": text, "source": "transcription"}
    if kind == "mesh" or mesh_report_data is not None:
        from .mesh_ops import mesh_report

        if mesh_report_data is None:
            from .mesh_ops import load_mesh

            mesh_report_data = mesh_report(load_mesh(path))
        return {
            "description": local_mesh_description(mesh_report_data, path.stem),
            "source": "local",
        }
    if kind in {"", "file"}:
        return {"description": _local_file_description(path), "source": "local"}
    frame_path = path
    extra = ""
    if kind == "video":
        directory = Path(tempfile.mkdtemp(prefix="forge-describe-"))
        try:
            result = extract_video_frames(path, directory, count=5)
            frame_path = Path(result["best"])
            extra = f" From a {result.get('duration', 0):.1f}s video."
            if llm.configured():
                try:
                    description = llm.describe_image(str(frame_path))
                    return {
                        "description": description + extra,
                        "source": "vision",
                    }
                except Exception:
                    pass
            description = local_image_description(frame_path) + extra
            return {"description": description, "source": "local"}
        finally:
            shutil.rmtree(directory, ignore_errors=True)
    if llm.configured():
        try:
            description = llm.describe_image(str(path))
            return {"description": description, "source": "vision"}
        except Exception as exc:
            fallback = local_image_description(path)
            return {
                "description": fallback,
                "source": "local",
                "note": f"Vision model unavailable: {exc}",
            }
    return {"description": local_image_description(path), "source": "local"}
