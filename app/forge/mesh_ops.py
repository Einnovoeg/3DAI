"""Mesh import, repair, geometry operations and print analysis."""
from __future__ import annotations

import math
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import trimesh
from scipy import sparse
from scipy.sparse import diags

from .util import find_blender, print_from_interchange, probe_blender, run_process

BLENDER_SUPPORTED_INPUT = {".fbx", ".blend", ".usdz", ".usd", ".usda", ".usdc", ".dae"}
# Files written by glTF/Blender/USD tools use metres and Y-up. Print files keep
# millimetres and Z-up.
INTERCHANGE_EXTENSIONS = {".glb", ".gltf", *BLENDER_SUPPORTED_INPUT}
BLENDER_SCRIPT = r"""
import bpy, os, sys, traceback
argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
sext = os.path.splitext(src)[1].lower()
dext = os.path.splitext(dst)[1].lower()

def imp(path, ext):
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".blend":
        bpy.ops.wm.open_mainfile(filepath=path)
    elif ext in (".usd", ".usda", ".usdc", ".usdz"):
        bpy.ops.wm.usd_import(filepath=path)
    elif ext == ".obj":
        if hasattr(bpy.ops.wm, "obj_import"):
            bpy.ops.wm.obj_import(filepath=path)
        else:
            bpy.ops.import_scene.obj(filepath=path)
    elif ext == ".stl":
        if hasattr(bpy.ops.wm, "stl_import"):
            bpy.ops.wm.stl_import(filepath=path)
        else:
            bpy.ops.import_mesh.stl(filepath=path)
    elif ext == ".ply":
        if hasattr(bpy.ops.wm, "ply_import"):
            bpy.ops.wm.ply_import(filepath=path)
        else:
            bpy.ops.import_mesh.ply(filepath=path)
    elif ext == ".dae":
        bpy.ops.wm.collada_import(filepath=path)
    else:
        raise RuntimeError("Unsupported source format: " + ext)

try:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    imp(src, sext)
    if dext == ".blend":
        bpy.ops.wm.save_as_mainfile(filepath=dst)
    elif dext == ".fbx":
        bpy.ops.export_scene.fbx(filepath=dst, use_selection=False)
    elif dext == ".dae":
        bpy.ops.wm.collada_export(filepath=dst)
    elif dext == ".usdc":
        bpy.ops.wm.usd_export(filepath=dst, export_materials=True)
    elif dext in (".glb", ".gltf"):
        bpy.ops.export_scene.gltf(
            filepath=dst,
            export_format="GLB" if dext == ".glb" else "GLTF_SEPARATE",
        )
    else:
        raise RuntimeError("Unsupported destination format: " + dext)
except Exception:
    traceback.print_exc()
    sys.exit(1)
"""


class MeshError(RuntimeError):
    pass


def _as_mesh(obj: Any) -> trimesh.Trimesh:
    if isinstance(obj, trimesh.Trimesh):
        return obj
    if isinstance(obj, trimesh.Scene):
        if not obj.geometry:
            raise MeshError("The file contains no 3D geometry.")
        dumped = obj.dump(concatenate=True)
        if isinstance(dumped, trimesh.Trimesh):
            return dumped
        if isinstance(dumped, (list, tuple)):
            items = [item for item in dumped if isinstance(item, trimesh.Trimesh)]
            if items:
                return trimesh.util.concatenate(items)
    if isinstance(obj, (list, tuple)):
        items = [item for item in obj if isinstance(item, trimesh.Trimesh)]
        if items:
            return trimesh.util.concatenate(items)
    raise MeshError("Could not read a triangle mesh from this file.")


