"""Text-to-3D without cloud services.

Two paths:
* a deterministic procedural sculptor with a library of printable forms;
* an optional LLM "designer" that writes a safe signed-distance expression.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import trimesh

from .. import llm
from ..errors import GenerationError, UserError
from ..mesh_ops import clean_mesh
from ..sdf import (
    SdfExpressionError,
    box,
    capsule_between,
    cylinder,
    expression_mesh,
    fbm,
    noise,
    smin,
    smax,
    sphere,
    sphere_at,
    torus,
    validate_llm_expression,
)

TAU = math.pi * 2.0
QUALITY_RESOLUTION = {"draft": 96, "standard": 136, "high": 172, "ultra": 204}

LLM_SYSTEM = """You are a computational sculptor who designs printable 3D objects as signed distance fields.
Return one JSON object only, with keys: title, expression, notes.

The expression MUST be a single Python/numpy expression (no statements, no assignments, no imports)
using the variables x, y, z (numpy arrays). Negative values are inside the object, positive outside.
Available functions:
  sqrt, sin, cos, tan, arcsin, arccos, arctan, arctan2, exp, log, abs/absolute,
  min, max, clip, floor, ceil, round, sign, power, hypot, where, length3(x,y,z)
  sphere(x,y,z,r), sphere_at(x,y,z,cx,cy,cz,r), box(x,y,z,hx,hy,hz,rounding),
  cylinder(x,y,z,r,h), torus(x,y,z,major,minor),
  capsule(x,y,z,ax,ay,az,bx,by,bz,r),
  smin(a,b,k), smax(a,b,k), noise(x,y,z,scale,seed), fbm(x,y,z,scale,seed,octaves)
Constants: pi, tau, e.
Design rules:
- Keep the object inside -1 < x,y,z < 1 (use a margin; do not touch the sampling box).
- It must be a closed, solid, 3D-printable object with features at least 0.04 units thick.
- Avoid disconnected floating pieces. It may be hollow, have holes, or be a lattice.
- Compose primitives with min/max and smooth unions (smin) for organic forms.
- Prefer simple, robust expressions over very long ones.

