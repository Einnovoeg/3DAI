"""Hand-written serializers for glTF/GLB, 3MF, AMF, X3D, USDZ and USDA."""
from __future__ import annotations

import base64
import io
import json
import struct
import zipfile
import zlib
from pathlib import Path
from typing import Any, Dict, List, Tuple
from xml.sax.saxutils import escape

import numpy as np
import trimesh

from .mesh_ops import decimate_mesh
from .util import interchange_from_print


def mesh_arrays(mesh: trimesh.Trimesh) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    work = mesh.copy()
    try:
        work.merge_vertices()
    except Exception:
        pass
    vertices = np.asarray(work.vertices, dtype=np.float32)
    faces = np.asarray(work.faces, dtype=np.int32)
    normals = np.asarray(work.vertex_normals, dtype=np.float32)
    if len(normals) != len(vertices):
        normals = np.zeros_like(vertices)
    normals = np.nan_to_num(normals, nan=0.0, posinf=0.0, neginf=0.0)
    return vertices, normals, faces


def interchange_arrays(
    mesh: trimesh.Trimesh,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert the print mesh (Z-up, millimetres) to glTF space (Y-up, metres)."""
    vertices, normals, faces = mesh_arrays(mesh)
    positions, output_normals = interchange_from_print(vertices, normals)
    return positions, output_normals, faces


def _gltf_parts(mesh: trimesh.Trimesh) -> Tuple[Dict[str, Any], bytes]:
    vertices, normals, faces = interchange_arrays(mesh)
    if len(faces) == 0:
        raise ValueError("Cannot export a mesh with no faces.")
    positions_bytes = vertices.astype("<f4").tobytes()
    normals_bytes = normals.astype("<f4").tobytes()
    indices = faces.reshape(-1).astype("<u4").tobytes()
    position_length = len(positions_bytes)
    normal_length = len(normals_bytes)
    index_length = len(indices)
    total = position_length + normal_length + index_length
    binary = positions_bytes + normals_bytes + indices
    minimum = vertices.min(axis=0).astype(float).tolist()
    maximum = vertices.max(axis=0).astype(float).tolist()
    document: Dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "3DAI"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "3DAI model"}],
        "meshes": [
            {
                "name": "model",
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1},
                        "indices": 2,
                        "material": 0,
                        "mode": 4,
                    }
                ],
            }
        ],
        "materials": [
            {
                "name": "3DAI clay",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.82, 0.76, 0.68, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.62,
                },
                "doubleSided": True,
            }
        ],
        "buffers": [{"byteLength": total}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": position_length, "target": 34962},
            {
                "buffer": 0,
                "byteOffset": position_length,
                "byteLength": normal_length,
                "target": 34962,
            },
            {
                "buffer": 0,
                "byteOffset": position_length + normal_length,
                "byteLength": index_length,
                "target": 34963,
            },
        ],
        "accessors": [
            {
                "bufferView": 0,
                "byteOffset": 0,
                "componentType": 5126,
                "count": int(len(vertices)),
                "type": "VEC3",
                "min": minimum,
                "max": maximum,
            },
            {
                "bufferView": 1,
                "byteOffset": 0,
                "componentType": 5126,
                "count": int(len(vertices)),
                "type": "VEC3",
            },
            {
                "bufferView": 2,
                "byteOffset": 0,
                "componentType": 5125,
                "count": int(len(faces) * 3),
                "type": "SCALAR",
            },
        ],
        "extras": {"units": "meters", "upAxis": "Y", "source": "3DAI"},
    }
    return document, binary


def gltf_bytes(mesh: trimesh.Trimesh) -> bytes:
    if has_texture(mesh):
        # Let trimesh embed the image and buffers as data URIs for a single file.
        try:
            from trimesh.exchange.gltf import export_gltf

            result = export_gltf(trimesh.Scene(_interchange_copy(mesh)), embed_buffers=True)
            for value in result.values():
                if isinstance(value, bytes) and value[:1] == b"{":
                    return value
                if isinstance(value, str):
                    return value.encode("utf-8")
        except Exception:
            pass
    document, binary = _gltf_parts(mesh)
    document["buffers"][0]["uri"] = (
        "data:application/octet-stream;base64," + base64.b64encode(binary).decode("ascii")
    )
    return json.dumps(document, separators=(",", ":")).encode("utf-8")


def has_texture(mesh: trimesh.Trimesh) -> bool:
    """True when the mesh carries a UV map and a texture material."""
    visual = getattr(mesh, "visual", None)
    uv = getattr(visual, "uv", None)
    material = getattr(visual, "material", None)
    try:
        return material is not None and uv is not None and len(uv) == len(mesh.vertices)
    except Exception:
        return False


def _has_texture(mesh: trimesh.Trimesh) -> bool:
    return has_texture(mesh)


def _interchange_copy(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """A copy with the same UVs, moved to metres and Y-up for glTF."""
    work = mesh.copy()
    vertices, normals = interchange_from_print(mesh.vertices, mesh.vertex_normals)
    work.vertices = vertices
    work.vertex_normals = normals
    return work


def glb_bytes(mesh: trimesh.Trimesh) -> bytes:
    if _has_texture(mesh):
        # Trimesh embeds the baked UV texture, which the clay writer cannot do.
        try:
            return _interchange_copy(mesh).export(file_type="glb")
        except Exception:
            pass
    document, binary = _gltf_parts(mesh)
    json_chunk = json.dumps(document, separators=(",", ":")).encode("utf-8")
    json_chunk += b" " * ((4 - len(json_chunk) % 4) % 4)
    binary += b"\x00" * ((4 - len(binary) % 4) % 4)
    total_length = 12 + 8 + len(json_chunk) + 8 + len(binary)
    output = bytearray()
    output += struct.pack("<III", 0x46546C67, 2, total_length)
    output += struct.pack("<II", len(json_chunk), 0x4E4F534A) + json_chunk
    output += struct.pack("<II", len(binary), 0x004E4942) + binary
    return bytes(output)


def three_mf_bytes(mesh: trimesh.Trimesh, title: str = "3DAI model") -> bytes:
    work = mesh.copy()
    try:
        work.merge_vertices()
    except Exception:
        pass
    vertices = np.asarray(work.vertices, dtype=np.float64)
    faces = np.asarray(work.faces, dtype=np.int64)
    if len(faces) == 0:
        raise ValueError("Cannot export a mesh with no faces.")
    vertex_lines = "\n".join(
        f'<vertex x="{float(x):.6f}" y="{float(y):.6f}" z="{float(z):.6f}"/>'
        for x, y, z in vertices
    )
    triangle_lines = "\n".join(
        f'<triangle v1="{int(a)}" v2="{int(b)}" v3="{int(c)}"/>' for a, b, c in faces
    )
    model_xml = f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
  <metadata name="Application">3DAI</metadata>
  <metadata name="Title">{escape(title)}</metadata>
  <resources>
    <object id="1" type="model" name="{escape(title)[:80]}">
      <mesh>
        <vertices>
{vertex_lines}
        </vertices>
        <triangles>
{triangle_lines}
        </triangles>
      </mesh>
    </object>
  </resources>
  <build><item objectid="1"/></build>
</model>
'''
    content_types = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
</Types>
'''
    relationships = '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>
'''
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        archive.writestr("3D/3dmodel.model", model_xml)
    return buffer.getvalue()


def amf_bytes(mesh: trimesh.Trimesh, title: str = "3DAI model") -> bytes:
    """Additive Manufacturing File Format (ISO/ASTM 52915) in millimetres."""
    work = mesh.copy()
    try:
        work.merge_vertices()
    except Exception:
        pass
    vertices = np.asarray(work.vertices, dtype=np.float64)
    faces = np.asarray(work.faces, dtype=np.int64)
    if len(faces) == 0:
        raise ValueError("Cannot export a mesh with no faces.")
    vertex_lines = "\n".join(
        "      <vertex><coordinates>"
        f"<x>{float(x):.6f}</x><y>{float(y):.6f}</y><z>{float(z):.6f}</z>"
        "</coordinates></vertex>"
        for x, y, z in vertices
    )
    triangle_lines = "\n".join(
        f"      <triangle><v1>{int(a)}</v1><v2>{int(b)}</v2><v3>{int(c)}</v3></triangle>"
        for a, b, c in faces
    )
    document = f'''<?xml version="1.0" encoding="UTF-8"?>
<amf unit="millimeter" version="1.1">
  <metadata type="name">{escape(title)}</metadata>
  <metadata type="generator">3DAI</metadata>
  <object id="1">
    <mesh>
      <vertices>
{vertex_lines}
      </vertices>
      <triangles>
{triangle_lines}
      </triangles>
    </mesh>
  </object>
  <build><item objectid="1"/></build>
</amf>
'''
    return document.encode("utf-8")


def x3d_text(mesh: trimesh.Trimesh, title: str = "3DAI model") -> str:
    """Minimal X3D Interchange model (metres, Y-up) for Web3D and DCC tools."""
    vertices, _normals, faces = interchange_arrays(mesh)
    if len(faces) == 0:
        raise ValueError("Cannot export a mesh with no faces.")
    points = ",\n          ".join(
        f"{_usd_number(x)} {_usd_number(y)} {_usd_number(z)}"
        for x, y, z in vertices
    )
    indices = ",\n          ".join(f"{int(a)} {int(b)} {int(c)} -1" for a, b, c in faces)
    title_clean = escape(title)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE X3D PUBLIC "ISO//Web3D//DTD X3D 4.0//EN" "https://www.web3d.org/specifications/x3d-4.0.dtd">
<X3D profile="Interchange" version="4.0" xmlns:xsd="http://www.w3.org/2001/XMLSchema-instance" xsd:noNamespaceSchemaLocation="https://www.web3d.org/specifications/x3d-4.0.xsd">
  <head>
    <meta name="generator" content="3DAI"/>
    <meta name="title" content="{title_clean}"/>
  </head>
  <Scene>
    <WorldInfo title="{title_clean}"/>
    <Shape>
      <Appearance>
        <Material diffuseColor="0.82 0.76 0.68" metallic="0" roughness="0.62"/>
      </Appearance>
      <IndexedFaceSet solid="false" coordIndex="{indices}">
        <Coordinate point="{points}"/>
      </IndexedFaceSet>
    </Shape>
  </Scene>
</X3D>
'''


def _usd_number(value: float) -> str:
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return "0" if text in {"", "-0"} else text


def usda_text(
    mesh: trimesh.Trimesh,
    title: str = "3DAI model",
    max_faces: int = 140000,
) -> str:
    work = mesh.copy()
    if len(work.faces) > max_faces:
        work = decimate_mesh(work, max_faces)
    work.merge_vertices()
    vertices = np.asarray(work.vertices, dtype=np.float64)
    faces = np.asarray(work.faces, dtype=np.int64)
    normals = np.asarray(work.vertex_normals, dtype=np.float64)
    if len(faces) == 0:
        raise ValueError("Cannot export a mesh with no faces.")
    # USDZ and USDA are Y-up; keep millimetre values and declare 1 unit = 1 mm.
    usd_vertices = np.column_stack([vertices[:, 0], vertices[:, 2], -vertices[:, 1]])
    usd_normals = np.column_stack([normals[:, 0], normals[:, 2], -normals[:, 1]])
    points = ",\n            ".join(
        f"({_usd_number(x)}, {_usd_number(y)}, {_usd_number(z)})"
        for x, y, z in usd_vertices
    )
    normal_values = ",\n            ".join(
        f"({_usd_number(x)}, {_usd_number(y)}, {_usd_number(z)})"
        for x, y, z in usd_normals
    )
    counts = ", ".join("3" for _ in range(len(faces)))
    indices = ",\n            ".join(
        f"{int(a)}, {int(b)}, {int(c)}" for a, b, c in faces
    )
    low = usd_vertices.min(axis=0)
    high = usd_vertices.max(axis=0)
    extent = (
        f"({_usd_number(low[0])}, {_usd_number(low[1])}, {_usd_number(low[2])}), "
        f"({_usd_number(high[0])}, {_usd_number(high[1])}, {_usd_number(high[2])})"
    )
    return f'''#usda 1.0
(
    defaultPrim = "Model"
    metersPerUnit = 0.001
    upAxis = "Y"
    doc = "Exported by 3DAI — Y-up, millimetre values, 1 stage unit = 1 mm"
)

def Xform "Model"
{{
    def Mesh "mesh"
    {{
        uniform bool doubleSided = 1
        float3[] extent = [{extent}]
        int[] faceVertexCounts = [{counts}]
        int[] faceVertexIndices = [
            {indices}
        ]
        point3f[] points = [
            {points}
        ]
        normal3f[] normals = [
            {normal_values}
        ] (
            interpolation = "vertex"
        )
        color3f[] primvars:displayColor = [(0.82, 0.76, 0.68)] (
            interpolation = "constant"
        )
    }}
}}
'''


def _zip_aligned(files: Dict[str, bytes]) -> bytes:
    """Minimal ZIP writer with 64-byte aligned file data, as required by USDZ."""
    output = bytearray()
    central: List[Tuple[bytes, int, int, int]] = []
    for name, data in files.items():
        name_bytes = name.encode("utf-8")
        offset = len(output)
        base = len(output) + 30 + len(name_bytes)
        pad = (-base) % 64
        if pad == 0:
            extra = b""
        else:
            if pad < 4:
                pad += 64
            if pad % 2:
                pad += 64
            extra = struct.pack("<HH", 0x0000, pad - 4) + b"\x00" * (pad - 4)
        crc = zlib.crc32(data) & 0xFFFFFFFF
        header = struct.pack(
            "<IHHHHHIIIHH",
            0x04034B50,
            20,
            0,
            0,
            0,
            0,
            crc,
            len(data),
            len(data),
            len(name_bytes),
            len(extra),
        )
        output += header + name_bytes + extra + data
        central.append((name_bytes, offset, len(data), crc))
    central_offset = len(output)
    for name_bytes, offset, size, crc in central:
        output += struct.pack(
            "<IHHHHHHIIIHHHHHII",
            0x02014B50,
            20,
            20,
            0,
            0,
            0,
            0,
            crc,
            size,
            size,
            len(name_bytes),
            0,
            0,
            0,
            0,
            0,
            offset,
        )
        output += name_bytes
    central_size = len(output) - central_offset
    output += struct.pack(
        "<IHHHHIIH",
        0x06054B50,
        0,
        0,
        len(central),
        len(central),
        central_size,
        central_offset,
        0,
    )
    return bytes(output)


def usdz_bytes(mesh: trimesh.Trimesh, title: str = "3DAI model") -> bytes:
    document = usda_text(mesh, title=title)
    return _zip_aligned({"model.usda": document.encode("utf-8")})


def verify_glb(data: bytes) -> bool:
    if len(data) < 20:
        return False
    magic, version, length = struct.unpack("<III", data[:12])
    return magic == 0x46546C67 and version == 2 and length == len(data)


def verify_zip(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return len(archive.namelist()) > 0 and archive.testzip() is None
    except Exception:
        return False