def blender_convert(src: Path, dst: Path, timeout: int = 240) -> Path:
    blender = find_blender()
    if not blender:
        raise MeshError(
            "Blender was not found. Install Blender (or set FORGE_BLENDER) to use FBX, "
            "BLEND, DAE and USDC files."
        )
    ready, reason = probe_blender(blender)
    if not ready:
        raise MeshError(reason)
    dst.parent.mkdir(parents=True, exist_ok=True)
    script_dir = Path(tempfile.mkdtemp(prefix="forge-blender-"))
    script = script_dir / "convert.py"
    script.write_text(BLENDER_SCRIPT, encoding="utf-8")
    try:
        proc = run_process(
            [
                blender,
                "--background",
                "--factory-startup",
                "--python-exit-code",
                "1",
                "--python",
                str(script),
                "--",
                str(src),
                str(dst),
            ],
            timeout=timeout,
        )
    except Exception as exc:
        raise MeshError(f"Blender conversion failed: {exc}") from exc
    finally:
        shutil.rmtree(script_dir, ignore_errors=True)
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size == 0:
        tail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip().splitlines()
        detail = "\n".join(tail[-8:]) or "unknown error"
        raise MeshError(f"Blender could not convert {src.name}:\n{detail}")
    return dst


def _xml_local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1]


def _load_amf(path: Path) -> trimesh.Trimesh:
    """Parse AMF vertices/triangles (our own writer and common ASTM AMF files)."""
    from xml.etree import ElementTree as ET

    try:
        root = ET.parse(path).getroot()
    except Exception as exc:
        raise MeshError(f"Could not read {path.name}: {exc}") from exc
    unit = str(root.attrib.get("unit") or "millimeter").lower()
    scale = {
        "micron": 0.001,
        "millimeter": 1.0,
        "centimeter": 10.0,
        "inch": 25.4,
        "feet": 304.8,
        "foot": 304.8,
        "meter": 1000.0,
    }.get(unit, 1.0)
    coordinates: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    vertex_elements = [
        element for element in root.iter() if _xml_local(str(element.tag)) == "vertex"
    ]
    for vertex in vertex_elements:
        coord = next(
            (child for child in vertex if _xml_local(str(child.tag)) == "coordinates"),
            None,
        )
        if coord is None:
            continue
        values = {}
        for child in coord:
            values[_xml_local(str(child.tag)).lower()] = (child.text or "0").strip()
        try:
            coordinates.append(
                (
                    float(values.get("x", 0.0)) * scale,
                    float(values.get("y", 0.0)) * scale,
                    float(values.get("z", 0.0)) * scale,
                )
            )
        except ValueError as exc:
            raise MeshError(f"Invalid AMF coordinate in {path.name}.") from exc
    for triangle in root.iter():
        if _xml_local(str(triangle.tag)) != "triangle":
            continue
        values = {
            _xml_local(str(child.tag)).lower(): (child.text or "").strip()
            for child in triangle
        }
        try:
            v1, v2, v3 = int(values["v1"]), int(values["v2"]), int(values["v3"])
        except Exception as exc:
            raise MeshError(f"Invalid AMF triangle in {path.name}.") from exc
        if min(v1, v2, v3) >= 0 and max(v1, v2, v3) < len(coordinates):
            triangles.append((v1, v2, v3))
    if not coordinates or not triangles:
        raise MeshError("The AMF file contains no usable triangles.")
    return trimesh.Trimesh(
        vertices=np.asarray(coordinates, dtype=np.float64),
        faces=np.asarray(triangles, dtype=np.int64),
        process=True,
        validate=True,
    )


