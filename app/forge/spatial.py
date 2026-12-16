"""Spatial exports: Apple MV-HEVC spatial video, stereo HEIC spatial photo and a flat stereo pack."""
from __future__ import annotations

import fcntl
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image

from .errors import UserError
from .options import normalize_options
from .render import render_stereo
from .util import now_iso

APP_ROOT = Path(__file__).resolve().parent.parent
SWIFT_SOURCE = APP_ROOT / "spatial_export.swift"
HELPER_DEFAULT = APP_ROOT / "bin" / "spatial_export"
FOV_DEG = 32.0

REQUEST_MAP = {
    "width": "spatial_width",
    "spatial_width": "spatial_width",
    "separation": "spatial_separation",
    "spatial_separation": "spatial_separation",
    "video": "spatial_video",
    "spatial_video": "spatial_video",
    "photo": "spatial_photo",
    "spatial_photo": "spatial_photo",
    "flat": "spatial_flat",
    "spatial_flat": "spatial_flat",
    "seconds": "spatial_video_seconds",
    "duration": "spatial_video_seconds",
    "spatial_video_seconds": "spatial_video_seconds",
    "fps": "spatial_video_fps",
    "spatial_video_fps": "spatial_video_fps",
    "disparity_adjustment": "spatial_disparity_adjustment",
    "spatial_disparity_adjustment": "spatial_disparity_adjustment",
}


