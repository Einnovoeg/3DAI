"""Monocular depth with Depth Anything V2, used for photo reliefs.

The weights are a single safetensors file; the architecture comes from the
matching config. If either is missing the relief engine quietly keeps using
image brightness, so nothing breaks.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
from PIL import Image, ImageOps

from . import config
from .util import models_root

_LOCK = threading.Lock()
_MODEL: Any = None
_KEY: Optional[str] = None


def model_dir() -> Path:
    """Return the configured model folder, or a portable per-user default."""
    configured = str(config.value("depth_dir") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return models_root() / "depth-anything"


def weights_path() -> Optional[Path]:
    """Find the safetensors weights inside the configured model folder."""
    root = model_dir()
    for name in ("model.safetensors", "weights.safetensors"):
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None


def available() -> bool:
    return weights_path() is not None and (model_dir() / "config.json").is_file()


def status() -> Dict[str, Any]:
    path = weights_path()
    return {
        "ready": available(),
        "weights": str(path) if path else "",
        "dir": str(model_dir()),
        "reason": (
            ""
            if available()
            else "Depth Anything V2 weights were not found. "
            "Run app/env/bin/python app/model_setup.py download depth."
        ),
    }


def _device() -> str:
    import torch

    if str(config.value("depth_device") or "auto").lower() == "cpu":
        return "cpu"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def load_model() -> Any:
    global _MODEL, _KEY
    weights = weights_path()
    cfg_path = model_dir() / "config.json"
    if weights is None or not cfg_path.is_file():
        raise FileNotFoundError("Depth Anything V2 is not installed.")
    key = f"{weights}:{_device()}"
    with _LOCK:
        if _MODEL is not None and _KEY == key:
            return _MODEL
        import torch
        from safetensors.torch import load_file
        from transformers import DepthAnythingConfig, DepthAnythingForDepthEstimation

        cfg = DepthAnythingConfig.from_json_file(str(cfg_path))
        model = DepthAnythingForDepthEstimation(cfg)
        state = load_file(str(weights), device="cpu")
        missing, unexpected = model.load_state_dict(state, strict=False)
        if unexpected or len(missing) > 4:
            raise RuntimeError(
                f"Depth weights do not match the architecture ({len(missing)} missing, "
                f"{len(unexpected)} unexpected)."
            )
        model.to(_device()).eval()
        _MODEL = model
        _KEY = key
        return model


def depth_map(image_path: str | Path, size: tuple[int, int] = (518, 518)) -> np.ndarray:
    """Float32 inverse-depth in 0..1, higher = closer, sized to ``size`` (w, h)."""
    import torch

    model = load_model()
    image = ImageOps.exif_transpose(Image.open(image_path)).convert("RGB")
    prepared = image.resize(size, Image.LANCZOS)
    array = np.asarray(prepared, dtype=np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    array = (array - mean) / std
    tensor = torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0).to(_device())
    with torch.inference_mode():
        predicted = model(pixel_values=tensor).predicted_depth
        predicted = torch.nn.functional.interpolate(
            predicted.unsqueeze(1), size=(size[1], size[0]), mode="bicubic", align_corners=False
        )[0, 0]
        values = predicted.detach().float().cpu().numpy()
    low, high = float(values.min()), float(values.max())
    if high - low < 1e-6:
        return np.zeros(size[::-1], dtype=np.float32)
    return np.clip((values - low) / (high - low), 0.0, 1.0).astype(np.float32)