def _load_x3d(path: Path) -> trimesh.Trimesh:
    """Parse common X3D IndexedFaceSet meshes (Y-up metres) into print space."""
    from xml.etree import ElementTree as ET

    try:
        root = ET.parse(path).getroot()
    except Exception as exc:
        raise MeshError(f"Could not read {path.name}: {exc}") from exc
    vertices: list[list[float]] = []
    faces: list[tuple[int, int, int]] = []
    for element in root.iter():
        if _xml_local(str(element.tag)) != "IndexedFaceSet":
            continue
        index_text = element.attrib.get("coordIndex", "")
        if not index_text:
            continue
        point_text = ""
        for child in element:
            if _xml_local(str(child.tag)) == "Coordinate":
                point_text = child.attrib.get("point", "")
                break
        if not point_text:
            continue
        try:
            flat = [float(value) for value in point_text.replace(",", " ").split()]
            local_vertices = [flat[i : i + 3] for i in range(0, len(flat) - 2, 3)]
            if min(len(v) for v in local_vertices) < 3:
                continue
        except Exception:
            continue
        local_faces: list[tuple[int, int, int]] = []
        polygon: list[int] = []
        for token in index_text.replace(",", " ").split():
            try:
                index = int(token)
            except ValueError:
                continue
            if index < 0:
                if len(polygon) >= 3:
                    for i in range(1, len(polygon) - 1):
                        local_faces.append((polygon[0], polygon[i], polygon[i + 1]))
                polygon = []
            elif index < len(local_vertices):
                polygon.append(index)
        if len(polygon) >= 3:
            for i in range(1, len(polygon) - 1):
                local_faces.append((polygon[0], polygon[i], polygon[i + 1]))
        if not local_faces:
            continue
        offset = len(vertices)
        vertices.extend(local_vertices)
        faces.extend((a + offset, b + offset, c + offset) for a, b, c in local_faces)
    if not vertices or not faces:
        raise MeshError(
            "The X3D file contains no IndexedFaceSet with a Coordinate. "
            "Convert it to GLB or STL with a 3D tool first."
        )
    points = np.asarray(vertices, dtype=np.float64)
    normals = np.zeros_like(points)
    converted, _ = print_from_interchange(points, normals)
    return trimesh.Trimesh(
        vertices=converted,
        faces=np.asarray(faces, dtype=np.int64),
        process=True,
        validate=True,
    )


def load_mesh(path: str | Path, workdir: Optional[Path] = None) -> trimesh.Trimesh:
    """Load nearly any common mesh format, using Blender when needed."""
    path = Path(path)
    if not path.exists():
        raise MeshError(f"Input file not found: {path.name}")
    ext = path.suffix.lower()
    source = path
    temp_dir = None
    try:
        if ext == ".amf":
            mesh = _load_amf(path)
        elif ext == ".x3d":
            mesh = _load_x3d(path)
        else:
            if ext in BLENDER_SUPPORTED_INPUT:
                if not find_blender():
                    raise MeshError(
                        f"{ext.upper()} import needs Blender. Install Blender or convert the "
                        "file to GLB/STL/OBJ first."
                    )
                temp_dir = tempfile.TemporaryDirectory(prefix="forge-import-")
                converted = Path(temp_dir.name) / (path.stem + ".glb")
                blender_convert(path, converted)
                source = converted
            try:
                loaded = trimesh.load(str(source), force="scene")
            except Exception as exc:
                raise MeshError(f"Could not read {path.name}: {exc}") from exc
            mesh = _as_mesh(loaded)
            if ext in INTERCHANGE_EXTENSIONS:
                source_vertices = np.asarray(mesh.vertices, dtype=np.float64)
                source_normals = np.asarray(mesh.vertex_normals, dtype=np.float64)
                converted_vertices, _ = print_from_interchange(source_vertices, source_normals)
                visual_kwargs = {}
                source_visual = getattr(mesh, "visual", None)
                try:
                    if (
                        source_visual is not None
                        and getattr(source_visual, "uv", None) is not None
                        and len(source_visual.uv) == len(mesh.vertices)
                    ):
                        visual_kwargs["visual"] = source_visual
                except Exception:
                    visual_kwargs = {}
                mesh = trimesh.Trimesh(
                    vertices=converted_vertices,
                    faces=np.asarray(mesh.faces, dtype=np.int64),
                    process=False,
                    **visual_kwargs,
                )
    finally:
        if temp_dir is not None:
            temp_dir.cleanup()

    source_visual = getattr(mesh, "visual", None)
    original_vertex_count = len(mesh.vertices)
    visual_for_clean = None
    try:
        if (
            source_visual is not None
            and getattr(source_visual, "uv", None) is not None
            and len(source_visual.uv) == original_vertex_count
        ):
            visual_for_clean = source_visual
    except Exception:
        visual_for_clean = None
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if len(vertices) == 0 or len(faces) == 0:
        raise MeshError("The file contains an empty mesh.")
    good_vertices = np.isfinite(vertices).all(axis=1)
    if not good_vertices.all():
        remap = -np.ones(len(vertices), dtype=np.int64)
        remap[good_vertices] = np.arange(good_vertices.sum())
        faces = remap[faces]
        faces = faces[(faces >= 0).all(axis=1)]
        vertices = vertices[good_vertices]
    if visual_for_clean is not None and bool(good_vertices.all()):
        try:
            clean = trimesh.Trimesh(
                vertices=vertices,
                faces=faces,
                visual=visual_for_clean,
                process=True,
                validate=True,
            )
            visual = getattr(clean, "visual", None)
            if (
                visual is None
                or getattr(visual, "uv", None) is None
                or len(visual.uv) != len(clean.vertices)
            ):
                clean = trimesh.Trimesh(vertices=vertices, faces=faces, process=True, validate=True)
        except Exception:
            clean = trimesh.Trimesh(vertices=vertices, faces=faces, process=True, validate=True)
    else:
        clean = trimesh.Trimesh(vertices=vertices, faces=faces, process=True, validate=True)
    if len(clean.faces) == 0:
        raise MeshError("The mesh has no usable triangles.")
    return clean


