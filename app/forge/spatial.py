"""Spatial-photo exports: stereo pair, side-by-side, anaglyph, depth and MPO."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import numpy as np
import trimesh
from PIL import Image, ImageChops

from .render import render_stereo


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


def create_spatial_pack(
    mesh: trimesh.Trimesh,
    out_dir: str | Path,
    options: Optional[Dict[str, Any]] = None,
    progress: Optional[Callable[[int, str], None]] = None,
) -> List[Dict[str, Any]]:
    options = options or {}
    out_dir = Path(out_dir)
    spatial_dir = out_dir / "spatial"
    spatial_dir.mkdir(parents=True, exist_ok=True)
    width = max(320, min(int(options.get("spatial_width") or 900), 1600))
    separation = max(0.2, min(float(options.get("spatial_separation") or 3.5), 12.0)) / 100.0
    if progress:
        progress(10, "Rendering left and right eyes")
    result = render_stereo(
        mesh,
        width=width,
        height=width,
        separation=separation,
        yaw_deg=34.0,
        pitch_deg=16.0,
        fov_deg=32.0,
        supersample=1.7 if width > 1000 else 2.0,
        max_faces=46000,
        want_depth=True,
    )
    left: Image.Image = result["left"]
    right: Image.Image = result["right"]
    if progress:
        progress(72, "Packaging stereoscopic images")
    left_path = spatial_dir / "spatial_left.png"
    right_path = spatial_dir / "spatial_right.png"
    depth_path = spatial_dir / "spatial_depth.png"
    left.save(left_path, optimize=True)
    right.save(right_path, optimize=True)
    if result.get("depth") is not None:
        depth = result["depth"]
        if depth.mode not in {"L", "RGB", "RGBA"}:
            # Some camera angles produce a floating-point depth image; PNG
            # cannot be written in mode F.
            depth = depth.convert("L")
        depth.save(depth_path, optimize=True)
        result["depth"] = depth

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

    outputs: List[Dict[str, Any]] = [
        _entry(left_path, out_dir, "Spatial left eye · PNG", "image", "image/png"),
        _entry(right_path, out_dir, "Spatial right eye · PNG", "image", "image/png"),
        _entry(sbs_path, out_dir, "Side-by-side stereo · JPG", "image", "image/jpeg"),
        _entry(cross_path, out_dir, "Cross-eye stereo · JPG", "image", "image/jpeg"),
        _entry(anaglyph_path, out_dir, "Red/cyan anaglyph · PNG", "image", "image/png"),
    ]
    if result.get("depth") is not None:
        outputs.append(_entry(depth_path, out_dir, "Depth map · PNG", "image", "image/png"))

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
        outputs.append(_entry(mpo_path, out_dir, "Stereo photo · MPO", "image", "image/mpo"))
    except Exception:
        mpo_path.unlink(missing_ok=True)

    manifest = {
        "format": "3DAI spatial stereo pack",
        "width": left.width,
        "height": left.height,
        "separation_fraction": separation,
        "views": ["left", "right"],
        "description": (
            "Stereo pair rendered from the 3D model. Use the side-by-side image in a "
            "stereoscope/VR photo viewer, or the MPO in a stereo-photo app. The depth map "
            "is 8-bit, near = white."
        ),
        "files": [item["name"] for item in outputs],
        "renderer": "3DAI software rasterizer",
    }
    manifest_path = spatial_dir / "spatial_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    outputs.append(_entry(manifest_path, out_dir, "Spatial metadata · JSON", "data", "application/json"))
    if progress:
        progress(100, "Spatial pack ready")
    return outputs
