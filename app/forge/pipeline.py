"""Generation and post-processing pipelines."""
from __future__ import annotations

import re
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import trimesh

from . import config, inputs, spatial
from .errors import ForgeError, GenerationError, UserError
from .exporters import ensure_preview_files, export_mesh, export_textured_glb
from .formats import has_texture
from .generators.cloud import build_cloud_mesh
from .generators.command import build_command_mesh
from .generators.parametric import build_parametric
from .generators.relief import build_relief
from .generators import ai3d
from .mesh_ops import (
    clean_mesh,
    decimate_mesh,
    load_mesh,
    make_watertight,
    mesh_report,
    smooth_mesh,
    transform_for_print,
    transform_with_factor,
)
from .options import normalize_options
from .render import render_thumbnail
from .util import now_iso, short_prompt, within

MODE_LABELS = {
    "ai3d": "AI image → 3D",
    "relief": "Photo relief",
    "lithophane": "Lithophane",
    "procedural": "Procedural",
    "designer": "AI designer",
    "cloud": "Cloud AI",
    "command": "Custom engine",
    "import": "Import / convert",
    "convert": "Import / convert",
    "voice": "Voice prompt",
    "auto": "Auto",
}


def _resolve(job_dir: Path, name: str) -> Optional[Path]:
    candidate = (job_dir / name).resolve()
    if not within(job_dir, candidate) or not candidate.exists():
        return None
    return candidate


def _first(inputs_list: List[Dict[str, Any]], kind: str) -> Optional[Dict[str, Any]]:
    for item in inputs_list:
        if item.get("kind") == kind:
            return item
    return None


def _set_input_meta(
    manager: Any, job_id: str, job: Dict[str, Any], kind: str, meta: Dict[str, Any]
) -> None:
    for item in job.get("inputs", []):
        if item.get("kind") == kind and not item.get("meta"):
            item["meta"] = meta
            manager.update(job_id, inputs=job["inputs"])
            return


def _choose_engine(mode: str, has_image: bool, has_video: bool, has_mesh: bool, prompt: str) -> str:
    mode = (mode or "auto").lower()
    if mode in {"text", "shape"}:
        mode = "procedural"
    if mode in {"photo", "image"}:
        mode = "relief"
    if mode in {"3d", "photo3d", "image3d", "mesh3d", "image-3d"}:
        mode = "ai3d"
    if mode in {"convert", "import"}:
        return "import"
    if mode in {"relief", "lithophane", "procedural", "designer", "cloud", "command", "ai3d"}:
        return mode
    if mode == "auto" or mode == "voice":
        wants_flat = bool(
            re.search(
                r"\blithophane|light[- ]?shade|relief|plaque|bas[- ]?relief|engrav|coin|medallion\b",
                prompt or "",
                re.IGNORECASE,
            )
        )
        if has_image:
            if re.search(r"\blithophane|light[- ]?shade\b", prompt or "", re.IGNORECASE):
                return "lithophane"
            if not wants_flat and ai3d.weights_ready():
                return "ai3d"
            return "relief"
        if has_video:
            return "relief"
        if has_mesh:
            return "import"
        return "procedural"
    return "procedural"


def _title_for(prompt: str, engine: str, primary_name: Optional[str]) -> str:
    if prompt.strip():
        return short_prompt(prompt, 82)
    label = MODE_LABELS.get(engine, engine.title())
    if primary_name:
        stem = Path(primary_name).stem.replace("_", " ")
        return f"{label} · {stem}"[:100]
    return label


def _find_preview(job: Dict[str, Any]) -> Optional[str]:
    if job.get("preview"):
        return str(job["preview"])
    for output in job.get("outputs", []):
        if output.get("type") in {"glb", "stl", "obj", "3mf", "ply"}:
            return str(output.get("name"))
    return None


def _load_job_mesh(job: Dict[str, Any], job_dir: Path) -> trimesh.Trimesh:
    name = _find_preview(job)
    if not name:
        raise UserError("This job has no exported mesh to work from.")
    path = _resolve(job_dir, name)
    if not path:
        raise UserError("The job's mesh file is missing.")
    return load_mesh(path)