def _drop_degenerate(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if len(faces) == 0:
        return mesh
    repeated = (
        (faces[:, 0] == faces[:, 1])
        | (faces[:, 1] == faces[:, 2])
        | (faces[:, 2] == faces[:, 0])
    )
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    triangles = verts[faces]
    areas = 0.5 * np.linalg.norm(
        np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]), axis=1
    )
    keep = (~repeated) & (areas > 1e-12)
    if not keep.all():
        result = trimesh.Trimesh(vertices=verts, faces=faces[keep], process=False)
        try:
            result.remove_unreferenced_vertices()
        except Exception:
            pass
        return result
    return mesh


def clean_mesh(
    mesh: trimesh.Trimesh,
    fill: bool = True,
    fix: bool = True,
    merge: bool = True,
    remove_small: bool = False,
) -> trimesh.Trimesh:
    mesh = _drop_degenerate(mesh)
    if merge:
        try:
            mesh.merge_vertices()
        except Exception:
            pass
    if fix:
        try:
            mesh.fix_normals()
        except Exception:
            try:
                trimesh.repair.fix_normals(mesh)
            except Exception:
                pass
    if fill:
        try:
            trimesh.repair.fill_holes(mesh)
        except Exception:
            pass
    if remove_small and not mesh.is_empty:
        try:
            components = mesh.split(only_watertight=False)
            if len(components) > 1:
                areas = [float(c.area) for c in components]
                biggest = max(areas)
                keep = [c for c, area in zip(components, areas) if area >= biggest * 0.05]
                mesh = trimesh.util.concatenate(keep)
        except Exception:
            pass
    try:
        if not mesh.is_winding_consistent:
            trimesh.repair.fix_winding(mesh)
    except Exception:
        pass
    return mesh


def make_watertight(mesh: trimesh.Trimesh, resolution: int = 170) -> trimesh.Trimesh:
    """Voxel solidification. Best-effort; raises MeshError if unsupported."""
    extents = mesh.extents
    largest = float(max(extents)) if len(extents) else 0.0
    if largest <= 0:
        raise MeshError("Cannot solidify an empty mesh.")
    resolution = max(48, min(int(resolution), 280))
    pitch = largest / resolution
    try:
        vox = mesh.voxelized(pitch=pitch)
        vox = vox.fill()
        result = vox.marching_cubes
        if result is None or len(result.faces) == 0:
            raise MeshError("Voxel remesh returned no surface.")
        result = clean_mesh(result, fill=True, fix=True, merge=True)
        # Preserve the original center and footprint as closely as possible.
        result.apply_translation(mesh.bounds.mean(axis=0) - result.bounds.mean(axis=0))
        if result.volume < 0:
            result.invert()
        return result
    except MeshError:
        raise
    except Exception as exc:
        raise MeshError(
            "Voxel solidification failed for this mesh. Try decimating or repairing it first."
        ) from exc


