"""Bring-your-own local engine.

The command template receives shell-quoted values for {input}, {output}, {prompt}
and {jobdir}. A mesh must appear at {output}; if the command writes a mesh elsewhere
inside the job folder, the newest mesh is picked up automatically.
"""
from __future__ import annotations

import shlex
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import trimesh

from ..errors import GenerationError, UserError
from ..mesh_ops import load_mesh
from ..util import render_template, run_process

MESH_SUFFIXES = {".glb", ".gltf", ".obj", ".stl", ".ply", ".3mf"}


def _newest_mesh(directory: Path, since: float) -> Optional[Path]:
    candidates = []
    for path in directory.rglob("*"):
        if path.suffix.lower() in MESH_SUFFIXES and path.is_file():
            try:
                if path.stat().st_mtime >= since - 5:
                    candidates.append(path)
            except Exception:
                continue
    if not candidates:
        return None
    candidates.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return candidates[0]


def build_command_mesh(
    input_path: Optional[str | Path],
    workdir: str | Path,
    template: str,
    prompt: str = "",
    progress: Optional[Callable[[int, str], None]] = None,
    timeout: int = 1800,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    template = (template or "").strip()
    if not template:
        raise UserError(
            "No custom command is configured. Add a command template in Settings to use your "
            "own local generator."
        )
    workdir = Path(workdir)
    output_path = workdir / "out" / "command_result.glb"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if progress:
        progress(18, "Running your local generator")
    values = {
        "input": shlex.quote(str(input_path) if input_path else ""),
        "output": shlex.quote(str(output_path)),
        "prompt": shlex.quote(prompt or ""),
        "jobdir": shlex.quote(str(workdir)),
    }
    command = render_template(template, values)
    started = time.time()
    try:
        proc = run_process(command, cwd=workdir, timeout=timeout, shell=True)
    except Exception as exc:
        raise GenerationError(f"The custom command could not run: {exc}") from exc
    tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-20:]
    meta = {
        "command": template,
        "returncode": proc.returncode,
        "output_tail": "\n".join(tail),
    }
    if proc.returncode != 0:
        raise GenerationError(
            "The custom command exited with code "
            f"{proc.returncode}:\n" + ("\n".join(tail) or "no output")
        )
    candidate = output_path if output_path.exists() and output_path.stat().st_size > 0 else None
    if candidate is None:
        candidate = _newest_mesh(workdir, started)
    if candidate is None:
        raise GenerationError(
            "The custom command finished but no mesh file was found. Write the result to "
            "{output}."
        )
    if progress:
        progress(55, "Reading output from your generator")
    mesh = load_mesh(candidate)
    if len(mesh.faces) == 0:
        raise GenerationError("The custom command produced an empty mesh.")
    meta["output_file"] = str(candidate.relative_to(workdir)) if candidate.is_relative_to(workdir) else candidate.name
    meta["mode"] = "command"
    return mesh, meta