Example expression for a hollow vase-like form:
max(sqrt(x*x+y*y) - (0.38 + 0.10*sin(z*2.2)), max(abs(z)-0.9, -((sqrt(x*x+y*y) - 0.32) if z > -0.7 else 1.0)))
Do not copy the example unless it fits; design something specific to the prompt."""


def _seed_for(prompt: str) -> int:
    digest = hashlib.sha256((prompt or "3dai").encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _vase(x, y, z, seed: int) -> Any:
    t = np.clip((z + 1.0) * 0.5, 0.0, 1.0)
    phase = (seed % 97) / 97.0 * TAU
    radius = (
        0.34
        + 0.10 * np.sin(t * math.pi * 1.35 + phase)
        + 0.045 * np.cos(t * math.pi * 3.8 - phase)
    )
    radius *= 1.0 - 0.18 * t
    radius += 0.011 * np.cos(11.0 * np.arctan2(y, x) + t * 2.4)
    radial = np.sqrt(x * x + y * y)
    outer = radial - radius
    outer = np.maximum(outer, z - 0.92)
    outer = np.maximum(outer, -z - 0.92)
    wall = 0.052
    inner_radius = np.maximum(radius - wall, 0.025)
    inner = radial - inner_radius
    inner = np.maximum(inner, -0.76 - z)
    inner = np.maximum(inner, z - 1.25)
    return np.maximum(outer, -inner)


def _bowl(x, y, z, seed: int) -> Any:
    outer = np.sqrt(x * x + y * y + z * z) - 0.88
    outer = np.maximum(outer, z - 0.38)
    outer = np.maximum(outer, -z - 0.86)
    inner = np.sqrt(x * x + y * y + z * z) - 0.77
    inner = np.maximum(inner, -0.60 - z)
    inner = np.maximum(inner, z - 1.2)
    d = np.maximum(outer, -inner)
    return np.maximum(d, np.sqrt(x * x + y * y) - 0.9)


def _mug(x, y, z, seed: int) -> Any:
    radial = np.sqrt(x * x + y * y)
    base = np.maximum(radial - 0.44, np.abs(z) - 0.6)
    cavity = np.maximum(radial - 0.385, np.abs(z) - 0.72)
    cavity = np.maximum(cavity, -0.47 - z)
    handle = torus(x - 0.58, z, y, 0.29, 0.075)
    body = smin(base, handle, 0.035)
    return np.maximum(body, -cavity)


def _lantern(x, y, z, seed: int) -> Any:
    t = np.clip((z + 1.0) * 0.5, 0.0, 1.0)
    phase = (seed % 53) / 53.0 * TAU
    radius = 0.30 + 0.16 * np.sin(t * math.pi * 0.92 + phase) + 0.22 * t
    radius += 0.02 * np.cos(14.0 * np.arctan2(y, x) + t * 4.0)
    radial = np.sqrt(x * x + y * y)
    outer = radial - radius
    outer = np.maximum(outer, z - 0.92)
    outer = np.maximum(outer, -z - 0.9)
    wall = 0.045
    inner_radius = np.maximum(radius - wall, 0.02)
    inner = radial - inner_radius
    inner = np.maximum(inner, -0.62 - z)
    inner = np.maximum(inner, z - 1.3)
    d = np.maximum(outer, -inner)
    # A sturdy foot and a soft top lip.
    foot = cylinder(x, y, z + 0.86, 0.44, 0.16)
    top_radius = 0.30 + 0.16 * math.sin(math.pi * 0.92 + phase) + 0.22
    lip = torus(x, y, z - 0.9, max(0.16, top_radius - wall * 0.4), wall * 0.55)
    return smin(smin(d, foot, 0.04), lip, 0.02)


def _gear(x, y, z, seed: int) -> Any:
    teeth = 10 + seed % 7
    angle = np.arctan2(y, x)
    radius = 0.65 + 0.10 * np.cos(teeth * angle) + 0.015 * np.cos(teeth * 2 * angle)
    radial = np.sqrt(x * x + y * y)
    body = np.maximum(radial - radius, np.abs(z) - 0.18)
    hub = cylinder(x, y, z, 0.23, 0.3)
    body = smin(body, hub, 0.02)
    body = np.maximum(body, -(radial - 0.145))
    for index in range(5):
        theta = TAU * index / 5.0 + 0.3
        hx = 0.41 * math.cos(theta)
        hy = 0.41 * math.sin(theta)
        hole = np.sqrt((x - hx) ** 2 + (y - hy) ** 2) - 0.085
        body = np.maximum(body, -hole)
    return body


def _ring(x, y, z, seed: int) -> Any:
    band = torus(x, y, z, 0.6, 0.16)
    return np.maximum(band, np.sqrt(x * x + y * y) - 0.78)


def _medallion(x, y, z, seed: int) -> Any:
    radial = np.sqrt(x * x + y * y)
    disc = np.maximum(radial - 0.84, np.abs(z) - 0.115)
    rim = torus(x, y, z - 0.075, 0.73, 0.055)
    d = smin(disc, rim, 0.03)
    hole = np.sqrt(x * x + (y - 0.57) ** 2) - 0.085
    d = np.maximum(d, -hole)
    # A shallow field for a raised motif.
    motif = torus(x, y, z - 0.13, 0.43, 0.045)
    motif = smin(motif, sphere_at(x, y, z, 0, -0.42, 0.14, 0.1), 0.03)
    return smin(d, motif, 0.02)


def _heart(x, y, z, seed: int) -> Any:
    xx = x / 0.78
    yy = (y + 0.17) / 0.78
    f = (xx * xx + yy * yy - 1.0) ** 3 - xx * xx * yy**3
    d2 = f * 0.12
    extrusion = np.abs(z) - 0.2
    return smax(d2, extrusion, 0.045)


def _star(x, y, z, seed: int) -> Any:
    angle = np.arctan2(y, x)
    lobes = 0.5 + 0.5 * np.cos(5.0 * (angle + math.pi / 2.0))
    radius = 0.34 + 0.44 * lobes**0.8
    radial = np.sqrt(x * x + y * y)
    return smax(radial - radius, np.abs(z) - 0.16, 0.035)


def _rocket(x, y, z, seed: int) -> Any:
    body = cylinder(x, y, z - 0.06, 0.27, 0.94)
    nose = np.sqrt(x * x + y * y + (z - 0.53) ** 2) - 0.27
    d = smin(body, nose, 0.05)
    for index in range(3):
        angle = TAU * index / 3.0 + 0.4
        xr = x * math.cos(angle) + y * math.sin(angle)
        yr = -x * math.sin(angle) + y * math.cos(angle)
        fin = box(xr - 0.3, yr, z + 0.35, 0.2, 0.032, 0.3, 0.02)
        d = smin(d, fin, 0.025)
    window = np.sqrt(x * x + (y + 0.235) ** 2 + (z - 0.27) ** 2) - 0.075
    d = np.maximum(d, -window)
    return d


def _robot(x, y, z, seed: int) -> Any:
    head = np.sqrt(x * x + y * y + (z - 0.52) ** 2) - 0.27
    torso = box(x, y, z - 0.01, 0.24, 0.18, 0.27, 0.07)
    d = smin(head, torso, 0.035)
    for side in (-1.0, 1.0):
        arm = cylinder(x - side * 0.30, y, z + 0.02, 0.08, 0.46)
        leg = cylinder(x - side * 0.14, y, z + 0.42, 0.08, 0.38)
        foot = box(x - side * 0.14, y, z + 0.63, 0.13, 0.16, 0.06, 0.03)
        d = smin(d, arm, 0.03)
        d = smin(d, leg, 0.03)
        d = smin(d, foot, 0.025)
    antenna = cylinder(x, y, z - 0.84, 0.025, 0.24)
    antenna_tip = np.sqrt(x * x + y * y + (z - 0.98) ** 2) - 0.045
    d = smin(d, antenna, 0.015)
    d = smin(d, antenna_tip, 0.015)
    for side in (-1.0, 1.0):
        eye = sphere_at(x, y, z, side * 0.105, -0.235, 0.56, 0.062)
        d = np.maximum(d, -eye)
    mouth = box(x, y + 0.24, z - 0.42, 0.085, 0.04, 0.022, 0.012)
    d = np.maximum(d, -mouth)
    return d


def _tower(x, y, z, seed: int) -> Any:
    base = cylinder(x, y, z + 0.79, 0.55, 0.16)
    shaft = cylinder(x, y, z + 0.14, 0.38, 1.3)
    roof = np.maximum(
        np.sqrt(x * x + y * y) - (0.52 * (0.5 - (z - 0.78) / 0.66)),
        np.abs(z - 0.78) - 0.33,
    )
    d = smin(smin(base, shaft, 0.03), roof, 0.03)
    for height in (0.1, 0.4):
        window = np.maximum(
            np.sqrt(x * x + (z - height) ** 2) - 0.075, np.abs(y) - 0.55
        )
        d = np.maximum(d, -window)
    door = box(x, y + 0.3, z + 0.58, 0.11, 0.2, 0.17, 0.04)
    d = np.maximum(d, -door)
    return d


def _skull(x, y, z, seed: int) -> Any:
    cranium = np.sqrt((x / 0.95) ** 2 + (y / 0.9) ** 2 + (z - 0.23) ** 2) - 0.5
    jaw = box(x, y - 0.02, z + 0.28, 0.3, 0.26, 0.21, 0.1)
    d = smin(cranium, jaw, 0.07)
    for side in (-1.0, 1.0):
        socket = sphere_at(x, y, z, side * 0.19, -0.35, 0.27, 0.125)
        d = np.maximum(d, -socket)
    nose = sphere_at(x, y, z, 0.0, -0.44, 0.09, 0.075)
    d = np.maximum(d, -nose)
    for offset in (-0.18, -0.06, 0.06, 0.18):
        tooth_gap = box(x - offset, y + 0.36, z + 0.3, 0.014, 0.03, 0.055, 0.006)
        d = np.maximum(d, -tooth_gap)
    return d


def _planet(x, y, z, seed: int) -> Any:
    radius = 0.67 + 0.035 * fbm(x, y, z, 2.4, seed, 3)
    ball = np.sqrt(x * x + y * y + z * z) - radius
    angle = 0.44
    y2 = y * math.cos(angle) - z * math.sin(angle)
    z2 = y * math.sin(angle) + z * math.cos(angle)
    ring = torus(x, y2, z2, 0.73, 0.06)
    return smin(ball, ring, 0.025)


def _coral(x, y, z, seed: int) -> Any:
    d = capsule_between(x, y, z, 0.0, 0.0, -0.85, 0.0, 0.0, 0.02, 0.11)
    base = cylinder(x, y, z + 0.86, 0.36, 0.1)
    d = smin(d, base, 0.04)
    for index in range(5):
        angle = TAU * index / 5.0 + (seed % 31) / 31.0
        ex = 0.4 * math.cos(angle)
        ey = 0.4 * math.sin(angle)
        ez = 0.42 + 0.16 * math.sin(index * 1.8)
        branch = capsule_between(x, y, z, 0.0, 0.0, 0.02, ex, ey, ez, 0.062)
        d = smin(d, branch, 0.04)
        for sub in range(2):
            angle2 = angle + (sub - 0.5) * 0.75
            ex2 = ex + 0.22 * math.cos(angle2)
            ey2 = ey + 0.22 * math.sin(angle2)
            ez2 = ez + 0.22
            twig = capsule_between(x, y, z, ex, ey, ez, ex2, ey2, ez2, 0.042)
            d = smin(d, twig, 0.03)
    return d


def _gyroid(x, y, z, seed: int) -> Any:
    wall = (
        np.abs(
            np.sin(3.5 * x) * np.cos(3.5 * y)
            + np.sin(3.5 * y) * np.cos(3.5 * z)
            + np.sin(3.5 * z) * np.cos(3.5 * x)
        )
        - 0.55
    )
    ball = np.sqrt(x * x + y * y + z * z) - 0.86
    return np.maximum(wall * 0.22, ball)


def _rock(x, y, z, seed: int) -> Any:
    radius = 0.72 + 0.13 * fbm(x, y, z, 1.8, seed, 4)
    return np.sqrt(x * x + y * y + z * z) - radius


def _mushroom(x, y, z, seed: int) -> Any:
    cap = np.sqrt(x * x + y * y + (z - 0.24) ** 2) - 0.68
    cap = np.maximum(cap, 0.06 - z)
    stem = cylinder(x, y, z + 0.27, 0.15, 1.06)
    d = smin(cap, stem, 0.06)
    rim = torus(x, y, z - 0.07, 0.5, 0.045)
    d = smin(d, rim, 0.03)
    return d


def _dice(x, y, z, seed: int) -> Any:
    d = box(x, y, z, 0.62, 0.62, 0.62, 0.11)
    pips = ((-0.28, -0.28), (0.28, 0.28), (-0.28, 0.28), (0.28, -0.28), (0.0, 0.0))
    # Five pips on +Z, two on -Z, three on +X.
    for px, py in pips:
        d = np.maximum(d, -sphere_at(x, y, z, px, py, 0.62, 0.075))
    for px, py in ((-0.26, -0.26), (0.26, 0.26)):
        d = np.maximum(d, -sphere_at(x, y, z, px, py, -0.62, 0.075))
    for py, pz in ((-0.26, -0.26), (0.26, 0.26), (0.0, 0.0)):
        d = np.maximum(d, -sphere_at(x, y, z, 0.62, py, pz, 0.075))
    return d


def _chess(x, y, z, seed: int) -> Any:
    d = cylinder(x, y, z + 0.76, 0.45, 0.12)
    d = smin(d, cylinder(x, y, z + 0.65, 0.31, 0.18), 0.03)
    d = smin(d, cylinder(x, y, z + 0.28, 0.17, 0.6), 0.035)
    d = smin(d, np.sqrt(x * x + y * y + (z - 0.02) ** 2) - 0.33, 0.06)
    d = smin(d, cylinder(x, y, z - 0.31, 0.14, 0.22), 0.035)
    d = smin(d, torus(x, y, z - 0.42, 0.18, 0.045), 0.025)
    d = smin(d, np.sqrt(x * x + y * y + (z - 0.64) ** 2) - 0.23, 0.04)
    return d


def _bust(x, y, z, seed: int) -> Any:
    d = cylinder(x, y, z + 0.68, 0.42, 0.18)
    shoulders = box(x, y, z + 0.34, 0.47, 0.24, 0.26, 0.18)
    d = smin(d, shoulders, 0.07)
    d = smin(d, cylinder(x, y, z - 0.02, 0.135, 0.38), 0.06)
    head = np.sqrt((x / 0.82) ** 2 + (y / 0.88) ** 2 + ((z - 0.42) / 1.08) ** 2) - 0.34
    d = smin(d, head, 0.07)
    # abstract hair mass
    hair = np.sqrt((x / 1.05) ** 2 + (y / 0.95) ** 2 + ((z - 0.52) / 0.75) ** 2) - 0.37
    d = smin(d, hair, 0.06)
    d = d + 0.012 * fbm(x, y, z, 4.0, seed, 2)
    return d


def _organic(x, y, z, seed: int) -> Any:
    rng = np.random.default_rng(seed)
    d = np.sqrt(x * x + y * y + z * z) - 0.48
    for _ in range(5):
        theta = rng.uniform(0, TAU)
        phi = rng.uniform(-0.9, 0.9)
        radius = rng.uniform(0.32, 0.5)
        cx = 0.3 * math.cos(theta) * math.cos(phi)
        cy = 0.3 * math.sin(theta) * math.cos(phi)
        cz = 0.3 * math.sin(phi)
        blob = np.sqrt((x - cx) ** 2 + (y - cy) ** 2 + (z - cz) ** 2) - radius
        d = smin(d, blob, 0.12)
    ring_angle = rng.uniform(0, TAU)
    ring = torus(
        x * math.cos(ring_angle) - y * math.sin(ring_angle),
        x * math.sin(ring_angle) + y * math.cos(ring_angle),
        z + 0.18,
        0.55,
        0.06,
    )
    d = smin(d, ring, 0.1)
    for _ in range(2):
        theta = rng.uniform(0, TAU)
        hole = sphere_at(
            x,
            y,
            z,
            0.42 * math.cos(theta),
            0.42 * math.sin(theta),
            rng.uniform(-0.25, 0.25),
            rng.uniform(0.12, 0.2),
        )
        d = np.maximum(d, -hole)
    d = d + 0.018 * fbm(x, y, z, 3.2, seed, 3)
    return d


TEMPLATES: Dict[str, Callable[..., Any]] = {
    "vase": _vase,
    "bowl": _bowl,
    "mug": _mug,
    "lantern": _lantern,
    "gear": _gear,
    "ring": _ring,
    "medallion": _medallion,
    "heart": _heart,
    "star": _star,
    "rocket": _rocket,
    "robot": _robot,
    "tower": _tower,
    "skull": _skull,
    "planet": _planet,
    "coral": _coral,
    "gyroid": _gyroid,
    "rock": _rock,
    "mushroom": _mushroom,
    "dice": _dice,
    "chess": _chess,
    "bust": _bust,
    "organic": _organic,
}

TEMPLATE_KEYWORDS: List[Tuple[str, List[str]]] = [
    ("vase", ["vase", "urn", "pot", "planter", "bottle", "jug", "pitcher", "amphora"]),
    ("bowl", ["bowl", "dish", "basin"]),
    ("mug", ["mug", "cup", "coffee cup", "teacup"]),
    ("lantern", ["lamp", "lantern", "candle", "sconce", "light"]),
    ("gear", ["gear", "cog", "sprocket", "mechanical", "machine part"]),
    ("ring", ["ring", "band", "jewelry", "jewellery"]),
    ("medallion", ["medallion", "pendant", "coin", "keychain", "keyring", "charm", "badge"]),
    ("heart", ["heart", "valentine"]),
    ("star", ["star", "starburst"]),
    ("rocket", ["rocket", "spaceship", "spacecraft", "missile", "ufo"]),
    ("robot", ["robot", "droid", "android", "mech", "bot"]),
    ("tower", ["castle", "tower", "fortress", "turret", "lighthouse"]),
    ("skull", ["skull", "skeleton", "grim reaper"]),
    ("planet", ["planet", "saturn", "celestial", "world"]),
    ("coral", ["coral", "tree", "branch", "reef", "bonsai", "plant"]),
    ("gyroid", ["gyroid", "lattice", "infill", "cellular"]),
    ("mushroom", ["mushroom", "fungus", "toadstool"]),
    ("dice", ["dice", "d6", "die"]),
    ("chess", ["chess", "pawn"]),
    ("bust", ["bust", "statue", "sculpture", "figure", "person", "human", "head"]),
    ("organic", ["abstract", "organic", "blob", "creature", "dragon", "fox", "cat", "dog", "bird", "monster"]),
]

FLAT_TEMPLATES = {"heart", "star", "medallion", "ring", "gyroid"}


def choose_template(prompt: str) -> Tuple[str, str]:
    text = (prompt or "").lower()
    best_name = "organic"
    best_score = 0
    best_word = ""
    for name, words in TEMPLATE_KEYWORDS:
        score = 0
        matched = ""
        for word in words:
            if re.search(r"\b" + re.escape(word) + r"\b", text):
                score += 2 if " " in word else 1
                matched = word
        if score > best_score:
            best_score = score
            best_name = name
            best_word = matched
    return best_name, best_word


def _sdf_mesh(
    fn: Callable[..., Any],
    resolution: int,
) -> trimesh.Trimesh:
    return expression_mesh(fn, resolution=resolution, bounds=1.14)


def _template_mesh(
    template: str,
    prompt: str,
    quality: str,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    seed = _seed_for(prompt)
    fn = TEMPLATES[template]
    resolution = QUALITY_RESOLUTION.get(quality, 136)
    mesh = _sdf_mesh(lambda x, y, z: fn(x, y, z, seed), resolution)
    mesh = clean_mesh(mesh, fill=True, fix=True, merge=True)
    # Friendly silhouette adjustments from plain-language cues.
    text = prompt.lower()
    if template not in FLAT_TEMPLATES:
        if re.search(r"\btall|slender|stretch(ed)?\b", text):
            mesh.apply_scale((0.9, 0.9, 1.16))
        if re.search(r"\bwide|chunky|squat|stocky\b", text):
            mesh.apply_scale((1.15, 1.15, 0.9))
        if re.search(r"\bthin|slim\b", text):
            mesh.apply_scale((0.9, 0.9, 1.0))
    return mesh, {
        "template": template,
        "seed": seed,
        "resolution": resolution,
        "designer": "procedural",
    }


def _build_with_llm(prompt: str, quality: str) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    if not llm.configured():
        raise UserError(
            "The AI designer needs an OpenAI-compatible language model. Add a base URL and "
            "model in Settings (a local OpenAI-compatible endpoint works too)."
        )
    messages = [
        {"role": "system", "content": LLM_SYSTEM},
        {"role": "user", "content": "Design this object: " + prompt.strip()},
    ]
    response = llm.chat(messages, timeout=150, temperature=0.35)
    data = llm.extract_json(response)
    expression = str(data.get("expression") or "").strip()
    if not expression:
        raise GenerationError("The designer did not return an SDF expression.")
    try:
        validate_llm_expression(expression, resolution=52)
    except Exception as first_error:
        repair_messages = messages + [
            {"role": "assistant", "content": response},
            {
                "role": "user",
                "content": (
                    "That expression failed with: "
                    f"{first_error}. Return a corrected JSON object only. Keep the same "
                    "simplicity and make sure it meets all the rules."
                ),
            },
        ]
        repaired = llm.chat(repair_messages, timeout=150, temperature=0.25)
        data = llm.extract_json(repaired)
        expression = str(data.get("expression") or "").strip()
        validate_llm_expression(expression, resolution=52)
    resolution = QUALITY_RESOLUTION.get(quality, 136)
    fn = llm_expression_fn(expression)
    mesh = expression_mesh(fn, resolution=resolution, bounds=1.14)
    mesh = clean_mesh(mesh, fill=True, fix=True, merge=True)
    return mesh, {
        "template": "llm",
        "seed": _seed_for(prompt),
        "resolution": resolution,
        "designer": "llm",
        "title": str(data.get("title") or "").strip(),
        "notes": str(data.get("notes") or "").strip(),
        "expression": expression,
    }


def llm_expression_fn(expression: str) -> Callable[[Any, Any, Any], Any]:
    from ..sdf import build_expression_fn

    return build_expression_fn(expression)


def build_parametric(
    prompt: str,
    options: Optional[Dict[str, Any]] = None,
    progress: Optional[Callable[[int, str], None]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """Create a printable sculpture from a text prompt.

    Returns the mesh and a metadata dictionary.
    """
    options = options or {}
    prompt = (prompt or "").strip()
    if not prompt:
        raise UserError("Type a description (or speak one) before generating a model.")
    designer = str(options.get("designer") or "procedural")
    quality = str(options.get("quality") or "standard")
    if designer == "llm":
        if progress:
            progress(22, "Asking the designer for a printable form")
        try:
            return _build_with_llm(prompt, quality)
        except Exception as exc:
            if progress:
                progress(30, "Designer fallback: procedural sculptor")
            template, _ = choose_template(prompt)
            mesh, meta = _template_mesh(template, prompt, quality)
            meta["designer"] = "procedural"
            meta["fallback_reason"] = str(exc)
            return mesh, meta
    template, _ = choose_template(prompt)
    if progress:
        progress(24, "Sculpting " + template.replace("_", " "))
    mesh, meta = _template_mesh(template, prompt, quality)
    return mesh, meta


def design_expression(description: str) -> str:
    """Utility used by tests and power users: ask the designer for a raw expression."""
    messages = [
        {"role": "system", "content": LLM_SYSTEM},
        {"role": "user", "content": "Design this object: " + description},
    ]
    data = llm.extract_json(llm.chat(messages, timeout=150, temperature=0.35))
    expression = str(data.get("expression") or "").strip()
    validate_llm_expression(expression)
    return expression