def _cluster_decimate(mesh: trimesh.Trimesh, target_faces: int) -> trimesh.Trimesh:
    """Fallback vertex-clustering decimation, used when quadric decimation is absent."""
    target_faces = max(64, int(target_faces))
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    extents = np.maximum(mesh.extents, 1e-9)
    current = mesh
    best = mesh
    # Iterate a few grid resolutions to land near the requested triangle count.
    cells = max(8, int(round(math.sqrt(target_faces / 2.0))))
    for factor in (1.0, 0.7, 1.4, 0.5, 2.0):
        n = max(6, int(round(cells * factor)))
        normalized = (verts - mesh.bounds[0]) / extents
        grid = np.clip((normalized * (n - 1)).astype(np.int64), 0, n - 1)
        keys = grid[:, 0] * n * n + grid[:, 1] * n + grid[:, 2]
        _, inverse = np.unique(keys, return_inverse=True)
        count = inverse.max() + 1 if len(inverse) else 0
        if count < 4:
            continue
        sums = np.zeros((count, 3), dtype=np.float64)
        np.add.at(sums, inverse, verts)
        counts = np.bincount(inverse).astype(np.float64)[:, None]
        new_vertices = sums / np.maximum(counts, 1)
        new_faces = inverse[faces]
        valid = (
            (new_faces[:, 0] != new_faces[:, 1])
            & (new_faces[:, 1] != new_faces[:, 2])
            & (new_faces[:, 2] != new_faces[:, 0])
        )
        new_faces = new_faces[valid]
        # Remove duplicate triangles (order-independent).
        if len(new_faces):
            sorted_faces = np.sort(new_faces, axis=1)
            _, unique_idx = np.unique(sorted_faces, axis=0, return_index=True)
            new_faces = new_faces[np.sort(unique_idx)]
        if len(new_faces) == 0:
            continue
        current = trimesh.Trimesh(vertices=new_vertices, faces=new_faces, process=False)
        current = clean_mesh(current, fill=False, fix=True, merge=False)
        if abs(len(current.faces) - target_faces) < abs(len(best.faces) - target_faces):
            best = current
        if len(current.faces) <= target_faces * 1.15:
            break
    return best


def decimate_mesh(mesh: trimesh.Trimesh, target_faces: int) -> trimesh.Trimesh:
    target_faces = max(12, int(target_faces))
    if len(mesh.faces) <= target_faces:
        return mesh
    try:
        result = mesh.simplify_quadric_decimation(face_count=target_faces)
        if result is not None and len(result.faces) > 0:
            return clean_mesh(result, fill=False, fix=True)
    except Exception:
        pass
    return _cluster_decimate(mesh, target_faces)


def smooth_mesh(mesh: trimesh.Trimesh, iterations: int = 4) -> trimesh.Trimesh:
    iterations = max(0, min(int(iterations), 30))
    if iterations == 0:
        return mesh
    verts = np.asarray(mesh.vertices, dtype=np.float64).copy()
    faces = np.asarray(mesh.faces, dtype=np.int64)
    n = len(verts)
    if n == 0:
        return mesh
    edges = np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    sorted_edges = np.sort(edges, axis=1)
    unique_edges, edge_counts = np.unique(sorted_edges, axis=0, return_counts=True)
    boundary = np.unique(unique_edges[edge_counts == 1])
    rows = np.concatenate((unique_edges[:, 0], unique_edges[:, 1]))
    cols = np.concatenate((unique_edges[:, 1], unique_edges[:, 0]))
    data = np.ones(len(rows), dtype=np.float64)
    adjacency = sparse.coo_matrix((data, (rows, cols)), shape=(n, n)).tocsr()
    degree = np.asarray(adjacency.sum(axis=1)).ravel()
    degree[degree == 0] = 1.0
    normalized = diags(1.0 / degree).dot(adjacency)
    boundary_mask = np.zeros(n, dtype=bool)
    if len(boundary):
        boundary_mask[boundary] = True
    for index in range(iterations):
        average = normalized.dot(verts)
        lam = 0.5 if index % 2 == 0 else -0.53
        verts += lam * (average - verts)
        if boundary_mask.any():
            verts[boundary_mask] = np.asarray(mesh.vertices, dtype=np.float64)[boundary_mask]
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def _place_on_plate(
    mesh: trimesh.Trimesh, center_xy: bool = True, sit_on_plate: bool = True
) -> trimesh.Trimesh:
    if center_xy or sit_on_plate:
        low, high = mesh.bounds
        offset = np.array(
            [
                -(low[0] + high[0]) / 2.0 if center_xy else 0.0,
                -(low[1] + high[1]) / 2.0 if center_xy else 0.0,
                -low[2] if sit_on_plate else 0.0,
            ]
        )
        mesh.apply_translation(offset)
    return mesh


