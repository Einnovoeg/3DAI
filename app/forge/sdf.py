"""Signed distance fields, safe expression evaluation and marching cubes."""
from __future__ import annotations

import ast
import math
from typing import Any, Callable, Dict, Optional, Set

import numpy as np
import trimesh


class SdfExpressionError(ValueError):
    pass


def length3(x, y, z):
    return np.sqrt(x * x + y * y + z * z)


def sphere(x, y, z, r):
    return np.sqrt(x * x + y * y + z * z) - r


def sphere_at(x, y, z, cx, cy, cz, r):
    return np.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2) - r


def box(x, y, z, hx, hy, hz, rounding=0.0):
    r = max(0.0, min(float(rounding), min(hx, hy, hz) * 0.999))
    qx = np.abs(x) - hx + r
    qy = np.abs(y) - hy + r
    qz = np.abs(z) - hz + r
    outside = np.sqrt(
        np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2 + np.maximum(qz, 0.0) ** 2
    )
    inside = np.minimum(np.maximum(qx, np.maximum(qy, qz)), 0.0)
    return outside + inside - r


def cylinder(x, y, z, r, h):
    radial = np.sqrt(x * x + y * y) - r
    axial = np.abs(z) - h * 0.5
    outside = np.sqrt(np.maximum(radial, 0.0) ** 2 + np.maximum(axial, 0.0) ** 2)
    inside = np.minimum(np.maximum(radial, axial), 0.0)
    return outside + inside


def cone(x, y, z, r, h):
    radial = np.sqrt(x * x + y * y)
    q = radial - (r * (0.5 - z / h))
    return np.maximum(q, np.abs(z) - h * 0.5)


def torus(x, y, z, major, minor):
    q = np.sqrt(x * x + y * y) - major
    return np.sqrt(q * q + z * z) - minor


def capsule_between(x, y, z, ax, ay, az, bx, by, bz, r):
    pax, pay, paz = x - ax, y - ay, z - az
    bax, bay, baz = bx - ax, by - ay, bz - az
    denom = bax * bax + bay * bay + baz * baz
    if denom < 1e-12:
        return np.sqrt(pax * pax + pay * pay + paz * paz) - r
    h = np.clip((pax * bax + pay * bay + paz * baz) / denom, 0.0, 1.0)
    dx = pax - h * bax
    dy = pay - h * bay
    dz = paz - h * baz
    return np.sqrt(dx * dx + dy * dy + dz * dz) - r


def smin(a, b, k=0.08):
    k = max(float(k), 1e-5)
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def smax(a, b, k=0.08):
    return -smin(-a, -b, k)


def _hash(ix, iy, iz, seed):
    value = np.sin(ix * 127.1 + iy * 311.7 + iz * 74.7 + seed * 0.731) * 43758.5453
    return value - np.floor(value)


def noise(x, y, z, scale=1.0, seed=0):
    """Deterministic, smooth value noise in [-0.5, 0.5]."""
    xx, yy, zz = x * scale, y * scale, z * scale
    ix = np.floor(xx).astype(np.int64)
    iy = np.floor(yy).astype(np.int64)
    iz = np.floor(zz).astype(np.int64)
    fx, fy, fz = xx - ix, yy - iy, zz - iz
    ux = fx * fx * (3.0 - 2.0 * fx)
    uy = fy * fy * (3.0 - 2.0 * fy)
    uz = fz * fz * (3.0 - 2.0 * fz)
    seed = int(seed) & 0x7FFFFFFF

    def lerp(a, b, t):
        return a * (1.0 - t) + b * t

    c000 = _hash(ix, iy, iz, seed)
    c100 = _hash(ix + 1, iy, iz, seed)
    c010 = _hash(ix, iy + 1, iz, seed)
    c110 = _hash(ix + 1, iy + 1, iz, seed)
    c001 = _hash(ix, iy, iz + 1, seed)
    c101 = _hash(ix + 1, iy, iz + 1, seed)
    c011 = _hash(ix, iy + 1, iz + 1, seed)
    c111 = _hash(ix + 1, iy + 1, iz + 1, seed)
    nx00 = lerp(c000, c100, ux)
    nx10 = lerp(c010, c110, ux)
    nx01 = lerp(c001, c101, ux)
    nx11 = lerp(c011, c111, ux)
    nxy0 = lerp(nx00, nx10, uy)
    nxy1 = lerp(nx01, nx11, uy)
    return lerp(nxy0, nxy1, uz) - 0.5


def fbm(x, y, z, scale=1.0, seed=0, octaves=3):
    total = 0.0
    amplitude = 0.5
    frequency = scale
    for octave in range(max(1, int(octaves))):
        total = total + amplitude * noise(x, y, z, frequency, seed + octave * 19)
        amplitude *= 0.5
        frequency *= 2.0
    return total


ALLOWED_FUNCTIONS: Dict[str, Callable[..., Any]] = {
    "sqrt": np.sqrt,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "arcsin": np.arcsin,
    "arccos": np.arccos,
    "arctan": np.arctan,
    "arctan2": np.arctan2,
    "exp": np.exp,
    "log": np.log,
    "log10": np.log10,
    "abs": np.abs,
    "minimum": np.minimum,
    "maximum": np.maximum,
    "min": np.minimum,
    "max": np.maximum,
    "clip": np.clip,
    "floor": np.floor,
    "ceil": np.ceil,
    "round": np.round,
    "sign": np.sign,
    "power": np.power,
    "hypot": np.hypot,
    "where": np.where,
    "sinh": np.sinh,
    "cosh": np.cosh,
    "tanh": np.tanh,
    "length": length3,
    "length3": length3,
    "sphere": sphere,
    "sphere_at": sphere_at,
    "box": box,
    "cylinder": cylinder,
    "torus": torus,
    "capsule": capsule_between,
    "smin": smin,
    "smax": smax,
    "noise": noise,
    "fbm": fbm,
}