def request_options(body: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Map worker/HTTP request fields onto normalized spatial option keys."""
    if not isinstance(body, dict):
        return {}
    mapped = {
        target: body[source]
        for source, target in REQUEST_MAP.items()
        if source in body and body[source] is not None
    }
    if not mapped:
        return {}
    normalized = normalize_options(mapped, "auto")
    return {key: normalized[key] for key in mapped}


def _entry(path: Path, base: Path, label: str, kind: str, mime: str, group: str = "spatial") -> Dict[str, Any]:
    return {
        # base is the job's out/ folder; names include it so URLs resolve.
        "name": path.relative_to(base.parent).as_posix(),
        "label": label,
        "type": path.suffix.lstrip(".").lower(),
        "kind": kind,
        "mime": mime,
        "size": path.stat().st_size,
        "group": group,
    }


class SpatialHelperError(RuntimeError):
    """A Swift helper failure with the raw helper JSON attached for diagnostics."""

    def __init__(self, message: str, diagnostics: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics or {"error": message}


def helper_path() -> Path:
    """Return the compiled Swift helper, compiling it atomically on first use."""
    override = os.environ.get("THREEDAI_SPATIAL_HELPER")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return candidate
        raise SpatialHelperError(f"THREEDAI_SPATIAL_HELPER is not a file: {candidate}")
    if sys.platform != "darwin":
        raise SpatialHelperError("Apple spatial media export requires macOS.")
    if not SWIFT_SOURCE.is_file():
        raise SpatialHelperError(f"The spatial helper source is missing: {SWIFT_SOURCE}")
    target = HELPER_DEFAULT
    if target.is_file() and target.stat().st_mtime >= SWIFT_SOURCE.stat().st_mtime:
        return target
    compiler = os.environ.get("THREEDAI_SWIFTC") or shutil.which("swiftc") or "/usr/bin/swiftc"
    if not Path(compiler).exists() and not shutil.which(str(compiler)):
        raise SpatialHelperError("swiftc is not installed. Install Xcode or its command line tools.")
    target.parent.mkdir(parents=True, exist_ok=True)
    lock_path = target.with_suffix(".lock")
    with lock_path.open("w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.is_file() and target.stat().st_mtime >= SWIFT_SOURCE.stat().st_mtime:
            return target
        temp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        command = [str(compiler), "-O", "-parse-as-library", str(SWIFT_SOURCE), "-o", str(temp)]
        try:
            process = subprocess.run(command, capture_output=True, text=True, timeout=300)
        except Exception as exc:
            temp.unlink(missing_ok=True)
            raise SpatialHelperError(f"Could not run swiftc: {exc}") from exc
        if process.returncode != 0 or not temp.is_file():
            temp.unlink(missing_ok=True)
            detail = (process.stderr or process.stdout or "unknown compiler error")[-1500:]
            raise SpatialHelperError(
                "Could not compile the Swift spatial helper (needs Xcode command line tools): "
                + detail
            )
        temp.chmod(0o755)
        os.replace(temp, target)
    return target


def run_helper(command: str, args: Optional[Dict[str, Any]] = None, timeout: int = 240) -> Dict[str, Any]:
    """Run one spatial_export.swift command and return its JSON result."""
    helper = helper_path()
    line = [str(helper), command]
    for key, value in (args or {}).items():
        if value is None:
            continue
        line.extend([f"--{key}", str(value)])
    try:
        process = subprocess.run(line, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise SpatialHelperError(
            f"The spatial helper timed out after {timeout}s during {command}.",
            {"command": command, "error": "timeout", "timeout_seconds": timeout},
        ) from exc
    stdout = (process.stdout or "").strip()
    data: Dict[str, Any] = {}
    if stdout:
        for candidate in (stdout, stdout.splitlines()[-1]):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    data = parsed
                    break
            except Exception:
                continue
    if not data:
        data = {
            "ok": False,
            "stage": command,
            "error": f"spatial helper exited {process.returncode} without JSON output.",
            "returncode": process.returncode,
            "stdout": stdout[-1200:],
            "stderr": (process.stderr or "").strip()[-1200:],
        }
    if process.returncode != 0 or not data.get("ok"):
        message = str(data.get("error") or data.get("stage") or f"spatial helper {command} failed")
        if data.get("stage") and data.get("stage") not in message:
            message = f"{data['stage']}: {message}"
        diagnostics = dict(data)
        diagnostics.setdefault("command", command)
        diagnostics.setdefault("returncode", process.returncode)
        if process.stderr and process.stderr.strip():
            diagnostics.setdefault("stderr", process.stderr.strip()[-1200:])
        raise SpatialHelperError(message, diagnostics)
    return data


def helper_capabilities() -> Dict[str, Any]:
    try:
        return run_helper("capabilities", {}, timeout=30)
    except Exception as exc:  # noqa: BLE001 - diagnostics must never hide the main result
        return {
            "ok": False,
            "platform": sys.platform,
            "error": str(exc),
            "diagnostics": getattr(exc, "diagnostics", None),
        }


def write_spatial_photo(
    left_path: str | Path,
    right_path: str | Path,
    output_path: str | Path,
    baseline_mm: float,
    disparity_fraction: float,
) -> Dict[str, Any]:
    return run_helper(
        "photo",
        {
            "left": str(left_path),
            "right": str(right_path),
            "output": str(output_path),
            "baseline-mm": f"{baseline_mm:.6f}",
            "fov-deg": f"{FOV_DEG:.6f}",
            "disparity-adjustment": f"{disparity_fraction:.6f}",
        },
    )


def write_spatial_video(
    left_path: str | Path,
    right_path: str | Path,
    output_path: str | Path,
    duration: float,
    fps: int,
    baseline_mm: float,
    disparity_fraction: float,
) -> Dict[str, Any]:
    return run_helper(
        "video",
        {
            "left": str(left_path),
            "right": str(right_path),
            "output": str(output_path),
            "duration": f"{duration:.6f}",
            "fps": str(int(fps)),
            "baseline-mm": f"{baseline_mm:.6f}",
            "fov-deg": f"{FOV_DEG:.6f}",
            "disparity-adjustment": f"{disparity_fraction:.6f}",
        },
        timeout=300,
    )


def verify_photo_file(path: str | Path) -> Dict[str, Any]:
    return run_helper("verify-photo", {"path": str(path)})


def verify_video_file(path: str | Path) -> Dict[str, Any]:
    return run_helper("verify-video", {"path": str(path)})


def _close(actual: float, expected: float, relative: float = 0.02, floor: float = 0.002) -> bool:
    return abs(actual - expected) <= max(floor, abs(expected) * relative)


def _validate_photo(verify: Dict[str, Any], width: int, height: int, baseline_mm: float, disparity_fraction: float) -> List[str]:
    problems: List[str] = []
    if not verify.get("ok"):
        problems.append("photo readback returned ok=false")
    if int(verify.get("count") or 0) != 2:
        problems.append(f"expected 2 HEIC images, found {verify.get('count')}")
    if not verify.get("decoded_both"):
        problems.append("ImageIO did not decode both eyes")
    if not verify.get("stereo_pair"):
        problems.append("the HEIC is missing its stereo pair group or spatial metadata")
    if str(verify.get("type") or "").lower() != "public.heic":
        problems.append(f"unexpected image type {verify.get('type')!r}")
    if int(verify.get("width") or 0) != width or int(verify.get("height") or 0) != height:
        problems.append(f"unexpected photo size {verify.get('width')}x{verify.get('height')}")
    if (verify.get("left_index"), verify.get("right_index")) != (0, 1):
        problems.append(f"unexpected eye order left={verify.get('left_index')} right={verify.get('right_index')}")
    if str(verify.get("group_type") or "") != "ster":
        problems.append("stereo group type is not 'ster'")
    container = verify.get("container") or {}
    if not container.get("stereo_group_matches_items"):
        problems.append("stereo group does not reference both hvc1 items")
    if not container.get("disparity_on_both_eyes"):
        problems.append("disparity adjustment is not associated with both eyes")
    expected_disp = int(round(disparity_fraction * 10_000))
    if int(verify.get("disparity_adjustment_encoded") or 0) != expected_disp:
        problems.append(
            f"disparity adjustment {verify.get('disparity_adjustment_encoded')} != {expected_disp}"
        )
    if not _close(float(verify.get("baseline_mm") or 0), baseline_mm):
        problems.append(f"photo baseline {verify.get('baseline_mm')} mm != {baseline_mm:.4f} mm")
    if not _close(float(verify.get("fov_deg") or 0), FOV_DEG, relative=0.002, floor=0.05):
        problems.append(f"photo FOV {verify.get('fov_deg')} deg != {FOV_DEG} deg")
    if str(verify.get("camera_model") or "") != "SimplifiedPinhole":
        problems.append(f"unexpected camera model {verify.get('camera_model')!r}")
    return problems


def _validate_video(
    verify: Dict[str, Any],
    width: int,
    height: int,
    seconds: float,
    fps: int,
    baseline_mm: float,
    disparity_fraction: float,
) -> List[str]:
    problems: List[str] = []
    if not verify.get("ok"):
        problems.append("video readback returned ok=false")
    if not verify.get("playable"):
        problems.append("AVFoundation reports the movie is not playable")
    if int(verify.get("video_tracks") or 0) != 1:
        problems.append(f"expected 1 video track, found {verify.get('video_tracks')}")
    if str(verify.get("codec") or "") not in {"hvc1", "hev1"}:
        problems.append(f"codec is {verify.get('codec')!r}, not HEVC")
    if not verify.get("is_hevc") or not verify.get("mvhevc_stereo"):
        problems.append("stereo-tagged MV-HEVC format description was not found")
    if not verify.get("has_left_stereo_eye") or not verify.get("has_right_stereo_eye"):
        problems.append("left/right stereo eye flags are not both present")
    if int(verify.get("width") or 0) != width or int(verify.get("height") or 0) != height:
        problems.append(f"unexpected video size {verify.get('width')}x{verify.get('height')}")
    if str(verify.get("projection_kind") or "") != "Rectilinear":
        problems.append(f"projection is {verify.get('projection_kind')!r}, not Rectilinear")
    expected_frames = max(1, int(round(seconds * fps)))
    expected_duration = expected_frames / float(fps)
    actual_duration = float(verify.get("duration_seconds") or 0)
    if abs(actual_duration - expected_duration) > max(0.06, 1.0 / fps):
        problems.append(f"video duration {actual_duration:.3f}s != expected {expected_duration:.3f}s")
    if int(verify.get("reader_frames") or -1) != expected_frames:
        problems.append(f"decoded {verify.get('reader_frames')} frames, expected {expected_frames}")
    expected_um = int(round(baseline_mm * 1000.0))
    actual_um = int(verify.get("baseline_um") or 0)
    if abs(actual_um - expected_um) > 1:
        problems.append(f"video baseline {actual_um} um != {expected_um} um")
    expected_fov = int(round(FOV_DEG * 1000.0))
    if int(verify.get("horizontal_fov_millidegrees") or 0) != expected_fov:
        problems.append(
            f"video horizontal FOV {verify.get('horizontal_fov_millidegrees')} mdeg != {expected_fov}"
        )
    expected_disp = int(round(disparity_fraction * 10_000))
    if int(verify.get("disparity_adjustment_encoded") or 0) != expected_disp:
        problems.append(
            f"video disparity adjustment {verify.get('disparity_adjustment_encoded')} != {expected_disp}"
        )
    decode = verify.get("decode") or {}
    if not decode.get("decoded"):
        problems.append("AVFoundation could not decode a video frame")
    return problems


def _photo_summary(verify: Dict[str, Any]) -> Dict[str, Any]:
    container = verify.get("container") or {}
    keys = (
        "type",
        "count",
        "primary_index",
        "left_index",
        "right_index",
        "width",
        "height",
        "stereo_pair",
        "decoded_both",
        "group_type",
        "group_source",
        "camera_model",
        "baseline_mm",
        "fov_deg",
        "disparity_adjustment_encoded",
        "disparity_adjustment",
    )
    summary = {key: verify.get(key) for key in keys}
    summary["container"] = {
        key: container.get(key)
        for key in (
            "stereo_group_type",
            "stereo_group_entity_ids",
            "stereo_group_matches_items",
            "disparity_property_index",
            "disparity_property_value",
            "disparity_associated_items",
            "disparity_on_both_eyes",
        )
    }
    return summary


def _video_summary(verify: Dict[str, Any]) -> Dict[str, Any]:
    keys = (
        "codec",
        "is_hevc",
        "mvhevc_stereo",
        "has_left_stereo_eye",
        "has_right_stereo_eye",
        "width",
        "height",
        "duration_seconds",
        "nominal_fps",
        "baseline_um",
        "baseline_mm",
        "horizontal_fov_millidegrees",
        "fov_deg",
        "disparity_adjustment_encoded",
        "disparity_adjustment",
        "projection_kind",
        "playable",
        "reader_frames",
        "reader_error",
        "decode",
        "video_tracks",
    )
    return {key: verify.get(key) for key in keys}


def _write_sbs_mp4(sbs_path: Path, output_path: Path, seconds: float, fps: int) -> Dict[str, Any]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SpatialHelperError("ffmpeg is not installed, so the side-by-side MP4 fallback was skipped.")
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-loop",
        "1",
        "-framerate",
        str(int(fps)),
        "-t",
        f"{float(seconds):.3f}",
        "-i",
        str(sbs_path),
        "-an",
        "-vf",
        "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    process = subprocess.run(command, capture_output=True, text=True, timeout=180)
    if process.returncode != 0 or not output_path.is_file() or output_path.stat().st_size <= 0:
        output_path.unlink(missing_ok=True)
        detail = (process.stderr or process.stdout or "unknown ffmpeg error").strip()[-800:]
        raise SpatialHelperError("ffmpeg could not write the side-by-side MP4: " + detail)
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {"probed": False, "note": "ffprobe is not installed"}
    probe = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_name,width,height:format=duration",
            "-of",
            "json",
            str(output_path),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if probe.returncode != 0:
        output_path.unlink(missing_ok=True)
        raise SpatialHelperError(
            "ffprobe could not read the side-by-side MP4: " + (probe.stderr or "").strip()[-600:]
        )
    try:
        parsed = json.loads(probe.stdout or "{}")
    except Exception as exc:
        raise SpatialHelperError(f"ffprobe returned invalid JSON: {exc}") from exc
    streams = parsed.get("streams") or []
    if not streams or streams[0].get("codec_name") != "h264":
        output_path.unlink(missing_ok=True)
        raise SpatialHelperError("the side-by-side MP4 does not contain an H.264 video stream")
    return {"probed": True, "stream": streams[0], "format": parsed.get("format") or {}}


def create_spatial_pack(
    mesh: trimesh.Trimesh,
    out_dir: str | Path,
    options: Optional[Dict[str, Any]] = None,
    progress: Optional[Callable[[int, str], None]] = None,
    return_report: bool = False,
):
    """Create Apple spatial media plus the flat fallback pack from one stereo render.

    Returns the list of published file entries, or ``(entries, report)`` when
    ``return_report`` is true. Real Apple files are published only after their
    independent AVFoundation/ImageIO readback passes.
    """
    opts = normalize_options(options or {}, "auto")
    out_dir = Path(out_dir)
    spatial_dir = out_dir / "spatial"
    spatial_dir.mkdir(parents=True, exist_ok=True)
    width = int(opts["spatial_width"])
    if width % 2:
        width = min(1600, width + 1)
    separation_percent = float(opts["spatial_separation"])
    separation = separation_percent / 100.0
    want_video = bool(opts["spatial_video"])
    want_photo = bool(opts["spatial_photo"])
    want_flat = bool(opts["spatial_flat"])
    if not (want_video or want_photo or want_flat):
        raise UserError("Choose at least one spatial output: Apple video, Apple photo or flat stereo pack.")
    seconds = float(opts["spatial_video_seconds"])
    fps = int(opts["spatial_video_fps"])
    disparity_percent = float(opts["spatial_disparity_adjustment"])
    disparity_fraction = disparity_percent / 100.0

    extents = np.asarray(mesh.extents, dtype=float)
    max_extent = float(np.max(extents)) if extents.size else 0.0
    if not math.isfinite(max_extent) or max_extent <= 1e-6:
        raise UserError("The mesh has no measurable extent, so a stereo baseline cannot be set.")
    # render_stereo offsets each eye by separation * radius * 2, which is
    # separation * max_extent in the mesh's own (millimetre) space.
    baseline_mm = max(0.01, separation * max_extent)

    warnings: List[str] = []
    failures: Dict[str, Any] = {}
    capabilities = helper_capabilities()
    outputs: List[Dict[str, Any]] = []
    photo_status: Dict[str, Any] = {"requested": want_photo, "status": "skipped"}
    video_status: Dict[str, Any] = {"requested": want_video, "status": "skipped"}
    flat_meta: Dict[str, Any] = {"status": "skipped"}
    flat_ready = False

    if progress:
        progress(8, "Rendering left and right eyes")
    result = render_stereo(
        mesh,
        width=width,
        height=width,
        separation=separation,
        yaw_deg=34.0,
        pitch_deg=16.0,
        fov_deg=FOV_DEG,
        supersample=1.7 if width > 1000 else 2.0,
        max_faces=46000,
        want_depth=True,
    )
    left: Image.Image = result["left"].convert("RGB")
    right: Image.Image = result["right"].convert("RGB")

    temp_eye_dir: Optional[Path] = None
    if want_flat:
        eye_dir = spatial_dir
    else:
        temp_eye_dir = Path(tempfile.mkdtemp(prefix="3dai-spatial-eyes-"))
        eye_dir = temp_eye_dir
    left_path = eye_dir / "spatial_left.png"
    right_path = eye_dir / "spatial_right.png"
    try:
        left.save(left_path, optimize=True)
        right.save(right_path, optimize=True)

        if want_flat:
            if progress:
                progress(66, "Packaging flat stereo fallback")
            flat_files: List[Dict[str, Any]] = []
            depth_path = spatial_dir / "spatial_depth.png"
            depth_meta: Optional[Dict[str, Any]] = None
            if result.get("depth") is not None:
                depth = result["depth"]
                if depth.mode not in {"L", "RGB", "RGBA"}:
                    # Some camera angles produce a floating-point depth image; PNG
                    # cannot be written in mode F.
                    depth = depth.convert("L")
                depth.save(depth_path, optimize=True)
                result["depth"] = depth
                depth_meta = {
                    "file": "spatial/spatial_depth.png",
                    "encoding": "8-bit grayscale, near = white, normalized per render",
                }
                flat_files.append(_entry(depth_path, out_dir, "Depth map · PNG", "image", "image/png"))

            disparity_meta: Optional[Dict[str, Any]] = None
            raw_depth = result.get("raw_depth")
            if raw_depth is not None:
                raw = np.asarray(raw_depth, dtype=np.float32)
                valid = np.isfinite(raw) & (raw > 1e-6)
                render_h, render_w = raw.shape[:2]
                focal_render = (0.5 * render_h) / math.tan(math.radians(FOV_DEG) * 0.5)
                disparity_pixels = np.zeros_like(raw)
                max_render_disparity = 0.0
                if valid.any() and baseline_mm > 0:
                    disparity_pixels[valid] = focal_render * baseline_mm / raw[valid]
                    max_render_disparity = float(np.max(disparity_pixels[valid]))
                if max_render_disparity > 0:
                    normalized = np.clip(disparity_pixels / max_render_disparity * 255.0, 0, 255).astype(np.uint8)
                else:
                    normalized = np.zeros_like(raw, dtype=np.uint8)
                disparity_image = Image.fromarray(normalized, "L").resize((width, width), Image.LANCZOS)
                disparity_path = spatial_dir / "spatial_disparity.png"
                disparity_image.save(disparity_path, optimize=True)
                focal_output = (0.5 * width) / math.tan(math.radians(FOV_DEG) * 0.5)
                disparity_meta = {
                    "file": "spatial/spatial_disparity.png",
                    "encoding": "8-bit grayscale; near = white; normalized to max_disparity_px",
                    "focal_px": round(focal_output, 3),
                    "baseline_mm": round(baseline_mm, 4),
                    "max_disparity_px": round(max_render_disparity * width / float(render_w), 3),
                    "depth_range_mm": (
                        [round(float(raw[valid].min()), 3), round(float(raw[valid].max()), 3)]
                        if valid.any()
                        else []
                    ),
                }
                flat_files.append(
                    _entry(
                        disparity_path,
                        out_dir,
                        "Geometric disparity map · PNG",
                        "image",
                        "image/png",
                    )
                )

            gap = 10
            background = (14, 16, 22)
            sbs = Image.new("RGB", (left.width * 2 + gap, left.height), background)
            sbs.paste(left, (0, 0))
            sbs.paste(right, (left.width + gap, 0))
            sbs_path = spatial_dir / "stereo_side_by_side.jpg"
            sbs.save(sbs_path, quality=94, subsampling=0)

            cross = Image.new("RGB", (left.width * 2 + gap, left.height), background)
            cross.paste(right, (0, 0))
            cross.paste(left, (left.width + gap, 0))
            cross_path = spatial_dir / "stereo_cross_eye.jpg"
            cross.save(cross_path, quality=94, subsampling=0)

            # Red/cyan anaglyph (red from left, green/blue from right).
            left_rgb = np.asarray(left.convert("RGB"), dtype=np.uint8)
            right_rgb = np.asarray(right.convert("RGB"), dtype=np.uint8)
            anaglyph_array = np.stack(
                [left_rgb[:, :, 0], right_rgb[:, :, 1], right_rgb[:, :, 2]], axis=-1
            )
            anaglyph = Image.fromarray(anaglyph_array, "RGB")
            anaglyph_path = spatial_dir / "anaglyph_red_cyan.png"
            anaglyph.save(anaglyph_path, optimize=True)

            flat_files = [
                _entry(left_path, out_dir, "Spatial left eye · PNG", "image", "image/png"),
                _entry(right_path, out_dir, "Spatial right eye · PNG", "image", "image/png"),
                _entry(sbs_path, out_dir, "Side-by-side stereo · JPG", "image", "image/jpeg"),
                _entry(cross_path, out_dir, "Cross-eye stereo · JPG", "image", "image/jpeg"),
                _entry(anaglyph_path, out_dir, "Red/cyan anaglyph · PNG", "image", "image/png"),
            ] + flat_files

            sbs_mp4_meta: Optional[Dict[str, Any]] = None
            sbs_mp4_path = spatial_dir / "stereo_side_by_side.mp4"
            try:
                probe = _write_sbs_mp4(sbs_path, sbs_mp4_path, seconds, fps)
                flat_files.append(
                    _entry(
                        sbs_mp4_path,
                        out_dir,
                        "Side-by-side stereo · MP4 (fallback)",
                        "video",
                        "video/mp4",
                    )
                )
                sbs_mp4_meta = {
                    "file": "spatial/stereo_side_by_side.mp4",
                    "duration_seconds": seconds,
                    "fps": fps,
                    "probe": probe,
                }
            except Exception as exc:  # noqa: BLE001 - the flat images still form a valid fallback
                sbs_mp4_path.unlink(missing_ok=True)
                warnings.append(str(exc))

            mpo_path = spatial_dir / "stereo_photo.mpo"
            try:
                left.save(
                    mpo_path,
                    format="MPO",
                    save_all=True,
                    append_images=[right],
                    quality=95,
                    subsampling=0,
                )
                # Only publish a .mpo when the file really contains a stereo pair.
                with Image.open(mpo_path) as check:
                    if getattr(check, "n_frames", 1) < 2:
                        raise ValueError("Pillow did not write a two-frame MPO")
                flat_files.append(_entry(mpo_path, out_dir, "Stereo photo · MPO", "image", "image/mpo"))
            except Exception as exc:  # noqa: BLE001
                mpo_path.unlink(missing_ok=True)
                warnings.append(f"MPO stereo photo fallback was skipped: {exc}")

            outputs.extend(flat_files)
            flat_ready = bool(flat_files)
            flat_meta = {
                "status": "ready" if flat_ready else "failed",
                "files": [item["name"] for item in flat_files],
                "depth_map": depth_meta,
                "disparity_map": disparity_meta,
                "sbs_mp4": sbs_mp4_meta,
            }

        if want_photo:
            if progress:
                progress(76, "Writing Apple spatial photo (HEIC)")
            photo_path = spatial_dir / "spatial_photo.heic"
            try:
                write_info = write_spatial_photo(
                    left_path, right_path, photo_path, baseline_mm, disparity_fraction
                )
                verification = verify_photo_file(photo_path)
                problems = _validate_photo(verification, width, width, baseline_mm, disparity_fraction)
                if problems:
                    raise SpatialHelperError(
                        "Spatial photo readback failed: " + "; ".join(problems),
                        {"write": write_info, "verification": verification, "problems": problems},
                    )
                summary = _photo_summary(verification)
                outputs.append(
                    _entry(
                        photo_path,
                        out_dir,
                        "Apple spatial photo · HEIC",
                        "image",
                        "image/heic",
                    )
                )
                photo_status = {
                    "requested": True,
                    "status": "ready",
                    "file": photo_path.relative_to(out_dir.parent).as_posix(),
                    "verified": True,
                    "verification": summary,
                    "error": None,
                }
            except Exception as exc:  # noqa: BLE001 - report honestly and keep verified outputs
                photo_path.unlink(missing_ok=True)
                diagnostics = getattr(exc, "diagnostics", {"error": str(exc)})
                photo_status = {
                    "requested": True,
                    "status": "failed",
                    "file": None,
                    "verified": False,
                    "error": str(exc),
                    "diagnostics": diagnostics,
                }
                failures["spatial_photo"] = diagnostics
                warnings.append("Apple spatial photo failed: " + str(exc))

        if want_video:
            if progress:
                progress(86, "Writing Apple spatial video (MV-HEVC)")
            video_path = spatial_dir / "spatial_video.mov"
            try:
                write_info = write_spatial_video(
                    left_path,
                    right_path,
                    video_path,
                    seconds,
                    fps,
                    baseline_mm,
                    disparity_fraction,
                )
                verification = verify_video_file(video_path)
                problems = _validate_video(
                    verification, width, width, seconds, fps, baseline_mm, disparity_fraction
                )
                if problems:
                    raise SpatialHelperError(
                        "Spatial video readback failed: " + "; ".join(problems),
                        {"write": write_info, "verification": verification, "problems": problems},
                    )
                summary = _video_summary(verification)
                outputs.append(
                    _entry(
                        video_path,
                        out_dir,
                        "Apple spatial video · MV-HEVC MOV",
                        "video",
                        "video/quicktime",
                    )
                )
                video_status = {
                    "requested": True,
                    "status": "ready",
                    "file": video_path.relative_to(out_dir.parent).as_posix(),
                    "verified": True,
                    "verification": summary,
                    "error": None,
                }
            except Exception as exc:  # noqa: BLE001
                video_path.unlink(missing_ok=True)
                diagnostics = getattr(exc, "diagnostics", {"error": str(exc)})
                video_status = {
                    "requested": True,
                    "status": "failed",
                    "file": None,
                    "verified": False,
                    "error": str(exc),
                    "diagnostics": diagnostics,
                }
                failures["spatial_video"] = diagnostics
                warnings.append("Apple spatial video failed: " + str(exc))
    finally:
        if temp_eye_dir is not None:
            shutil.rmtree(temp_eye_dir, ignore_errors=True)

    scene = {
        "width": width,
        "height": width,
        "separation_fraction": separation,
        "separation_percent": separation_percent,
        "baseline_mm": round(baseline_mm, 4),
        "fov_deg": FOV_DEG,
        "disparity_adjustment": disparity_fraction,
        "disparity_adjustment_percent": disparity_percent,
        "video_seconds": seconds,
        "video_fps": fps,
        "video_frames": max(1, int(round(seconds * fps))),
        "mesh_extent_mm": [round(float(value), 3) for value in extents.tolist()],
    }
    diagnostics_payload = {
        "generated_at": now_iso(),
        "platform": capabilities,
        "scene": scene,
        "requested": {"apple_video": want_video, "apple_photo": want_photo, "flat_pack": want_flat},
        "failures": failures,
        "warnings": warnings,
        "photo": {
            "status": photo_status.get("status"),
            "error": photo_status.get("error"),
            "diagnostics": photo_status.get("diagnostics"),
        },
        "video": {
            "status": video_status.get("status"),
            "error": video_status.get("error"),
            "diagnostics": video_status.get("diagnostics"),
        },
        "flat": flat_meta,
    }

    if not outputs:
        diagnostic_path = spatial_dir / "spatial_diagnostics.json"
        diagnostic_path.write_text(json.dumps(diagnostics_payload, indent=2), encoding="utf-8")
        reasons = [
            f"{key}: {value.get('error') if isinstance(value, dict) else value}"
            for key, value in failures.items()
        ]
        message = "Spatial export produced no verified files."
        if reasons:
            message += " " + "; ".join(reasons)
        error = UserError(message)
        error.diagnostics = diagnostics_payload  # type: ignore[attr-defined]
        error.diagnostic_path = str(diagnostic_path)  # type: ignore[attr-defined]
        if progress:
            progress(100, "Spatial export failed")
        raise error

    verification_path = spatial_dir / "spatial_verification.json"
    manifest_path = spatial_dir / "spatial_manifest.json"
    diagnostic_path = spatial_dir / "spatial_diagnostics.json"

    verification_payload = {
        "generated_at": now_iso(),
        "platform": capabilities,
        "scene": scene,
        "apple_spatial_video": {
            "status": video_status.get("status"),
            "file": video_status.get("file"),
            "verified": video_status.get("verified", False),
            "error": video_status.get("error"),
        },
        "apple_spatial_photo": {
            "status": photo_status.get("status"),
            "file": photo_status.get("file"),
            "verified": photo_status.get("verified", False),
            "error": photo_status.get("error"),
        },
        "flat_pack": flat_meta,
        "warnings": warnings,
        "full_photo_verification": None,
        "full_video_verification": None,
    }
    if photo_status.get("status") == "ready":
        verification_payload["full_photo_verification"] = verify_photo_file(
            out_dir.parent / str(photo_status["file"])
        )
    if video_status.get("status") == "ready":
        verification_payload["full_video_verification"] = verify_video_file(
            out_dir.parent / str(video_status["file"])
        )
    verification_path.write_text(json.dumps(verification_payload, indent=2), encoding="utf-8")

    manifest_files = [item["name"] for item in outputs]
    manifest_files.append(verification_path.relative_to(out_dir.parent).as_posix())
    manifest_files.append(manifest_path.relative_to(out_dir.parent).as_posix())
    if failures or warnings:
        manifest_files.append(diagnostic_path.relative_to(out_dir.parent).as_posix())

    manifest = {
        "format": "3DAI spatial export",
        "width": width,
        "height": width,
        "separation_fraction": separation,
        "separation_percent": separation_percent,
        "baseline_mm": round(baseline_mm, 4),
        "camera": {
            "fov_deg": FOV_DEG,
            "baseline_mm": round(baseline_mm, 4),
            "projection": "rectilinear",
            "source": "3DAI software rasterizer geometry",
        },
        "disparity_adjustment": disparity_fraction,
        "disparity_adjustment_percent": disparity_percent,
        "video": {
            "duration_seconds": seconds,
            "fps": fps,
            "frames": max(1, int(round(seconds * fps))),
        },
        "requested": {"apple_video": want_video, "apple_photo": want_photo, "flat_pack": want_flat},
        "outputs": {
            "apple_spatial_video": {
                key: video_status.get(key)
                for key in ("status", "file", "verified", "error")
            },
            "apple_spatial_photo": {
                key: photo_status.get(key)
                for key in ("status", "file", "verified", "error")
            },
            "flat_pack": flat_meta,
        },
        "warnings": warnings,
        "files": manifest_files,
        "verification_file": verification_path.relative_to(out_dir.parent).as_posix(),
        "diagnostics_file": (
            diagnostic_path.relative_to(out_dir.parent).as_posix()
            if (failures or warnings)
            else None
        ),
        "description": (
            "Apple spatial video (stereo-tagged MV-HEVC .mov), Apple spatial photo (stereo HEIC "
            "with spatial metadata and stereo group) and a flat stereo fallback pack. Only files "
            "verified by AVFoundation/ImageIO readback are marked ready. Open the .mov or .heic "
            "in QuickTime/Photos on macOS 15+; the flat pack works everywhere."
        ),
        "renderer": "3DAI software rasterizer",
        "helper": "spatial_export.swift (AVFoundation + ImageIO)",
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    outputs.append(
        _entry(manifest_path, out_dir, "Spatial metadata · JSON", "data", "application/json")
    )
    outputs.append(
        _entry(
            verification_path,
            out_dir,
            "Spatial readback verification · JSON",
            "data",
            "application/json",
        )
    )
    if failures or warnings:
        diagnostic_path.write_text(json.dumps(diagnostics_payload, indent=2), encoding="utf-8")
        outputs.append(
            _entry(
                diagnostic_path,
                out_dir,
                "Spatial diagnostics · JSON",
                "data",
                "application/json",
            )
        )
    else:
        diagnostic_path.unlink(missing_ok=True)

    if progress:
        progress(100, "Spatial export ready" if not warnings else "Spatial export ready with warnings")
    report = {
        **scene,
        "flat_enabled": want_flat,
        "photo_enabled": want_photo,
        "video_enabled": want_video,
        "flat": flat_meta,
        "flat_status": "ready" if flat_ready else ("failed" if want_flat else "skipped"),
        "photo": photo_status,
        "video": video_status,
        "photo_status": photo_status.get("status"),
        "video_status": video_status.get("status"),
        "photo_file": photo_status.get("file"),
        "video_file": video_status.get("file"),
        "warnings": warnings,
        "failures": failures,
        "diagnostics": diagnostics_payload if (failures or warnings) else None,
        "files": [item["name"] for item in outputs],
        "capabilities": capabilities,
    }
    if return_report:
        return outputs, report
    return outputs
