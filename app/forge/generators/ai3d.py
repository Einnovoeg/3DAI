"""Local image-to-3D with Stable Fast 3D, running on the Mac GPU (MPS).

No network and no server: the weights live on disk and the model is loaded into
this process on first use. If the weights are missing the pipeline falls back to
the relief engine, so the app keeps working before anything is downloaded.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image

from .. import config
from ..errors import GenerationError, UserError
from ..util import models_root

APP_DIR = Path(__file__).resolve().parents[2]
VENDOR_DIR = APP_DIR / "vendor" / "sf3d"
WEIGHT_NAMES = ("config.yaml", "model.safetensors", "dinov2-large-config.json")

_LOCK = threading.Lock()
_MODEL: Any = None
_MODEL_KEY: Optional[str] = None
_CLIP_PATCHED = False


def _progress(progress: Optional[Callable[[int, str], None]], value: int, message: str) -> None:
    if progress:
        progress(value, message)


def _ensure_vendor() -> None:
    if not VENDOR_DIR.is_dir():
        raise UserError("The Stable Fast 3D code is missing from app/vendor/sf3d.")
    if str(VENDOR_DIR) not in sys.path:
        sys.path.insert(0, str(VENDOR_DIR))


def _models_root() -> Path:
    """Default per-user folder for optional local model weights."""
    return models_root()


def model_dir() -> Path:
    """Where the SF3D config + weights live (configured or per-user default)."""
    configured = str(config.value("sf3d_dir") or "").strip()
    if configured:
        return Path(configured).expanduser()
    return _models_root() / "stable-fast-3d"


def clip_file() -> Optional[Path]:
    """Locate the OpenCLIP ViT-B/32 weights used for SF3D material output."""
    configured = str(config.value("sf3d_clip_file") or "").strip()
    candidates = [Path(configured).expanduser()] if configured else []
    candidates.append(_models_root() / "clip" / "open_clip_pytorch_model.bin")
    for path in candidates:
        if path.is_file():
            return path
    return None


def weights_ready() -> bool:
    root = model_dir()
    return all((root / name).is_file() for name in WEIGHT_NAMES)


def availability() -> Dict[str, Any]:
    root = model_dir()
    return {
        "ready": weights_ready(),
        "dir": str(root),
        "clip": str(clip_file()) if clip_file() else "",
        "u2net": str(Path(os.environ.get("U2NET_HOME") or Path.home() / ".u2net") / "u2net.onnx"),
        "reason": (
            ""
            if weights_ready()
            else f"Stable Fast 3D weights were not found in {root}. "
            "Run app/env/bin/python app/model_setup.py download sf3d clip u2net."
        ),
    }


def _patch_dinov2() -> None:
    """Build the DINOv2 tokenizer from config instead of downloading it.

    The SF3D checkpoint already contains every DINOv2 weight, so the upstream
    ``from_pretrained('facebook/dinov2-large')`` call only wastes 1.2 GB of
    bandwidth and disk.
    """
    from sf3d.models.tokenizers import dinov2 as sf_dinov2

    config_path = model_dir() / "dinov2-large-config.json"
    if not config_path.is_file():
        return

    def _from_config(cls, *args, **kwargs):
        cfg = sf_dinov2.Dinov2Config.from_json_file(str(config_path))
        return cls(cfg)

    sf_dinov2.Dinov2Model.from_pretrained = classmethod(_from_config)


def _patch_clip() -> None:
    """Point open_clip at the local ViT-B-32 file instead of the HF hub."""
    global _CLIP_PATCHED
    if _CLIP_PATCHED:
        return
    weights = clip_file()
    if not weights:
        return
    import open_clip

    original = open_clip.create_model_and_transforms

    def patched(model_name="ViT-B-32", pretrained=None, **kwargs):
        if pretrained is not None and "laion2b" in str(pretrained):
            pretrained = str(weights)
        return original(model_name, pretrained=pretrained, **kwargs)

    open_clip.create_model_and_transforms = patched
    _CLIP_PATCHED = True


def _device() -> str:
    import torch

    if str(config.value("sf3d_device") or "auto").lower() == "cpu":
        return "cpu"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def load_model() -> Any:
    """Load SF3D once per process and keep it resident."""
    global _MODEL, _MODEL_KEY
    root = model_dir()
    if not weights_ready():
        raise UserError(
            "Stable Fast 3D is not installed. Put config.yaml and model.safetensors in "
            f"{root}, or choose the photo relief engine."
        )
    key = f"{root}:{_device()}"
    with _LOCK:
        if _MODEL is not None and _MODEL_KEY == key:
            return _MODEL
        _ensure_vendor()
        os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

        import torch

        _patch_dinov2()
        _patch_clip()

        from sf3d.system import SF3D

        device = _device()
        model = SF3D.from_pretrained(str(root), "config.yaml", "model.safetensors")
        model.to(device)
        model.eval()
        try:
            torch.set_grad_enabled(False)
        except Exception:
            pass
        _MODEL = model
        _MODEL_KEY = key
        return model


def _cutout(image_path: Path, margin: float = 0.85) -> Image.Image:
    """Foreground cutout with a transparent background, as SF3D expects."""
    image = Image.open(image_path)
    image = image.convert("RGBA")
    has_alpha = bool(np.asarray(image)[:, :, 3].min() < 250)
    if not has_alpha:
        try:
            # rembg looks in U2NET_HOME (default ~/.u2net). Set it before the
            # import so every job in this worker uses the same model file.
            os.environ.setdefault("U2NET_HOME", str(Path.home() / ".u2net"))
            import rembg

            session = rembg.new_session("u2net")
            image = rembg.remove(image, session=session, post_process_mask=True)
        except Exception as exc:  # pragma: no cover - depends on optional download
            raise UserError(
                "Removing the background needs the u2net model (about 176 MB). "
                "Run app/env/bin/python app/model_setup.py download u2net, "
                f"or upload a PNG with transparency. ({exc})"
            ) from exc
    from sf3d.utils import resize_foreground

    return resize_foreground(image, margin)


def _bake_resolution(quality: str) -> int:
    return {
        "draft": 512,
        "standard": 1024,
        "high": 1536,
        "ultra": 2048,
    }.get(str(quality or "standard").lower(), 1024)


def _texture_to_array(texture: Any) -> Optional[np.ndarray]:
    if texture is None:
        return None
    try:
        if isinstance(texture, Image.Image):
            return np.asarray(texture.convert("RGB"))
        return np.asarray(texture)
    except Exception:
        return None


def build_ai3d_mesh(
    image_path: str | Path,
    workdir: str | Path,
    options: Optional[Dict[str, Any]] = None,
    progress: Optional[Callable[[int, str], None]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Reconstruct a textured mesh from one photo."""
    options = options or {}
    image_path = Path(image_path)
    workdir = Path(workdir)
    if not image_path.is_file():
        raise UserError("Local image-to-3D needs a photo.")

    _ensure_vendor()

    _progress(progress, 12, "Cutting out the subject")
    cutout = _cutout(image_path, float(options.get("foreground_ratio") or 0.85))

    _progress(progress, 20, "Loading Stable Fast 3D")
    model = load_model()

    import torch

    device = _device()
    resolution = _bake_resolution(str(options.get("quality") or "standard"))
    _progress(progress, 30, "Reconstructing the surface")
    with torch.inference_mode():
        mesh, glob = model.run_image(
            cutout,
            bake_resolution=resolution,
            remesh="none",
            vertex_count=-1,
            estimate_illumination=False,
        )

    if mesh is None or len(mesh.faces) == 0:
        raise GenerationError("Stable Fast 3D returned an empty mesh. Try a cleaner photo.")

    meta: Dict[str, Any] = {
        "engine": "ai3d",
        "model": "stabilityai/stable-fast-3d",
        "device": device,
        "bake_resolution": resolution,
        "foreground_ratio": float(options.get("foreground_ratio") or 0.85),
        "vertices": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "textured": bool(isinstance(mesh.visual, trimesh.visual.TextureVisuals)),
    }
    if glob:
        for key in ("roughness", "metallic"):
            try:
                value = glob.get(f"decoder_{key}", glob.get(key))
                if value is not None:
                    meta[key] = round(float(np.asarray(value).reshape(-1)[0]), 4)
            except Exception:
                pass

    # Keep the cutout next to the model so the result can be compared later.
    try:
        cutout.save(workdir / "in" / "cutout.png")
    except Exception:
        pass
    _progress(progress, 58, "Surface reconstructed")
    return mesh, meta
