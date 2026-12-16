"""Normalize user options into a safe, predictable job configuration."""
from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterable, List, Optional

from .exporters import SUPPORTED_FORMATS

DEFAULT_OPTIONS: Dict[str, Any] = {
    "quality": "standard",
    "max_mm": 120.0,
    "relief_mode": "relief",
    "shape": "rect",
    "relief_depth": None,
    "base_thickness": None,
    "invert": False,
    "frame": True,
    "formats": ["stl", "glb", "3mf", "obj"],
    "repair": True,
    "watertight": False,
    "smooth": 0,
    "decimate": 0,
    "resize": False,
    "designer": "procedural",
    "cloud_provider": "auto",
    "foreground_ratio": 0.85,
    "height_source": "tone",
    "video_frames": 10,
    "spatial_width": 900,
    "spatial_separation": 3.5,
    "spatial_video": True,
    "spatial_photo": True,
    "spatial_flat": True,
    "spatial_video_seconds": 2.0,
    "spatial_video_fps": 30,
    "spatial_disparity_adjustment": 2.0,
    "thumbnail": True,
    "voxel_resolution": 180,
}


def _bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _number(value: Any, default: Optional[float], low: float, high: float) -> Optional[float]:
    if value is None or value == "":
        return default
    try:
        number = float(value)
    except Exception:
        return default
    if not math.isfinite(number):
        return default
    return max(low, min(high, number))


def _integer(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except Exception:
        return default
    return max(low, min(high, number))


def _parse(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            value = json.loads(raw)
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}
    return {}


def normalize_options(raw: Any, mode: str = "auto") -> Dict[str, Any]:
    data = _parse(raw)
    result = dict(DEFAULT_OPTIONS)
    quality = str(data.get("quality") or result["quality"]).lower()
    if quality not in {"draft", "standard", "high", "ultra"}:
        quality = "standard"
    result["quality"] = quality

    if "max_mm" in data:
        if data.get("max_mm") in (None, "", 0, "0", False):
            result["max_mm"] = None
        else:
            result["max_mm"] = _number(data.get("max_mm"), 120.0, 10.0, 1200.0)
    relief_mode = str(data.get("relief_mode") or mode or "relief").lower()
    if mode in {"relief", "lithophane"}:
        relief_mode = mode
    if relief_mode not in {"relief", "lithophane"}:
        relief_mode = "relief"
    result["relief_mode"] = relief_mode

    shape = str(data.get("shape") or "rect").lower()
    result["shape"] = shape if shape in {"rect", "circle"} else "rect"
    result["relief_depth"] = _number(data.get("relief_depth"), None, 0.4, 20.0)
    result["base_thickness"] = _number(data.get("base_thickness"), None, 0.4, 20.0)
    result["invert"] = _bool(data.get("invert"), False)
    result["frame"] = _bool(data.get("frame"), True)
    result["repair"] = _bool(data.get("repair"), True)
    result["watertight"] = _bool(data.get("watertight"), False)
    result["smooth"] = _integer(data.get("smooth"), 0, 0, 20)
    result["decimate"] = _integer(data.get("decimate"), 0, 0, 2_000_000)
    if result["decimate"] and result["decimate"] < 100:
        result["decimate"] = 0
    result["resize"] = _bool(data.get("resize"), False)
    designer = str(data.get("designer") or ("llm" if mode == "designer" else "procedural")).lower()
    result["designer"] = "llm" if designer == "llm" else "procedural"
    provider = str(data.get("cloud_provider") or "auto").lower()
    result["cloud_provider"] = provider if provider in {"auto", "fal", "replicate"} else "auto"
    result["foreground_ratio"] = _number(data.get("foreground_ratio"), 0.85, 0.4, 1.0)
    height_source = str(data.get("height_source") or "tone").lower()
    result["height_source"] = height_source if height_source in {"tone", "depth"} else "tone"
    result["video_frames"] = _integer(data.get("video_frames"), 10, 3, 16)
    result["spatial_width"] = _integer(data.get("spatial_width"), 900, 320, 1600)
    result["spatial_separation"] = _number(
        data.get("spatial_separation"), 3.5, 0.2, 12.0
    )
    result["spatial_video"] = _bool(data.get("spatial_video"), True)
    result["spatial_photo"] = _bool(data.get("spatial_photo"), True)
    result["spatial_flat"] = _bool(data.get("spatial_flat"), True)
    result["spatial_video_seconds"] = _number(
        data.get("spatial_video_seconds"), 2.0, 0.5, 10.0
    )
    result["spatial_video_fps"] = _integer(data.get("spatial_video_fps"), 30, 10, 60)
    result["spatial_disparity_adjustment"] = _number(
        data.get("spatial_disparity_adjustment"), 2.0, -10.0, 10.0
    )
    result["thumbnail"] = _bool(data.get("thumbnail"), True)
    result["voxel_resolution"] = _integer(data.get("voxel_resolution"), 180, 48, 260)

    formats = data.get("formats")
    if isinstance(formats, str):
        formats = [formats]
    if not isinstance(formats, (list, tuple)):
        formats = DEFAULT_OPTIONS["formats"]
    cleaned: List[str] = []
    for value in formats:
        key = str(value).lower().strip().lstrip(".")
        if key == "ascii-stl":
            key = "stl_ascii"
        if key in SUPPORTED_FORMATS and key not in cleaned:
            cleaned.append(key)
    result["formats"] = cleaned[:12] or list(DEFAULT_OPTIONS["formats"])
    return result


def allowed_formats() -> List[str]:
    return list(SUPPORTED_FORMATS)