def transform_with_factor(
    mesh: trimesh.Trimesh,
    factor: float,
    center_xy: bool = True,
    sit_on_plate: bool = True,
) -> trimesh.Trimesh:
    """Scale a copy by an exact factor and put it on the build plate.

    Used to keep a textured source mesh aligned with the sealed print mesh.
    """
    result = mesh.copy()
    if factor and abs(float(factor) - 1.0) > 1e-12:
        result.apply_scale(float(factor))
    _place_on_plate(result, center_xy=center_xy, sit_on_plate=sit_on_plate)
    return result


def transform_for_print(
    mesh: trimesh.Trimesh,
    max_mm: Optional[float] = None,
    center_xy: bool = True,
    sit_on_plate: bool = True,
) -> tuple[trimesh.Trimesh, float]:
    result = mesh.copy()
    factor = 1.0
    if max_mm and float(max_mm) > 0 and max(result.extents) > 0:
        factor = float(max_mm) / float(max(result.extents))
        result.apply_scale(factor)
    _place_on_plate(result, center_xy=center_xy, sit_on_plate=sit_on_plate)
    if result.volume < 0:
        result.invert()
    return result, factor


def mesh_report(mesh: trimesh.Trimesh) -> Dict[str, Any]:
    watertight = bool(mesh.is_watertight)
    winding = bool(mesh.is_winding_consistent)
    components = 1
    try:
        components = int(mesh.body_count)
    except Exception:
        try:
            components = len(mesh.split(only_watertight=False))
        except Exception:
            components = 1
    volume_mm3 = float(abs(mesh.volume))
    area_mm2 = float(mesh.area)
    extents = [float(x) for x in mesh.extents]
    face_normals = np.asarray(mesh.face_normals, dtype=np.float64)
    areas = np.asarray(mesh.area_faces, dtype=np.float64)
    centers = np.asarray(mesh.triangles_center, dtype=np.float64)
    total_area = float(areas.sum()) or 1.0
    downward = (face_normals[:, 2] < -0.6) & (centers[:, 2] > max(0.3, extents[2] * 0.02))
    overhang_ratio = float(areas[downward].sum() / total_area) if len(areas) else 0.0
    warnings = []
    if not watertight:
        warnings.append("Mesh is not watertight — slicers may struggle. Use “Make watertight”.")
    if not winding:
        warnings.append("Triangle winding is inconsistent.")
    if components > 1:
        warnings.append(f"The object contains {components} separate bodies.")
    if volume_mm3 <= 0:
        warnings.append("Volume is zero; the mesh may be a surface only.")
    if overhang_ratio > 0.35:
        warnings.append("A lot of downward-facing area — supports will likely be needed.")
    if min(extents) < 1.0:
        warnings.append("One dimension is under 1 mm; check thin features before printing.")
    status = "ready" if watertight and components == 1 and volume_mm3 > 0 else "check"
    return {
        "watertight": watertight,
        "winding": winding,
        "components": components,
        "triangles": int(len(mesh.faces)),
        "vertices": int(len(mesh.vertices)),
        "volume_cm3": round(volume_mm3 / 1000.0, 3),
        "surface_cm2": round(area_mm2 / 100.0, 3),
        "bounds_mm": [round(v, 2) for v in extents],
        "overhang_ratio": round(overhang_ratio, 3),
        "status": status,
        "warnings": warnings,
        "recommendation": (
            "Ready for a slicer. Print files use millimetres; GLB/glTF use metres and Y-up."
            if status == "ready"
            else "Review the warnings, then repair or rescale the object."
        ),
    }


def reduce_for_render(
    mesh: trimesh.Trimesh, target_faces: int = 32000
) -> trimesh.Trimesh:
    if len(mesh.faces) <= target_faces:
        return mesh
    try:
        return decimate_mesh(mesh, target_faces)
    except Exception:
        return mesh