ALLOWED_CONSTANTS = {"pi": math.pi, "tau": math.tau, "e": math.e}
ALLOWED_VARIABLES = {"x", "y", "z"}

_ALLOWED_NODES: Set[type] = {
    ast.Expression,
    ast.BinOp,
    ast.UnaryOp,
    ast.Call,
    ast.Name,
    ast.Load,
    ast.Constant,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Mod,
    ast.Pow,
    ast.USub,
    ast.UAdd,
    ast.Compare,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.BoolOp,
    ast.And,
    ast.Or,
    ast.Not,
    ast.IfExp,
    ast.keyword,
}


def validate_expression(expression: str) -> ast.Expression:
    expression = (expression or "").strip()
    if not expression:
        raise SdfExpressionError("The SDF expression is empty.")
    if len(expression) > 12000:
        raise SdfExpressionError("The SDF expression is too long.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise SdfExpressionError(f"The SDF expression is not valid Python: {exc}") from exc
    nodes = list(ast.walk(tree))
    if len(nodes) > 2500:
        raise SdfExpressionError("The SDF expression is too complex.")
    for node in nodes:
        if type(node) not in _ALLOWED_NODES:
            raise SdfExpressionError(
                f"Disallowed syntax in SDF expression: {type(node).__name__}."
            )
        if isinstance(node, ast.Name):
            if node.id.startswith("__"):
                raise SdfExpressionError("Private names are not allowed.")
            if node.id not in ALLOWED_FUNCTIONS and node.id not in ALLOWED_CONSTANTS and node.id not in ALLOWED_VARIABLES:
                raise SdfExpressionError(f"Unknown name in SDF expression: {node.id}.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCTIONS:
                raise SdfExpressionError(
                    "Only math helpers may be called inside an SDF expression."
                )
    return tree


def build_expression_fn(expression: str) -> Callable[[Any, Any, Any], Any]:
    tree = validate_expression(expression)
    compiled = compile(tree, "<sdf>", "eval")
    base_globals: Dict[str, Any] = {"__builtins__": {}}
    base_globals.update(ALLOWED_FUNCTIONS)
    base_globals.update(ALLOWED_CONSTANTS)

    def evaluate(x, y, z):
        env = dict(base_globals)
        env.update({"x": x, "y": y, "z": z})
        try:
            value = eval(compiled, env, {})  # validated AST, no builtins
        except Exception as exc:
            raise SdfExpressionError(f"SDF evaluation failed: {exc}") from exc
        array = np.asarray(value, dtype=np.float32)
        if array.ndim == 0:
            array = np.full_like(x, float(array), dtype=np.float32)
        array = np.broadcast_to(array, np.shape(x)).astype(np.float32, copy=False)
        array = np.nan_to_num(array, nan=1.0, posinf=1.0, neginf=-1.0)
        return array

    return evaluate


def expression_mesh(
    fn: Callable[[Any, Any, Any], Any],
    resolution: int = 144,
    bounds: float = 1.14,
) -> trimesh.Trimesh:
    """Evaluate an SDF on a regular grid and extract a watertight mesh."""
    from skimage import measure

    resolution = max(48, min(int(resolution), 240))
    coordinates = np.linspace(-bounds, bounds, resolution, dtype=np.float32)
    spacing = float(coordinates[1] - coordinates[0])
    x, y, z = np.meshgrid(coordinates, coordinates, coordinates, indexing="ij")
    field = fn(x, y, z)
    field = np.asarray(field, dtype=np.float32)
    if field.shape != x.shape:
        raise SdfExpressionError("The SDF expression did not return a grid-shaped field.")
    field = np.nan_to_num(field, nan=1.0, posinf=1.0, neginf=-1.0)
    if not np.isfinite(field).all():
        raise SdfExpressionError("The SDF expression produced non-finite values.")
    if field.min() >= 0:
        raise SdfExpressionError(
            "The SDF never becomes negative, so there is no solid to mesh."
        )
    # Pad with solid exterior so surface extraction cannot leak at the grid edge.
    padded = np.pad(field, 1, mode="constant", constant_values=max(0.05, float(field.max())))
    try:
        vertices, faces, _, _ = measure.marching_cubes(
            padded, level=0.0, spacing=(spacing, spacing, spacing), allow_degenerate=False
        )
    except Exception as exc:
        raise SdfExpressionError(f"Marching cubes failed: {exc}") from exc
    if len(faces) == 0:
        raise SdfExpressionError("The SDF produced no triangles.")
    vertices = vertices + (-bounds - spacing)
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=True, validate=True)
    try:
        if mesh.volume < 0:
            mesh.invert()
        trimesh.repair.fix_normals(mesh)
    except Exception:
        pass
    return mesh


def validate_llm_expression(expression: str, resolution: int = 56) -> None:
    """Cheap sanity check before spending time on the full-resolution mesh."""
    fn = build_expression_fn(expression)
    expression_mesh(fn, resolution=resolution)
