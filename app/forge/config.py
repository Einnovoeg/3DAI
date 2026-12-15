"""Configuration and capability detection.

Secrets live in app/data/config.json (mode 600) or in environment variables.
The HTTP API never returns secret values.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from .util import (
    CONFIG_PATH,
    DATA_DIR,
    atomic_write_json,
    find_binary,
    find_blender,
    probe_blender,
    read_json,
)

DEFAULT_CONFIG: Dict[str, Any] = {
    "fal_key": "",
    "fal_endpoint": "fal-ai/trellis",
    "replicate_token": "",
    "replicate_model": "firtoz/trellis",
    "cloud_provider": "auto",
    "llm_base_url": "https://api.openai.com/v1",
    "llm_api_key": "",
    "llm_model": "gpt-4o-mini",
    "llm_vision_model": "gpt-4o-mini",
    "transcribe_model": "whisper-1",
    "transcribe_cmd": "",
    "command_template": "",
    "sf3d_dir": "",
    "sf3d_clip_file": "",
    "sf3d_device": "auto",
    "depth_dir": "",
    "depth_device": "auto",
    "default_max_mm": 120,
    "default_quality": "standard",
}

SECRET_KEYS = {"fal_key", "replicate_token", "llm_api_key"}
ALLOWED_KEYS = set(DEFAULT_CONFIG.keys())

ENV_SECRETS = {
    "fal_key": ("FAL_KEY", "FAL_API_KEY"),
    "replicate_token": ("REPLICATE_API_TOKEN", "REPLICATE_API_KEY"),
    "llm_api_key": ("OPENAI_API_KEY", "FORGE_LLM_KEY"),
}
ENV_VALUES = {
    "llm_base_url": ("OPENAI_BASE_URL", "FORGE_LLM_BASE_URL"),
}


def _load_raw() -> Dict[str, Any]:
    loaded = read_json(CONFIG_PATH, {}) or {}
    if not isinstance(loaded, dict):
        loaded = {}
    merged = dict(DEFAULT_CONFIG)
    for key in ALLOWED_KEYS:
        if key in loaded:
            merged[key] = loaded[key]
    return merged


def get_config() -> Dict[str, Any]:
    return _load_raw()


# Settings that must stay inside a safe range or a fixed choice list. These
# guards stop a malformed config request from crashing the engine later.
NUMERIC_LIMITS: Dict[str, tuple[int, int]] = {
    "default_max_mm": (10, 1000),
}
ENUM_SETTINGS: Dict[str, set[str]] = {
    "default_quality": {"draft", "standard", "high", "ultra"},
    "sf3d_device": {"auto", "cpu"},
    "depth_device": {"auto", "cpu"},
}


def _clean_setting(key: str, value: Any) -> Any:
    """Coerce one non-secret setting into a safe value, or drop it (None)."""
    if key in NUMERIC_LIMITS:
        try:
            number = int(float(value))
        except (TypeError, ValueError):
            return None
        low, high = NUMERIC_LIMITS[key]
        return max(low, min(high, number))
    if key in ENUM_SETTINGS:
        text = str(value or "").strip().lower()
        return text if text in ENUM_SETTINGS[key] else None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    if value is None:
        return ""
    text = str(value)
    limit = 20000 if key in {"command_template", "transcribe_cmd"} else 2000
    return text[:limit]


def save_config(updates: Dict[str, Any]) -> Dict[str, Any]:
    config = _load_raw()
    for key, value in updates.items():
        if key not in ALLOWED_KEYS:
            continue
        if key in SECRET_KEYS:
            if value is None:
                config[key] = ""
            elif isinstance(value, str):
                # An empty string clears the key; otherwise replace it.
                config[key] = value.strip()[:4000]
        else:
            cleaned = _clean_setting(key, value)
            if cleaned is not None:
                config[key] = cleaned
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_json(CONFIG_PATH, config)
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except Exception:
        pass
    return config


def secret(name: str) -> str:
    env_names = ENV_SECRETS.get(name, ())
    for env_name in env_names:
        value = os.environ.get(env_name)
        if value:
            return value
    return str(_load_raw().get(name) or "").strip()


def value(name: str) -> Any:
    for env_name in ENV_VALUES.get(name, ()):
        env_value = os.environ.get(env_name)
        if env_value:
            return env_value
    return _load_raw().get(name, DEFAULT_CONFIG.get(name))


def is_local_base_url(base: str) -> bool:
    """True when an OpenAI-compatible base URL points at this machine or LAN."""
    host = (urlparse(base).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"} or host.startswith("127.") or host.endswith(".local")


def transcription_status() -> Dict[str, Any]:
    """Describe the speech-to-text fallback shown in Settings.

    Order matches inputs.transcribe_audio: a local command first, then an
    OpenAI-compatible endpoint from llm_base_url with llm_api_key (or any local
    URL without a key). Secret values are never included in this result.
    """
    custom = str(value("transcribe_cmd") or "").strip()
    base = str(value("llm_base_url") or "").rstrip("/")
    key = secret("llm_api_key")
    model = str(value("transcribe_model") or "whisper-1")
    if custom:
        missing = "{input}" not in custom
        return {
            "ready": not missing,
            "mode": "command",
            "message": (
                "Fallback not ready: the local transcription command must contain {input}."
                if missing
                else "Fallback ready: local transcription command."
            ),
        }
    if base and (key or is_local_base_url(base)):
        return {
            "ready": True,
            "mode": "api",
            "message": f"Fallback ready: {base} (model {model}).",
        }
    if base and not key:
        return {
            "ready": False,
            "mode": "none",
            "message": "Fallback not set: add an LLM API key for the endpoint (or a local server URL), or add a local transcription command.",
        }
    return {
        "ready": False,
        "mode": "none",
        "message": "Fallback not set: add a local transcription command or an LLM API key.",
    }


def public_config() -> Dict[str, Any]:
    config = _load_raw()
    public: Dict[str, Any] = {}
    for key in ALLOWED_KEYS:
        if key in SECRET_KEYS:
            configured = bool(secret(key))
            public[key + "_set"] = configured
        else:
            public[key] = config.get(key)
    public["llm_api_key_set"] = bool(secret("llm_api_key"))
    public["fal_key_set"] = bool(secret("fal_key"))
    public["replicate_token_set"] = bool(secret("replicate_token"))
    public["config_path"] = str(CONFIG_PATH)
    return public


def capabilities() -> Dict[str, Any]:
    heif = False
    try:
        import pillow_heif  # noqa: F401

        heif = True
    except Exception:
        heif = False
    blender_path = find_blender()
    blender_ready, blender_error = probe_blender(blender_path)
    try:
        from .generators.ai3d import availability as ai3d_availability

        ai3d = ai3d_availability()
    except Exception as exc:  # pragma: no cover - defensive
        ai3d = {"ready": False, "dir": "", "clip": "", "reason": str(exc)}
    try:
        from . import depth as depth_module

        depth_status = depth_module.status()
    except Exception as exc:  # pragma: no cover - defensive
        depth_status = {"ready": False, "weights": "", "dir": "", "reason": str(exc)}
    return {
        "python": sys.version.split()[0],
        "ffmpeg": bool(find_binary("ffmpeg")),
        "ffprobe": bool(find_binary("ffprobe")),
        "blender": blender_path or "",
        "blender_ready": blender_ready,
        "blender_error": blender_error,
        "cloudflared": bool(find_binary("cloudflared")),
        "heif": heif,
        "platform": sys.platform,
        "cpus": os.cpu_count() or 1,
        "ai3d": ai3d,
        "depth": depth_status,
        "transcription": transcription_status(),
    }


def default_engine_for(has_image: bool, has_mesh: bool, has_audio: bool, has_video: bool) -> str:
    if has_mesh:
        return "import"
    if has_audio:
        return "voice"
    if has_image:
        try:
            from .generators.ai3d import weights_ready

            if weights_ready():
                return "ai3d"
        except Exception:
            pass
        return "relief"
    if has_video:
        return "relief"
    return "procedural"
