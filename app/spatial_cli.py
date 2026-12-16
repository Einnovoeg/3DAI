#!/usr/bin/env python3
"""Export Apple spatial video, spatial photo and a flat stereo pack from a 3D model.

Examples:
    python spatial_cli.py --input model.stl --output out/spatial-export
    python spatial_cli.py --input model.glb --output out/spatial-export --seconds 3 --no-flat --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import spatial  # noqa: E402
from forge.errors import ForgeError  # noqa: E402
from forge.mesh_ops import load_mesh  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Create an Apple spatial video (MV-HEVC stereo-tagged .mov), an Apple spatial photo "
            "(stereo HEIC) and/or a flat stereo fallback pack from a 3D model."
        )
    )
    parser.add_argument("--input", "-i", required=True, help="Input 3D model (STL, OBJ, PLY, GLB, glTF, 3MF, USDZ, ...).")
    parser.add_argument("--output", "-o", required=True, help="Output folder for the spatial files.")
    parser.add_argument("--width", type=int, default=900, help="Eye image width in pixels, 320-1600 (default 900).")
    parser.add_argument("--separation", type=float, default=3.5, help="Stereo separation as percent of model size, 0.2-12 (default 3.5).")
    parser.add_argument("--seconds", type=float, default=2.0, help="Spatial video duration in seconds, 0.5-10 (default 2).")
    parser.add_argument("--fps", type=int, default=30, help="Spatial video frame rate, 10-60 (default 30).")
    parser.add_argument(
        "--disparity-adjustment",
        type=float,
        default=2.0,
        help="Horizontal disparity adjustment in percent, -10 to 10 (default 2).",
    )
    parser.add_argument(
        "--video",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write the Apple MV-HEVC spatial video (macOS 15+; default enabled).",
    )
    parser.add_argument(
        "--photo",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write the Apple stereo HEIC spatial photo (default enabled).",
    )
    parser.add_argument(
        "--flat",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write the flat fallback pack (left/right, depth, disparity, SBS MP4, cross-eye, anaglyph, MPO; default enabled).",
    )
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    input_path = Path(args.input).expanduser().resolve()
    output_dir = Path(args.output).expanduser().resolve()
    if not input_path.is_file():
        message = f"Input model not found: {input_path}"
        print(json.dumps({"ok": False, "error": message}) if args.json else message, file=sys.stderr)
        return 2
    options = {
        "spatial_width": args.width,
        "spatial_separation": args.separation,
        "spatial_video_seconds": args.seconds,
        "spatial_video_fps": args.fps,
        "spatial_disparity_adjustment": args.disparity_adjustment,
        "spatial_video": args.video,
        "spatial_photo": args.photo,
        "spatial_flat": args.flat,
    }
    try:
        mesh = load_mesh(input_path)
        outputs, report = spatial.create_spatial_pack(
            mesh, output_dir, options, return_report=True
        )
    except ForgeError as exc:
        payload = {
            "ok": False,
            "error": str(exc),
            "diagnostics": getattr(exc, "diagnostics", None),
        }
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
        else:
            print("Spatial export failed: " + str(exc), file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        payload = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"}
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
        else:
            print("Spatial export failed: " + str(exc), file=sys.stderr)
        return 1
    if args.json:
        print(
            json.dumps(
                {"ok": True, "output": str(output_dir), "files": outputs, "report": report},
                indent=2,
                default=str,
            )
        )
    else:
        print(f"Spatial export written to {output_dir} ({len(outputs)} files)")
        for item in outputs:
            print(f"  {item['label']}: {output_dir.parent / item['name']} ({item['size']} bytes)")
        print(
            "  Video: "
            + str(report.get("video_status"))
            + " · Photo: "
            + str(report.get("photo_status"))
            + " · Flat: "
            + str(report.get("flat_status"))
        )
        for warning in report.get("warnings") or []:
            print("  Warning: " + str(warning))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
