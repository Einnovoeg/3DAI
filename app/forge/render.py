"""A small software triangle rasterizer used for previews and spatial photos.

No OpenGL context is needed, which makes headless rendering reliable on every platform.
Output is a clay-shaded stereoscopic pair plus a depth map.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import trimesh
from PIL import Image, ImageFilter

from .mesh_ops import reduce_for_render


def _unit(vector: np.ndarray) -> np.ndarray:
    length = float(np.linalg.norm(vector))
    if length < 1e-9:
        return np.array([0.0, 0.0, 1.0])
    return vector / length


def _background(width: int, height: int) -> np.ndarray:
    y, x = np.mgrid[0:height, 0:width].astype(np.float32)
    xn = (x / max(width - 1, 1)) * 2.0 - 1.0
    yn = (y / max(height - 1, 1)) * 2.0 - 1.0
    radius = np.sqrt(xn * xn + (yn * 0.85) ** 2)
    glow = np.clip(1.0 - radius * 0.85, 0.0, 1.0) ** 2
    top = np.array([0.075, 0.082, 0.105], dtype=np.float32)
    bottom = np.array([0.125, 0.13, 0.16], dtype=np.float32)
    vertical = (yn + 1.0) * 0.5
    base = top[None, None, :] * (1.0 - vertical[..., None]) + bottom[None, None, :] * vertical[..., None]
    warm = np.array([0.20, 0.16, 0.12], dtype=np.float32)
    background = base + glow[..., None] * warm[None, None, :]
    vignette = np.clip(1.0 - 0.32 * (xn * xn + yn * yn), 0.55, 1.0)
    return np.clip(background * vignette[..., None], 0.0, 1.0)


def _shade(
    normal_x: np.ndarray,
    normal_y: np.ndarray,
    normal_z: np.ndarray,
    eye: np.ndarray,
    target: np.ndarray,
) -> np.ndarray:
    key = _unit(np.array([-0.45, -0.6, 0.72], dtype=np.float32))
    fill = _unit(np.array([0.75, -0.25, 0.15], dtype=np.float32))
    rim_direction = _unit(np.array([0.2, 0.8, 0.35], dtype=np.float32))
    view = _unit((target - eye).astype(np.float32))
    lambert = np.clip(normal_x * key[0] + normal_y * key[1] + normal_z * key[2], 0.0, 1.0)
    fill_term = np.clip(
        normal_x * fill[0] + normal_y * fill[1] + normal_z * fill[2], 0.0, 1.0
    )
    rim_term = np.clip(
        normal_x * rim_direction[0] + normal_y * rim_direction[1] + normal_z * rim_direction[2],
        0.0,
        1.0,
    )
    facing = np.clip(normal_x * view[0] + normal_y * view[1] + normal_z * view[2], 0.0, 1.0)
    fresnel = np.power(1.0 - facing, 3.0)
    base = np.array([0.78, 0.72, 0.64], dtype=np.float32)
    warm = np.array([1.0, 0.74, 0.5], dtype=np.float32)
    cool = np.array([0.55, 0.74, 0.9], dtype=np.float32)
    color = (
        base[None, :] * (0.24 + 0.74 * lambert)[:, None]
        + warm[None, :] * (0.18 * fill_term)[:, None]
        + cool[None, :] * (0.13 * rim_term + 0.22 * fresnel)[:, None]
    )
    return np.clip(color, 0.0, 1.0)


def _render_eye(
    vertices: np.ndarray,
    normals: np.ndarray,
    faces: np.ndarray,
    eye: np.ndarray,
    target: np.ndarray,
    right: np.ndarray,
    up: np.ndarray,
    forward: np.ndarray,
    width: int,
    height: int,
    fov_deg: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    relative = vertices - eye[None, :]
    # Explicit dot products avoid a NumPy BLAS warning for some meshes.
    camera_x = relative[:, 0] * right[0] + relative[:, 1] * right[1] + relative[:, 2] * right[2]
    camera_y = relative[:, 0] * up[0] + relative[:, 1] * up[1] + relative[:, 2] * up[2]
    camera_z = relative[:, 0] * forward[0] + relative[:, 1] * forward[1] + relative[:, 2] * forward[2]
    focal = (0.5 * height) / math.tan(math.radians(fov_deg) * 0.5)
    with np.errstate(divide="ignore", invalid="ignore"):
        screen_x = width * 0.5 + focal * camera_x / camera_z
        screen_y = height * 0.5 - focal * camera_y / camera_z
    screen_x = np.nan_to_num(screen_x, nan=-1e6, posinf=1e6, neginf=-1e6).astype(np.float32)
    screen_y = np.nan_to_num(screen_y, nan=-1e6, posinf=1e6, neginf=-1e6).astype(np.float32)
    depth = camera_z.astype(np.float32)

    zbuffer = np.full((height, width), np.inf, dtype=np.float32)
    color = np.zeros((height, width, 3), dtype=np.float32)
    face_normals = np.cross(
        vertices[faces[:, 1]] - vertices[faces[:, 0]],
        vertices[faces[:, 2]] - vertices[faces[:, 0]],
    )
    valid_faces = np.where(
        (depth[faces[:, 0]] > 1e-5)
        & (depth[faces[:, 1]] > 1e-5)
        & (depth[faces[:, 2]] > 1e-5)
    )[0]
    if len(valid_faces) == 0:
        return color, np.zeros((height, width), dtype=bool), np.zeros((height, width), dtype=np.float32)

    # Local bindings for speed.
    sx, sy, sz = screen_x, screen_y, depth
    nx_all, ny_all, nz_all = normals[:, 0], normals[:, 1], normals[:, 2]
    for face_index in valid_faces:
        i0, i1, i2 = faces[face_index]
        x0, y0, z0 = sx[i0], sy[i0], sz[i0]
        x1, y1, z1 = sx[i1], sy[i1], sz[i1]
        x2, y2, z2 = sx[i2], sy[i2], sz[i2]
        min_x = max(0, int(math.floor(min(x0, x1, x2))))
        max_x = min(width - 1, int(math.ceil(max(x0, x1, x2))))
        min_y = max(0, int(math.floor(min(y0, y1, y2))))
        max_y = min(height - 1, int(math.ceil(max(y0, y1, y2))))
        if max_x < min_x or max_y < min_y:
            continue
        denominator = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(float(denominator)) < 1e-9:
            continue
        xs = np.arange(min_x, max_x + 1, dtype=np.float32) + 0.5
        ys = np.arange(min_y, max_y + 1, dtype=np.float32) + 0.5
        grid_x, grid_y = np.meshgrid(xs, ys)
        w0 = ((y1 - y2) * (grid_x - x2) + (x2 - x1) * (grid_y - y2)) / denominator
        w1 = ((y2 - y0) * (grid_x - x2) + (x0 - x2) * (grid_y - y2)) / denominator
        w2 = 1.0 - w0 - w1
        if denominator < 0:
            w0, w1, w2 = -w0, -w1, -w2
        inside = (w0 >= -0.0001) & (w1 >= -0.0001) & (w2 >= -0.0001)
        if not inside.any():
            continue
        # Perspective-correct interpolation.
        inverse_z = w0 / z0 + w1 / z1 + w2 / z2
        with np.errstate(divide="ignore", invalid="ignore"):
            pixel_z = 1.0 / inverse_z
        mask = inside & np.isfinite(pixel_z) & (pixel_z > 0.0)
        if not mask.any():
            continue
        local_z = zbuffer[min_y : max_y + 1, min_x : max_x + 1]
        mask &= pixel_z < local_z
        if not mask.any():
            continue
        p0 = (w0 * pixel_z / z0)[mask]
        p1 = (w1 * pixel_z / z1)[mask]
        p2 = (w2 * pixel_z / z2)[mask]
        normal_x = p0 * nx_all[i0] + p1 * nx_all[i1] + p2 * nx_all[i2]
        normal_y = p0 * ny_all[i0] + p1 * ny_all[i1] + p2 * ny_all[i2]
        normal_z = p0 * nz_all[i0] + p1 * nz_all[i1] + p2 * nz_all[i2]
        length = np.sqrt(normal_x * normal_x + normal_y * normal_y + normal_z * normal_z)
        length = np.maximum(length, 1e-6)
        normal_x /= length
        normal_y /= length
        normal_z /= length
        # Orient normals toward the camera so backfaces stay readable.
        centroid = (vertices[i0] + vertices[i1] + vertices[i2]) / 3.0
        face_normal = face_normals[face_index]
        if float(np.dot(face_normal, eye - centroid)) < 0:
            normal_x, normal_y, normal_z = -normal_x, -normal_y, -normal_z
            face_normal = -face_normal
        if float(np.dot(face_normal, face_normal)) < 1e-12:
            continue
        shading = _shade(normal_x, normal_y, normal_z, eye, target)
        local_color = color[min_y : max_y + 1, min_x : max_x + 1]
        local_z[mask] = pixel_z[mask]
        local_color[mask] = shading
    return color, zbuffer < np.inf, zbuffer


def render_stereo(
    mesh: trimesh.Trimesh,
    width: int = 768,
    height: int = 768,
    separation: float = 0.035,
    yaw_deg: float = 34.0,
    pitch_deg: float = 17.0,
    fov_deg: float = 32.0,
    supersample: float = 2.0,
    max_faces: int = 38000,
    want_depth: bool = True,
) -> Dict[str, Any]:
    """Render left/right views of the mesh. Separation is a fraction of object width."""
    width = max(160, min(int(width), 1800))
    height = max(160, min(int(height), 1800))
    work = reduce_for_render(mesh, max_faces)
    vertices = np.asarray(work.vertices, dtype=np.float32)
    faces = np.asarray(work.faces, dtype=np.int32)
    normals = np.asarray(work.vertex_normals, dtype=np.float32)
    if len(vertices) == 0 or len(faces) == 0:
        raise ValueError("Cannot render an empty mesh.")
    bounds = work.bounds
    center = ((bounds[0] + bounds[1]) * 0.5).astype(np.float32)
    extent = bounds[1] - bounds[0]
    radius = max(float(np.max(extent)) * 0.5, 1e-6)
    yaw = math.radians(max(-180.0, min(180.0, yaw_deg)))
    pitch = math.radians(max(-78.0, min(78.0, pitch_deg)))
    direction = np.array(
        [
            math.sin(yaw) * math.cos(pitch),
            -math.cos(yaw) * math.cos(pitch),
            math.sin(pitch),
        ],
        dtype=np.float32,
    )
    distance = radius / math.tan(math.radians(fov_deg) * 0.5) * 1.45
    base_eye = center + direction * distance
    forward = _unit(center - base_eye).astype(np.float32)
    up_reference = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    right = _unit(np.cross(forward, up_reference)).astype(np.float32)
    up = np.cross(right, forward).astype(np.float32)
    render_w = max(100, int(round(width * supersample)))
    render_h = max(100, int(round(height * supersample)))
    eye_offset = right * (float(separation) * radius * 2.0)
    eyes = [base_eye - eye_offset * 0.5, base_eye + eye_offset * 0.5]
    background = _background(render_w, render_h)

    rendered = []
    depth_arrays = []
    raw_depth_arrays = []
    for eye in eyes:
        color, mask, depth = _render_eye(
            vertices,
            normals,
            faces,
            eye,
            center,
            right,
            up,
            forward,
            render_w,
            render_h,
            fov_deg,
        )
        composite = background * (1.0 - mask[..., None]) + color * mask[..., None]
        image = Image.fromarray((np.clip(composite, 0, 1) * 255).astype(np.uint8))
        image = image.resize((width, height), Image.LANCZOS)
        rendered.append(image)
        if want_depth:
            depth_array = np.zeros((render_h, render_w), dtype=np.float32)
            object_depth = depth[mask]
            if len(object_depth):
                near = float(object_depth.min())
                far = float(object_depth.max())
                span = max(far - near, 1e-6)
                normalized = 1.0 - np.clip((depth - near) / span, 0.0, 1.0)
                normalized[~mask] = 0.0
                depth_array = (normalized * 255.0).astype(np.uint8)
            depth_image = Image.fromarray(depth_array).resize((width, height), Image.LANCZOS)
            depth_arrays.append(depth_image)
            raw = np.where(mask & np.isfinite(depth), depth, 0.0).astype(np.float32)
            raw_depth_arrays.append(raw)
    if separation == 0:
        rendered[1] = rendered[0].copy()
        if depth_arrays:
            depth_arrays[1] = depth_arrays[0].copy()
        if raw_depth_arrays:
            raw_depth_arrays[1] = raw_depth_arrays[0].copy()
    return {
        "left": rendered[0],
        "right": rendered[1],
        "depth": depth_arrays[0] if depth_arrays else None,
        # Camera-space Z depth of the left eye in mesh units (millimetres for jobs); 0 = background.
        "raw_depth": raw_depth_arrays[0] if raw_depth_arrays else None,
        "faces_rendered": int(len(faces)),
        "width": width,
        "height": height,
        "separation": separation,
    }


def render_thumbnail(
    mesh: trimesh.Trimesh,
    path: str | Path,
    width: int = 448,
) -> bool:
    try:
        result = render_stereo(
            mesh,
            width=width,
            height=width,
            separation=0.0,
            yaw_deg=36.0,
            pitch_deg=19.0,
            supersample=1.8,
            max_faces=14000,
            want_depth=False,
        )
        image = result["left"].convert("RGB").filter(ImageFilter.SMOOTH)
        image.save(path, quality=90)
        return True
    except Exception:
        return False
