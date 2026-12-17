"""Export a mesh to every format 3DAI supports."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import trimesh

from .errors import ForgeError, UserError
from .formats import (
    amf_bytes,
    glb_bytes,
    gltf_bytes,
    has_texture,
    three_mf_bytes,
    usda_text,
    usdz_bytes,
    x3d_text,
)
from .mesh_ops import blender_convert, make_watertight
from .util import probe_blender

MIME = {
    "stl": "model/stl",
    "stl_ascii": "model/stl",
    "obj": "model/obj",
    "ply": "application/octet-stream",
    "glb": "model/gltf-binary",
    "gltf": "model/gltf+json",
    "3mf": "model/3mf",
    "amf": "application/x-amf",
    "off": "model/off",
    "x3d": "model/x3d+xml",
    "usdz": "model/vnd.usdz+zip",
    "usda": "text/plain",
    "usdc": "model/vnd.usd",
    "dae": "model/vnd.collada+xml",
    "fbx": "application/octet-stream",
    "blend": "application/octet-stream",
}

BLENDER_FORMATS = {"fbx", "blend", "dae", "usdc"}

LABELS = {
    "stl": "STL · slicer",
    "stl_ascii": "STL (ASCII)",
    "obj": "OBJ · DCC",
    "ply": "PLY · mesh",
    "glb": "GLB · glTF binary",
    "gltf": "glTF · JSON",
    "3mf": "3MF · modern slicer",
    "amf": "AMF · print exchange",
    "off": "OFF · mesh exchange",
    "x3d": "X3D · XML scene",
    "usdz": "USDZ · Apple AR",
    "usda": "USDA · USD text",
    "usdc": "USDC · binary USD",
    "dae": "DAE · Collada",
    "fbx": "FBX · game / DCC",
    "blend": "Blender project",
}

EXTENSIONS = {
    "stl": ".stl",
    "stl_ascii": ".stl",
    "obj": ".obj",
    "ply": ".ply",
    "glb": ".glb",
    "gltf": ".gltf",
    "3mf": ".3mf",
    "amf": ".amf",
    "off": ".off",
    "x3d": ".x3d",
    "usdz": ".usdz",
    "usda": ".usda",
    "usdc": ".usdc",
    "dae": ".dae",
    "fbx": ".fbx",
    "blend": ".blend",
}

SUPPORTED_FORMATS = list(EXTENSIONS.keys())
DEFAULT_FORMATS = ["stl", "glb", "3mf", "obj"]

NOTES = {
    "stl": "Universal triangle mesh for slicers.",
    "glb": "Best preview and AR format; embeds geometry and textures.",
    "gltf": "JSON glTF with an embedded binary buffer.",
    "3mf": "Keeps units and is supported by modern slicers.",
    "amf": "Additive manufacturing XML in millimetres, with no textures.",
    "off": "Readable polygon mesh for MeshLab, Blender and CAD tools.",
    "x3d": "XML 3D scene in metres, Y-up; opens in 3D and DCC viewers.",
    "usdz": "Apple AR Quick Look (USDZ).",
    "usda": "Editable USD text for DCC pipelines.",
    "usdc": "Binary USD for DCC pipelines; requires Blender.",
    "dae": "Collada for DCC pipelines; requires Blender.",
    "obj": "Widely supported DCC interchange format.",
    "ply": "Mesh/point-cloud interchange.",
    "fbx": "Requires Blender on this machine.",
    "blend": "Requires Blender on this machine.",
    "stl_ascii": "Readable STL, larger than binary.",
}


def formats_catalog() -> List[Dict[str, Any]]:
    blender, blender_error = probe_blender()
    result = []
    for name in SUPPORTED_FORMATS:
        available = blender if name in BLENDER_FORMATS else True
        result.append(
            {
                "id": name,
                "label": LABELS[name],
                "extension": EXTENSIONS[name],
                "mime": MIME[name],
                "note": blender_error if name in BLENDER_FORMATS and not available else NOTES[name],
                "available": available,
            }
        )
    return result


def _entry(out_dir: Path, path: Path, fmt: str, kind: str = "mesh", label: Optional[str] = None) -> Dict[str, Any]:
    # Names are stored relative to the job folder ("out/model.stl") so the
    # download URL and the viewer can resolve the same path.
    relative = path.relative_to(out_dir.parent).as_posix()
    return {
        "name": relative,
        "label": label or LABELS.get(fmt, fmt.upper()),
        "type": fmt,
        "kind": kind,
        "mime": MIME.get(fmt, "application/octet-stream"),
        "size": path.stat().st_size,
    }


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode("utf-8")
    path.write_bytes(data)


def export_mesh(
    mesh: trimesh.Trimesh,
    out_dir: str | Path,
    formats: Iterable[str],
    title: str = "3DAI model",
) -> Tuple[List[Dict[str, Any]], List[str]]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    requested = []
    for name in formats:
        key = str(name).lower().strip().lstrip(".")
        if key == "ascii-stl":
            key = "stl_ascii"
        if key in SUPPORTED_FORMATS and key not in requested:
            requested.append(key)
    if not requested:
        requested = list(DEFAULT_FORMATS)
    outputs: List[Dict[str, Any]] = []
    warnings: List[str] = []
    for fmt in requested:
        try:
            if fmt == "stl":
                path = out_dir / "model.stl"
                from trimesh.exchange.stl import export_stl

                _write(path, export_stl(mesh))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "stl_ascii":
                path = out_dir / "model_ascii.stl"
                from trimesh.exchange.stl import export_stl_ascii

                _write(path, export_stl_ascii(mesh))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "obj":
                path = out_dir / "model.obj"
                _write(path, mesh.export(file_type="obj"))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "ply":
                path = out_dir / "model.ply"
                _write(path, mesh.export(file_type="ply"))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "glb":
                path = out_dir / "model.glb"
                _write(path, glb_bytes(mesh))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "gltf":
                path = out_dir / "model.gltf"
                _write(path, gltf_bytes(mesh))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "3mf":
                path = out_dir / "model.3mf"
                _write(path, three_mf_bytes(mesh, title=title))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "amf":
                path = out_dir / "model.amf"
                _write(path, amf_bytes(mesh, title=title))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "off":
                path = out_dir / "model.off"
                _write(path, mesh.export(file_type="off"))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "x3d":
                path = out_dir / "model.x3d"
                _write(path, x3d_text(mesh, title=title))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "usdz":
                path = out_dir / "model.usdz"
                _write(path, usdz_bytes(mesh, title=title))
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt == "usda":
                path = out_dir / "model.usda"
                path.write_text(usda_text(mesh, title=title), encoding="utf-8")
                outputs.append(_entry(out_dir, path, fmt))
            elif fmt in BLENDER_FORMATS:
                with tempfile.TemporaryDirectory(prefix="forge-export-") as temp:
                    temp_path = Path(temp)
                    glb_path = temp_path / "source.glb"
                    glb_path.write_bytes(glb_bytes(mesh))
                    target = out_dir / (
                        "model.blend" if fmt == "blend" else f"model.{fmt}"
                    )
                    blender_convert(glb_path, target, timeout=300)
                    outputs.append(_entry(out_dir, target, fmt))
        except Exception as exc:
            warnings.append(f"{LABELS.get(fmt, fmt)}: {exc}")
    return outputs, warnings


def ensure_preview_files(
    mesh: trimesh.Trimesh,
    out_dir: str | Path,
    title: str = "3DAI model",
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Always produce preview.glb and model.stl for the viewer and a printable base."""
    out_dir = Path(out_dir)
    outputs: List[Dict[str, Any]] = []
    warnings: List[str] = []
    try:
        preview = out_dir / "preview.glb"
        _write(preview, glb_bytes(mesh))
        outputs.append(_entry(out_dir, preview, "glb", label="GLB preview"))
    except Exception as exc:
        warnings.append(f"Preview GLB: {exc}")
    return outputs, warnings


def export_textured_glb(
    mesh: trimesh.Trimesh,
    out_dir: str | Path,
    label: str = "GLB · textured source (not watertight)",
) -> Optional[Dict[str, Any]]:
    """Write the textured, unsealed generated mesh next to the print mesh."""
    out_dir = Path(out_dir)
    if not has_texture(mesh):
        return None
    path = out_dir / "model_textured.glb"
    _write(path, glb_bytes(mesh))
    output = _entry(out_dir, path, "glb", label=label)
    output["group"] = "source"
    return output
