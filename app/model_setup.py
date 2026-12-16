#!/usr/bin/env python3
"""Check or download the optional local AI models for 3DAI.

Examples:
    app/env/bin/python app/model_setup.py status
    app/env/bin/python app/model_setup.py status --json
    app/env/bin/python app/model_setup.py download depth
    app/env/bin/python app/model_setup.py download clip u2net
    app/env/bin/python app/model_setup.py download --all
    app/env/bin/python app/model_setup.py download --dry-run --all

The native app can also download the same models from Settings -> Local models.
Models are large; Stable Fast 3D is about 4 GB. Nothing is bundled with 3DAI.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from forge import model_setup  # noqa: E402
from forge.util import human_size  # noqa: E402


def _human_bytes(value: int) -> str:
    try:
        return human_size(max(0, int(value)))
    except Exception:
        return f"{value} B"


def _parse(argv: list[str] | None = None) -> argparse.Namespace:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--models-dir",
        default=argparse.SUPPRESS,
        help="Override the model folder for this run.",
    )
    common.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Print JSON output.",
    )
    parser = argparse.ArgumentParser(
        description="Check or download optional local AI models for 3DAI.", parents=[common]
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Show which model files are ready.", parents=[common])
    download = sub.add_parser(
        "download", help="Download missing model files.", parents=[common]
    )
    download.add_argument(
        "components",
        nargs="*",
        help="One or more of: " + ", ".join(model_setup.ORDER),
    )
    download.add_argument("--all", action="store_true", help="Download every component.")
    download.add_argument(
        "--dry-run",
        action="store_true",
        help="Show the file list and sizes without downloading.",
    )
    download.add_argument(
        "--force", action="store_true", help="Download again even if a file exists."
    )
    return parser.parse_args(argv)


def _print_status(summary: dict) -> None:
    print(f"Model folder: {summary.get('root', '')}")
    for item in summary.get("components", []):
        state = "ready" if item.get("ready") else "missing"
        detail = item.get("size") or ""
        if not item.get("ready"):
            missing = ", ".join(item.get("missing") or [])
            detail = f"missing {missing}" if missing else detail
        print(f"  {item.get('title')} ({item.get('id')}): {state} — {detail}")
        if not item.get("ready"):
            print(f"    folder: {item.get('dir')}")
            print(f"    download: {item.get('command')}")


def _print_plan(plan: dict) -> None:
    print(f"{plan.get('title')} ({plan.get('id')}) -> {plan.get('dir')}")
    for item in plan.get("files", []):
        status = "up to date" if item.get("up_to_date") else (
            "present (will replace)" if item.get("present") else "missing"
        )
        size = _human_bytes(int(item.get("size") or 0))
        print(f"  {item.get('name')}: {status}, {size}")
        print(f"    from {item.get('url')}")
        print(f"    to   {item.get('path')}")
    print(f"  download needed: {_human_bytes(int(plan.get('bytes_needed') or 0))}")


def main(argv: list[str] | None = None) -> int:
    args = _parse(argv)
    json_output = bool(getattr(args, "json", False))
    models_dir = getattr(args, "models_dir", None)
    if models_dir:
        os.environ["THREEDAI_MODELS_DIR"] = str(Path(models_dir).expanduser())
    if args.command == "status":
        summary = model_setup.status_summary()
        if json_output:
            print(json.dumps(summary, indent=2))
        else:
            _print_status(summary)
        return 0

    names = list(args.components or [])
    if args.all:
        names = list(model_setup.ORDER)
    if not names:
        print(
            "Choose at least one component: "
            + ", ".join(model_setup.ORDER)
            + " (or --all).",
            file=sys.stderr,
        )
        return 2
    try:
        names = [name.strip().lower() for name in names if name.strip()]
        unknown = [name for name in names if name not in model_setup.COMPONENTS]
        if unknown:
            raise model_setup.DownloadError(
                "Unknown component(s): " + ", ".join(unknown)
            )
    except model_setup.DownloadError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    results = []
    failed = False
    for name in names:
        try:
            if args.dry_run:
                plan = model_setup.download_component(name, dry_run=True)
                if json_output:
                    results.append(plan)
                else:
                    _print_plan(plan)
                continue

            last_text = ""

            def progress(percent: int, text: str) -> None:
                nonlocal last_text
                line = f"[{percent:3d}%] {text}"
                if not json_output:
                    if sys.stdout.isatty():
                        width = max(0, len(last_text) - len(line))
                        sys.stdout.write("\r" + line + " " * width)
                        sys.stdout.flush()
                    elif text != last_text:
                        print(line, flush=True)
                last_text = text if not sys.stdout.isatty() else line

            status = model_setup.download_component(name, progress=progress)
            if not json_output and sys.stdout.isatty():
                sys.stdout.write("\n")
            if json_output:
                results.append(status)
            else:
                state = "ready" if status.get("ready") else "not ready"
                print(f"{status.get('title')}: {state} ({status.get('dir')})")
            if not status.get("ready"):
                failed = True
        except model_setup.DownloadError as exc:
            if json_output:
                results.append({"id": name, "ready": False, "error": str(exc)})
            else:
                print(f"{name}: {exc}", file=sys.stderr)
            failed = True
        except Exception as exc:  # noqa: BLE001 - clear CLI error, no traceback
            if json_output:
                results.append({"id": name, "ready": False, "error": str(exc)})
            else:
                print(f"{name}: {exc}", file=sys.stderr)
            failed = True
    if json_output:
        print(json.dumps(results, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