def run_generation(job_id: str, manager: Any) -> None:
    job = manager.get(job_id)
    if not job:
        return
    job_dir = manager.job_dir(job_id)
    opts = normalize_options(job.get("options") or {}, job.get("mode") or "auto")

    def stage(progress: int, text: str) -> None:
        manager.update(job_id, progress=max(0, min(100, int(progress))), stage=text)

    def log(message: str, level: str = "info") -> None:
        manager.log(job_id, message, level)

    try:
        manager.update(
            job_id,
            status="running",
            stage="Inspecting inputs",
            progress=2,
            started_at=now_iso(),
            error=None,
        )
        manager.log(job_id, "Starting " + MODE_LABELS.get(job.get("mode", "auto"), job.get("mode", "auto")))
        prompt = str(job.get("prompt") or "").strip()
        inputs_list = list(job.get("inputs") or [])

        image_input = _first(inputs_list, "image")
        video_input = _first(inputs_list, "video")
        audio_input = _first(inputs_list, "audio")
        mesh_input = _first(inputs_list, "mesh")
        image_path = _resolve(job_dir, image_input["name"]) if image_input else None
        video_path = _resolve(job_dir, video_input["name"]) if video_input else None
        audio_path = _resolve(job_dir, audio_input["name"]) if audio_input else None
        mesh_path = _resolve(job_dir, mesh_input["name"]) if mesh_input else None

        if image_path and image_input:
            try:
                _set_input_meta(manager, job_id, job, "image", inputs.image_info(image_path))
            except Exception:
                pass

        if audio_path:
            stage(5, "Transcribing voice")
            try:
                transcript = inputs.transcribe_audio(audio_path)
            except Exception as exc:
                # An audio clip can be one reference among several. Only fail when
                # there is nothing else to build from.
                if prompt or image_path or video_path or mesh_path:
                    transcript = ""
                    log(f"Audio reference skipped: {exc}", "warn")
                else:
                    raise UserError(f"Could not read the audio prompt: {exc}") from exc
            else:
                transcript = transcript or ""
            if transcript:
                prompt = (prompt + "\n" + transcript).strip() if prompt else transcript
                manager.update(job_id, prompt=prompt, title=_title_for(prompt, "procedural", None))
                log("Voice prompt transcribed.")
            elif not prompt and not (image_path or video_path or mesh_path):
                raise UserError("No speech was detected and no typed prompt was provided.")

        best_frame: Optional[Path] = None
        if video_path:
            stage(7, "Extracting video keyframes")
            try:
                frames = inputs.extract_video_frames(
                    video_path, job_dir / "in" / "frames", count=opts["video_frames"]
                )
            except Exception as exc:
                raise UserError(f"Could not read this video: {exc}") from exc
            media_frames = []
            for frame in frames["frames"]:
                frame_path = Path(frame["path"])
                relative = frame_path.relative_to(job_dir).as_posix()
                media_frames.append(
                    {
                        "name": relative,
                        "time": round(float(frame.get("time", 0.0)), 2),
                        "kind": "image",
                        "best": bool(frame.get("best")),
                    }
                )
            contact_rel = Path(frames["contact_sheet"]).relative_to(job_dir).as_posix()
            best_rel = Path(frames["best"]).relative_to(job_dir).as_posix()
            best_frame = Path(frames["best"])
            media = {
                "frames": sorted(media_frames, key=lambda item: item.get("time", 0.0)),
                "best_frame": {"name": best_rel, "kind": "image"},
                "contact_sheet": {"name": contact_rel, "kind": "image"},
                "duration": round(float(frames.get("duration") or 0.0), 2),
            }
            manager.update(job_id, media=media)
            if image_path is None:
                image_path = best_frame
                log(f"Using a keyframe at {next(iter([f['time'] for f in frames['frames'] if f.get('best')]), 0)}s.")
            else:
                log("Using the uploaded image as the primary image; video frames are saved as references.")

        if image_path is None and video_path is None and mesh_path is None and not prompt and not audio_path:
            raise UserError(
                "Add an image, video, audio clip, 3D file or prompt before generating."
            )

        engine = _choose_engine(
            str(job.get("mode") or "auto"),
            bool(image_path),
            bool(video_path),
            bool(mesh_path),
            prompt,
        )
        if engine in {"relief", "lithophane"} and not image_path:
            raise UserError("This engine needs an image or video input.")
        if engine == "ai3d" and not image_path:
            raise UserError("AI image-to-3D needs a photo.")
        if engine in {"procedural", "designer"} and not prompt:
            raise UserError("This engine needs a text prompt.")
        if engine == "cloud" and not image_path:
            raise UserError("Cloud image-to-3D needs an image or video input.")
        if engine == "import" and not mesh_path:
            raise UserError("Choose an STL, OBJ, PLY, GLB, 3MF, FBX or BLEND file to import.")
        if engine == "command" and not str(config.value("command_template") or "").strip():
            raise UserError(
                "No custom command is configured. Add one in Settings, or choose another engine."
            )

        manager.update(
            job_id,
            engine=engine,
            title=_title_for(
                prompt,
                engine,
                (mesh_input or image_input or video_input or audio_input or {}).get("original"),
            ),
        )
        manager.log(job_id, f"Engine selected: {MODE_LABELS.get(engine, engine)}.")
        mesh_inputs = [item for item in inputs_list if item.get("kind") == "mesh"]
        image_inputs = [item for item in inputs_list if item.get("kind") == "image"]
        if len(mesh_inputs) > 1 and engine == "import":
            log(f"Converting the first of {len(mesh_inputs)} 3D files; the others are kept as references.")
        if len(image_inputs) > 1 and engine in {"relief", "lithophane", "cloud", "ai3d"}:
            log(f"Using the first of {len(image_inputs)} images; the others are kept as references.")
        if mesh_inputs and engine in {"relief", "lithophane", "cloud", "ai3d"}:
            log("Using the image or video for this engine; the 3D file is kept as a reference.")
        if image_inputs and engine == "import":
            log("Converting the 3D file; the image is kept as a reference.")

        mesh: Optional[trimesh.Trimesh] = None
        meta: Dict[str, Any] = {}
        if engine in {"relief", "lithophane"}:
            stage(18, "Reading the image")
            relief_options = dict(opts)
            relief_options["relief_mode"] = engine
            mesh, meta = build_relief(image_path, relief_options)
            meta["engine"] = engine
        elif engine in {"procedural", "designer"}:
            stage(18, "Sculpting the form")
            mesh, meta = build_parametric(prompt, opts, progress=stage)
            meta["engine"] = engine
            if meta.get("fallback_reason"):
                log("Designer fallback: " + str(meta.get("fallback_reason")), "warn")
        elif engine == "ai3d":
            stage(16, "Reconstructing the subject in 3D")
            if not ai3d.weights_ready():
                raise UserError(
                    "Stable Fast 3D is not installed. Add config.yaml and model.safetensors "
                    f"to {ai3d.model_dir()}, or pick the photo relief engine."
                )
            mesh, meta = ai3d.build_ai3d_mesh(image_path, job_dir, opts, progress=stage)
            meta["engine"] = "ai3d"
            log(f"Local model: {meta.get('model')} on {meta.get('device')}.")
        elif engine == "cloud":
            mesh, meta = build_cloud_mesh(image_path, job_dir, opts, progress=stage)
            meta["engine"] = "cloud"
            provider = meta.get("provider")
            if provider:
                log(f"Cloud provider: {provider}.")
        elif engine == "command":
            stage(16, "Running the custom engine")
            command_input = image_path or mesh_path
            mesh, meta = build_command_mesh(
                command_input,
                job_dir,
                str(config.value("command_template") or ""),
                prompt=prompt,
                progress=stage,
            )
            meta["engine"] = "command"
            if meta.get("output_tail"):
                log((meta["output_tail"] or "")[-2000:])
        else:
            stage(12, "Loading the 3D file")
            if not mesh_path:
                raise UserError("The mesh input is missing.")
            mesh = load_mesh(mesh_path, workdir=job_dir)
            meta = {
                "engine": "import",
                "source_format": mesh_path.suffix.lower().lstrip("."),
                "source_file": mesh_input.get("original") if mesh_input else mesh_path.name,
            }
            try:
                _set_input_meta(manager, job_id, job, "mesh", mesh_report(mesh))
            except Exception:
                pass

        if mesh is None:
            raise GenerationError("No mesh was produced.")
        if len(mesh.faces) == 0:
            raise GenerationError("The generator produced an empty mesh.")

        # Keep a textured copy of a generated mesh before repair or watertight
        # sealing. Voxel sealing removes UVs, so the copy can be exported as an
        # extra source GLB for texture-aware apps while print files stay sealed.
        textured_source: Optional[trimesh.Trimesh] = (
            mesh.copy() if has_texture(mesh) else None
        )

        if opts.get("repair", True):
            stage(62, "Repairing the mesh")
            mesh = clean_mesh(mesh, fill=True, fix=True, merge=True, remove_small=False)
        # Generated meshes (AI 3D, relief, cloud) must be printable. Open or
        # multi-shell model output is sealed automatically with a voxel remesh.
        # Imported 3D files keep their exact geometry unless the user asks for it.
        auto_seal = engine not in {"import"} and not mesh.is_watertight
        if (opts.get("watertight") or auto_seal) and not mesh.is_watertight:
            stage(66, "Solidifying a watertight shell")
            try:
                mesh = make_watertight(mesh, resolution=int(opts.get("voxel_resolution") or 180))
                if auto_seal:
                    log("The generated surface had open edges; sealed it with a voxel remesh for printing.")
                else:
                    log("Mesh solidified with a voxel remesh.")
            except Exception as exc:
                log(f"Watertight remesh skipped: {exc}", "warn")
        if opts.get("smooth"):
            stage(68, f"Smoothing ×{opts['smooth']}")
            mesh = smooth_mesh(mesh, iterations=int(opts["smooth"]))
        if opts.get("decimate") and len(mesh.faces) > int(opts["decimate"]):
            stage(70, f"Decimating to {int(opts['decimate']):,} triangles")
            mesh = decimate_mesh(mesh, int(opts["decimate"]))
            log(f"Decimated to {len(mesh.faces):,} triangles.")

        generated = engine not in {"import"}
        scale_target = opts.get("max_mm")
        scaled = False
        scale_factor = 1.0
        if generated:
            if not scale_target:
                scale_target = float(config.value("default_max_mm") or 120)
            stage(72, "Scaling for printing")
            mesh, factor = transform_for_print(mesh, max_mm=float(scale_target))
            scale_factor = float(factor)
            scaled = True
            meta["scale_factor"] = round(float(factor), 6)
        elif opts.get("resize") and scale_target:
            stage(72, "Scaling for printing")
            mesh, factor = transform_for_print(mesh, max_mm=float(scale_target))
            scale_factor = float(factor)
            scaled = True
            meta["scale_factor"] = round(float(factor), 6)
        else:
            # Keep imported geometry exactly where it was so conversions are lossless.
            if mesh.volume < 0:
                mesh.invert()
        if textured_source is not None and (generated or scaled):
            textured_source = transform_with_factor(textured_source, scale_factor)

        if len(mesh.faces) == 0:
            raise GenerationError("The mesh became empty during post-processing.")
        stage(76, "Checking printability")
        report = mesh_report(mesh)
        try:
            if not mesh.is_watertight:
                trimesh.repair.fill_holes(mesh)
                report = mesh_report(mesh)
        except Exception:
            pass

        formats = list(opts.get("formats") or [])
        stage(80, "Writing 3D files")
        outputs, warnings = export_mesh(
            mesh,
            job_dir / "out",
            formats,
            title=str(job.get("title") or "3DAI model"),
        )
        for warning in warnings:
            log("Export warning: " + warning, "warn")
        preview_name: Optional[str] = None
        for item in outputs:
            item["group"] = "model"
            if item.get("type") == "glb":
                preview_name = item["name"]
        if not preview_name:
            preview_outputs, preview_warnings = ensure_preview_files(
                mesh, job_dir / "out", title=str(job.get("title") or "3DAI model")
            )
            for warning in preview_warnings:
                log("Preview warning: " + warning, "warn")
            for item in preview_outputs:
                item["group"] = "preview"
            outputs.extend(preview_outputs)
            if preview_outputs:
                preview_name = preview_outputs[0]["name"]
        if textured_source is not None and not has_texture(mesh):
            source_output = export_textured_glb(textured_source, job_dir / "out")
            if source_output:
                outputs.append(source_output)
                meta["textured_source"] = source_output["name"]
                log(
                    "Saved the textured source surface as model_textured.glb "
                    "(not watertight) next to the sealed print mesh."
                )
        if not outputs:
            raise GenerationError("No export formats could be written. Check the logs.")
        if not preview_name:
            raise GenerationError("Could not create a GLB preview.")

        thumbnail_name = None
        if opts.get("thumbnail", True):
            stage(88, "Rendering a preview")
            thumb_path = job_dir / "out" / "thumb.png"
            try:
                if render_thumbnail(mesh, thumb_path, width=448):
                    thumbnail_name = thumb_path.relative_to(job_dir).as_posix()
            except Exception as exc:
                log(f"Preview render skipped: {exc}", "warn")

        generator_meta = dict(meta)
        generator_meta["scaled"] = scaled
        generator_meta["scale_target_mm"] = float(scale_target) if scale_target else None
        manager.update(
            job_id,
            status="done",
            stage="Ready",
            progress=100,
            prompt=prompt,
            outputs=outputs,
            preview=preview_name,
            thumbnail=thumbnail_name,
            report=report,
            generator=generator_meta,
            units="millimeters",
            finished_at=now_iso(),
        )
        manager.log(
            job_id,
            f"Done: {len(mesh.faces):,} triangles, {human_extent(report.get('bounds_mm'))}, "
            f"{report.get('volume_cm3', 0)} cm³.",
        )
    except Exception as exc:
        message = str(exc) or exc.__class__.__name__
        if isinstance(exc, (UserError, GenerationError, ForgeError)):
            manager.log(job_id, message, "error")
        else:
            manager.log(job_id, f"Unexpected error: {message}", "error")
            manager.log(job_id, traceback.format_exc()[-3000:], "error")
        manager.update(
            job_id,
            status="error",
            stage="Failed",
            progress=100,
            error=message,
            finished_at=now_iso(),
        )


