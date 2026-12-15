"""Turn photographs and illustrations into printable relief plaques or lithophanes.

The mesh is built directly from a heightfield so it is watertight and preserves detail:

* rectangular plaques use a gridded top surface + bottom surface + perimeter walls;
* round plaques use a polar top/bottom surface + cylindrical rim.

Everything is generated in millimetres, ready for a slicer.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image, ImageFilter, ImageOps

from .. import depth as depth_model, inputs
from ..errors import UserError
from ..mesh_ops import clean_mesh

QUALITY_GRID = {"draft": 128, "standard": 200, "high": 272, "ultra": 352}
QUALITY_RINGS = {"draft": 64, "standard": 100, "high": 140, "ultra": 184}
QUALITY_SEGMENTS = {"draft": 128, "standard": 192, "high": 256, "ultra": 320}


def _positive_float(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(value)
    except Exception:
        return default
    if not math.isfinite(number):
        return default
    return max(low, min(high, number))


def tone_array(
    image_path: str | Path,
    size: tuple[int, int],
    source: str = "tone",
) -> tuple[np.ndarray, str]:
    """Height field for a relief: image brightness, or real depth when asked."""
    width, height = max(8, size[0]), max(8, size[1])
    if source == "depth" and depth_model.available():
        try:
            values = depth_model.depth_map(image_path, size=(max(32, width), max(32, height)))
            return values.astype(np.float32), "depth"
        except Exception:
            pass
    gray = inputs.grayscale_image(image_path)
    gray = gray.filter(ImageFilter.GaussianBlur(0.65))
    gray = gray.resize((width, height), Image.LANCZOS)
    tone = np.asarray(gray, dtype=np.float32) / 255.0
    return tone, "tone"


def _height_array(
    image_path: str | Path,
    width: int,
    height: int,
    mode: str,
    base: float,
    depth: float,
    invert: bool,
    frame: bool,
    source: str = "tone",
) -> np.ndarray:
    tone, _ = tone_array(image_path, (width, height), source)
    if invert:
        tone = 1.0 - tone
    if mode == "lithophane":
        height_map = base + depth * (1.0 - tone)
    else:
        height_map = base + depth * tone
    if frame:
        border_x = max(1, int(round(width * 0.025)))
        border_y = max(1, int(round(height * 0.025)))
        border_x = min(border_x, max(1, width // 6))
        border_y = min(border_y, max(1, height // 6))
        rim_height = max(base + depth * 1.05, 2.4)
        height_map[:border_y, :] = rim_height
        height_map[-border_y:, :] = rim_height
        height_map[:, :border_x] = rim_height
        height_map[:, -border_x:] = rim_height
    return height_map.astype(np.float32)


def _rect_mesh(height_map: np.ndarray, width_mm: float, height_mm: float) -> trimesh.Trimesh:
    ny, nx = height_map.shape
    xs = np.linspace(-width_mm / 2.0, width_mm / 2.0, nx, dtype=np.float64)
    ys = np.linspace(height_mm / 2.0, -height_mm / 2.0, ny, dtype=np.float64)
    x_grid, y_grid = np.meshgrid(xs, ys)
    top = np.column_stack(
        (x_grid.ravel(), y_grid.ravel(), height_map.ravel().astype(np.float64))
    )
    count = nx * ny
    bottom = top.copy()
    bottom[:, 2] = 0.0
    vertices = np.vstack((top, bottom))

    grid = np.arange(count, dtype=np.int64).reshape(ny, nx)
    a = grid[:-1, :-1].ravel()
    b = a + 1
    c = a + nx + 1
    d = a + nx
    top_faces = np.vstack(
        (
            np.column_stack((a, b, c)),
            np.column_stack((a, c, d)),
        )
    )
    bottom_faces = np.vstack(
        (
            np.column_stack((a + count, c + count, b + count)),
            np.column_stack((a + count, d + count, c + count)),
        )
    )
    faces = [top_faces, bottom_faces]

    def add_wall(top_a: np.ndarray, top_b: np.ndarray) -> None:
        left = top_a
        right = top_b
        faces.append(
            np.vstack(
                (
                    np.column_stack((left, right, right + count)),
                    np.column_stack((left, right + count, left + count)),
                )
            )
        )

    top_row = grid[0, :]
    right_col = grid[:, -1]
    bottom_row = grid[-1, :][::-1]
    left_col = grid[:, 0][::-1]
    add_wall(top_row[:-1], top_row[1:])
    add_wall(right_col[:-1], right_col[1:])
    add_wall(bottom_row[:-1], bottom_row[1:])
    add_wall(left_col[:-1], left_col[1:])

    mesh = trimesh.Trimesh(vertices=vertices, faces=np.vstack(faces), process=True, validate=True)
    mesh = clean_mesh(mesh, fill=True, fix=True, merge=True)
    if mesh.volume < 0:
        mesh.invert()
    return mesh


def _bilinear(array: np.ndarray, x: float, y: float) -> float:
    height, width = array.shape
    fx = float(np.clip(x, 0.0, width - 1.0001))
    fy = float(np.clip(y, 0.0, height - 1.0001))
    x0, y0 = int(math.floor(fx)), int(math.floor(fy))
    x1, y1 = min(x0 + 1, width - 1), min(y0 + 1, height - 1)
    tx, ty = fx - x0, fy - y0
    top = array[y0, x0] * (1 - tx) + array[y0, x1] * tx
    bottom = array[y1, x0] * (1 - tx) + array[y1, x1] * tx
    return float(top * (1 - ty) + bottom * ty)


def _circle_mesh(
    image_path: str | Path,
    diameter_mm: float,
    mode: str,
    base: float,
    depth: float,
    invert: bool,
    frame: bool,
    quality: str,
    source: str = "tone",
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    tone, used_source = tone_array(image_path, (720, 720), source)
    if invert:
        tone = 1.0 - tone
    radius = diameter_mm / 2.0
    rings = QUALITY_RINGS.get(quality, 100)
    segments = QUALITY_SEGMENTS.get(quality, 192)
    angles = np.linspace(0.0, math.tau, segments, endpoint=False)
    radii = np.linspace(radius / rings, radius, rings)

    def height_at(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        u = x / radius
        v = y / radius
        px = (u + 1.0) * 0.5 * (tone.shape[1] - 1)
        py = (1.0 - v) * 0.5 * (tone.shape[0] - 1)
        # Vectorized bilinear sampling.
        px0 = np.clip(np.floor(px).astype(np.int64), 0, tone.shape[1] - 2)
        py0 = np.clip(np.floor(py).astype(np.int64), 0, tone.shape[0] - 2)
        tx = np.clip(px - px0, 0.0, 1.0)
        ty = np.clip(py - py0, 0.0, 1.0)
        top = tone[py0, px0] * (1 - tx) + tone[py0, px0 + 1] * tx
        bottom = tone[py0 + 1, px0] * (1 - tx) + tone[py0 + 1, px0 + 1] * tx
        sample = top * (1 - ty) + bottom * ty
        if mode == "lithophane":
            heights = base + depth * (1.0 - sample)
        else:
            heights = base + depth * sample
        return heights.astype(np.float32)

    # Top vertices: one center plus rings of vertices.
    center_tone = float(tone[tone.shape[0] // 2, tone.shape[1] // 2])
    center_height = float(
        base + depth * ((1.0 - center_tone) if mode == "lithophane" else center_tone)
    )
    top_vertices = [(0.0, 0.0, center_height)]
    for ring_index, r in enumerate(radii, start=1):
        x = r * np.cos(angles)
        y = r * np.sin(angles)
        z = height_at(x, y)
        if frame and ring_index >= rings - 1:
            z = np.full_like(z, max(base + depth * 1.05, 2.4))
        top_vertices.extend(zip(x.tolist(), y.tolist(), z.tolist()))
    top_count = len(top_vertices)
    bottom_vertices = [(x, y, 0.0) for x, y, _ in top_vertices]
    vertices = np.asarray(top_vertices + bottom_vertices, dtype=np.float64)

    def top_index(ring: int, segment: int) -> int:
        if ring == 0:
            return 0
        return 1 + (ring - 1) * segments + (segment % segments)

    faces = []
    # center fan
    for segment in range(segments):
        faces.append((0, top_index(1, segment + 1), top_index(1, segment)))
    # ring quads
    for ring in range(1, rings):
        for segment in range(segments):
            a = top_index(ring, segment)
            b = top_index(ring, segment + 1)
            c = top_index(ring + 1, segment + 1)
            d = top_index(ring + 1, segment)
            faces.append((a, b, c))
            faces.append((a, c, d))
    # bottom faces (mirror, reversed)
    top_faces = np.asarray(faces, dtype=np.int64)
    bottom_offset = top_count
    faces_arr = [top_faces, top_faces[:, ::-1] + bottom_offset]
    # outer cylindrical wall
    wall = []
    for segment in range(segments):
        t0 = top_index(rings, segment)
        t1 = top_index(rings, segment + 1)
        wall.append((t0, t1, t1 + bottom_offset))
        wall.append((t0, t1 + bottom_offset, t0 + bottom_offset))
    faces_arr.append(np.asarray(wall, dtype=np.int64))
    mesh = trimesh.Trimesh(
        vertices=vertices, faces=np.vstack(faces_arr), process=True, validate=True
    )
    mesh = clean_mesh(mesh, fill=True, fix=True, merge=True)
    if mesh.volume < 0:
        mesh.invert()
    meta = {
        "shape": "circle",
        "diameter_mm": round(diameter_mm, 2),
        "rings": rings,
        "segments": segments,
    }
    return mesh, meta


def build_relief(
    image_path: str | Path,
    options: Optional[Dict[str, Any]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    options = options or {}
    image_path = Path(image_path)
    if not image_path.exists():
        raise UserError("The image input is missing.")
    mode = str(options.get("relief_mode") or "relief")
    if mode not in {"relief", "lithophane"}:
        mode = "relief"
    quality = str(options.get("quality") or "standard")
    quality = quality if quality in QUALITY_GRID else "standard"
    shape = str(options.get("shape") or "rect")
    if shape not in {"rect", "circle"}:
        shape = "rect"
    max_mm = _positive_float(options.get("max_mm"), 120.0, 10.0, 1000.0)
    depth = _positive_float(
        options.get("relief_depth"),
        2.8 if mode == "lithophane" else 4.0,
        0.4,
        20.0,
    )
    base = _positive_float(
        options.get("base_thickness"),
        1.0 if mode == "lithophane" else 2.4,
        0.4,
        20.0,
    )
    invert = bool(options.get("invert", False))
    frame = bool(options.get("frame", True))
    source = str(options.get("height_source") or "tone").lower()
    if source not in {"tone", "depth"}:
        source = "tone"
    if source == "depth" and not depth_model.available():
        source = "tone"

    if shape == "circle":
        mesh, meta = _circle_mesh(
            image_path,
            max_mm,
            mode,
            base,
            depth,
            invert,
            frame,
            quality,
            source,
        )
    else:
        image = inputs.open_image(image_path)
        width_px, height_px = image.size
        aspect = max(0.08, min(12.0, width_px / max(1, height_px)))
        resolution = QUALITY_GRID.get(quality, 200)
        if aspect >= 1.0:
            nx = resolution
            ny = max(24, int(round(resolution / aspect)))
            width_mm = max_mm
            height_mm = max_mm / aspect
        else:
            ny = resolution
            nx = max(24, int(round(resolution * aspect)))
            height_mm = max_mm
            width_mm = max_mm * aspect
        height_map = _height_array(
            image_path,
            nx,
            ny,
            mode,
            base,
            depth,
            invert,
            frame,
            source,
        )
        mesh = _rect_mesh(height_map, width_mm, height_mm)
        meta = {
            "shape": "rect",
            "pixels": [nx, ny],
            "width_mm": round(width_mm, 2),
            "height_mm": round(height_mm, 2),
        }
    meta.update(
        {
            "kind": mode,
            "base_thickness_mm": base,
            "relief_depth_mm": depth,
            "inverted": invert,
            "frame": frame,
            "quality": quality,
            "height_source": source,
            "source": image_path.name,
        }
    )
    if not mesh.is_watertight:
        # The heightfield should be closed; try one conservative repair pass.
        try:
            trimesh.repair.fill_holes(mesh)
            trimesh.repair.fix_normals(mesh)
        except Exception:
            pass
    return mesh, meta
