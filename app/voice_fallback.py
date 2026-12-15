#!/usr/bin/env python3
"""Offline speech-to-text fallback for 3DAI voice prompts.

This helper is called by the engine's `transcribe_cmd` fallback. It uses
faster-whisper (CTranslate2) on the CPU, needs no API key and, once the model
is downloaded, needs no network connection. The transcript is printed to
stdout; all diagnostics go to stderr so the engine receives clean text.

Install the optional Python package once (inside the engine environment):

    app/env/bin/python -m pip install -r app/requirements-voice.txt

Download the model once while online (default: base multilingual, ~145 MB):

    app/env/bin/python app/voice_fallback.py --download

Example transcribe command for Settings -> Voice & transcription:

    "<engine>/env/bin/python" "<engine>/voice_fallback.py" {input}

Environment overrides:
    THREEDAI_VOICE_MODEL          model name (default: base)
    THREEDAI_VOICE_MODEL_DIR      cache folder (default: ~/Library/Application Support/3DAI/models/faster-whisper)
    THREEDAI_VOICE_LANGUAGE       language code such as en; empty = auto-detect
    THREEDAI_VOICE_ALLOW_DOWNLOAD set to 1 to allow a model download at run time
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

DEFAULT_MODEL = os.environ.get("THREEDAI_VOICE_MODEL", "base")


def default_model_dir() -> Path:
    """Where downloaded model files live. Kept out of the project folder."""
    raw = os.environ.get("THREEDAI_VOICE_MODEL_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / "Library" / "Application Support" / "3DAI" / "models" / "faster-whisper"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Transcribe a WAV file offline with faster-whisper and print the text."
    )
    parser.add_argument("audio", nargs="?", help="Path to the audio file to transcribe")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="faster-whisper model name (default: base)")
    parser.add_argument(
        "--model-dir",
        default=str(default_model_dir()),
        help="Folder that stores downloaded models",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Allow downloading the model once; with no audio file, only prepare the model",
    )
    parser.add_argument(
        "--language",
        default=os.environ.get("THREEDAI_VOICE_LANGUAGE", "").strip(),
        help="Spoken language code such as en (default: auto-detect; use en for *.en models)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.download and not args.audio:
        parser.error("an audio file path is required (or use --download to prepare the model)")

    try:
        from faster_whisper import WhisperModel
    except Exception as exc:  # pragma: no cover - depends on the user's environment
        print(
            "faster-whisper is not installed in this Python environment. "
            "Install it with: app/env/bin/python -m pip install -r app/requirements-voice.txt "
            f"({exc})",
            file=sys.stderr,
        )
        return 2

    model_dir = Path(args.model_dir).expanduser()
    try:
        model_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        print(f"Could not create the model folder {model_dir}: {exc}", file=sys.stderr)
        return 3

    allow_download = bool(args.download) or os.environ.get("THREEDAI_VOICE_ALLOW_DOWNLOAD", "") == "1"
    started = time.time()
    try:
        model = WhisperModel(
            args.model,
            device="cpu",
            compute_type="int8",
            download_root=str(model_dir),
            local_files_only=not allow_download,
        )
    except Exception as exc:
        print(
            f"Could not load the faster-whisper model '{args.model}' from {model_dir}. "
            "Run once while online to fetch it:\n"
            f'  app/env/bin/python app/voice_fallback.py --download --model "{args.model}"\n'
            f"Details: {exc}",
            file=sys.stderr,
        )
        return 4

    if args.download and not args.audio:
        print(f"Model '{args.model}' is ready in {model_dir}.")
        return 0

    audio = Path(args.audio).expanduser()
    if not audio.is_file():
        print(f"Audio file not found: {audio}", file=sys.stderr)
        return 5
    if audio.stat().st_size <= 44:
        print("The audio file is empty.", file=sys.stderr)
        return 6

    options = {"beam_size": 5, "vad_filter": False}
    if args.language:
        options["language"] = args.language
    try:
        segments, info = model.transcribe(str(audio), **options)
        text = " ".join(segment.text.strip() for segment in segments if segment.text.strip()).strip()
    except Exception as exc:
        print(f"faster-whisper could not transcribe this audio: {exc}", file=sys.stderr)
        return 7

    if not text:
        print("No speech was recognized in the audio.", file=sys.stderr)
        return 8
    detected = getattr(info, "language", "") or args.language or "auto"
    print(
        f"Transcribed {audio.name} with faster-whisper '{args.model}' "
        f"(language {detected}, {time.time() - started:.1f}s).",
        file=sys.stderr,
    )
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