def human_extent(bounds: Optional[List[float]]) -> str:
    if not bounds:
        return "unknown size"
    try:
        return " × ".join(f"{float(value):g}" for value in bounds) + " mm"
    except Exception:
        return "unknown size"


def run_export(job_id: str, manager: Any, formats: List[str]) -> Dict[str, Any]:
    job = manager.get(job_id)
    if not job:
        raise UserError("Job not found.")
    if job.get("status") != "done":
        raise UserError("Wait for the model to finish before exporting more formats.")
    job_dir = manager.job_dir(job_id)
    mesh = _load_job_mesh(job, job_dir)
    opts = normalize_options({"formats": formats}, "convert")
    outputs, warnings = export_mesh(
        mesh, job_dir / "out", opts["formats"], title=str(job.get("title") or "3DAI model")
    )
    for item in outputs:
        item["group"] = "export"
    for warning in warnings:
        manager.log(job_id, "Export warning: " + warning, "warn")
    manager.append_outputs(job_id, outputs)
    for item in outputs:
        manager.log(job_id, f"Exported {item['label']} ({item['size'] // 1024} KB).")
    return manager.public(manager.get(job_id))


def run_spatial(
    job_id: str,
    manager: Any,
    options: Optional[Dict[str, Any]] = None,
) -> None:
    job = manager.get(job_id)
    if not job:
        return
    if job.get("status") != "done":
        manager.update(job_id, spatial={"status": "error", "error": "Job is not finished."})
        return
    current = job.get("spatial") or {}
    if current.get("status") == "running":
        return
    opts = normalize_options({**((job.get("options") or {})), **(options or {})}, "auto")
    job_dir = manager.job_dir(job_id)
    try:
        manager.update(
            job_id,
            spatial={"status": "running", "stage": "Preparing stereo render", "progress": 2},
        )
        mesh = _load_job_mesh(job, job_dir)

        def progress(percent: int, text: str) -> None:
            manager.update(
                job_id,
                spatial={
                    "status": "running",
                    "stage": text,
                    "progress": int(percent),
                },
            )

        outputs, report = spatial.create_spatial_pack(
            mesh, job_dir / "out", opts, progress=progress, return_report=True
        )
        for item in outputs:
            item["group"] = "spatial"
        manager.append_outputs(job_id, outputs)
        warnings = list(report.get("warnings") or [])
        for warning in warnings:
            manager.log(job_id, "Spatial warning: " + warning, "warn")
        manager.update(
            job_id,
            spatial={
                "status": "done",
                "stage": "Spatial export ready" if not warnings else "Spatial export ready with warnings",
                "progress": 100,
                "width": report.get("width", opts["spatial_width"]),
                "separation": report.get("separation_percent", opts["spatial_separation"]),
                "baseline_mm": report.get("baseline_mm"),
                "fov_deg": report.get("fov_deg"),
                "disparity_adjustment": report.get("disparity_adjustment_percent"),
                "video": report.get("video_status"),
                "photo": report.get("photo_status"),
                "flat": report.get("flat_status"),
                "video_file": report.get("video_file"),
                "photo_file": report.get("photo_file"),
                "warnings": warnings,
                "diagnostics": report.get("diagnostics"),
                "files": [item["name"] for item in outputs],
            },
        )
        parts = [
            label
            for label, status in (
                ("Apple spatial video", report.get("video_status")),
                ("Apple spatial photo", report.get("photo_status")),
                ("flat stereo pack", report.get("flat_status")),
            )
            if status == "ready"
        ]
        manager.log(
            job_id,
            f"Spatial export created ({len(outputs)} files: {', '.join(parts) or 'none'})."
            + (f" {len(warnings)} warning(s)." if warnings else ""),
            "info" if not warnings else "warn",
        )
    except Exception as exc:
        message = str(exc) or exc.__class__.__name__
        manager.log(job_id, "Spatial export failed: " + message, "error")
        if not isinstance(exc, (UserError, ForgeError)):
            manager.log(job_id, traceback.format_exc()[-2500:], "error")
        error_state = {"status": "error", "stage": "Spatial export failed", "error": message}
        diagnostics = getattr(exc, "diagnostics", None)
        if diagnostics:
            error_state["diagnostics"] = diagnostics
        manager.update(job_id, spatial=error_state)
