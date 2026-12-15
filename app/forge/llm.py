"""OpenAI-compatible language model helpers (never logs secrets)."""
from __future__ import annotations

import base64
import io
import json
import re
from typing import Any, Dict, List, Optional

import httpx
from PIL import Image

from . import config


class LLMError(RuntimeError):
    pass


def _base_url() -> str:
    base = str(config.value("llm_base_url") or "").rstrip("/")
    if not base:
        raise LLMError("No LLM base URL is configured.")
    return base


def configured() -> bool:
    base = str(config.value("llm_base_url") or "").strip()
    key = config.secret("llm_api_key")
    # Ollama and other local servers may legitimately run without a key.
    return bool(base) and (bool(key) or "localhost" in base or "127.0.0.1" in base)


def chat(
    messages: List[Dict[str, Any]],
    model: Optional[str] = None,
    timeout: int = 120,
    temperature: float = 0.4,
) -> str:
    base = _base_url()
    key = config.secret("llm_api_key")
    model = model or str(config.value("llm_model") or "gpt-4o-mini")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(f"{base}/chat/completions", headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.HTTPStatusError as exc:
        snippet = ""
        try:
            snippet = exc.response.text[:600]
        except Exception:
            pass
        raise LLMError(
            f"The language model returned HTTP {exc.response.status_code}. {snippet}"
        ) from exc
    except Exception as exc:
        raise LLMError(f"Could not reach the language model: {exc}") from exc
    try:
        choice = data["choices"][0]
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(item.get("text", ""))
                elif isinstance(item, str):
                    parts.append(item)
            content = "".join(parts)
        if not content:
            content = choice.get("text")
        if not content:
            raise LLMError("The language model returned an empty response.")
        return str(content).strip()
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError("The language model returned an unexpected response.") from exc


def extract_json(text: str) -> Dict[str, Any]:
    """Extract the first JSON object from a model response."""
    if not text:
        raise LLMError("Empty model response.")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        value = json.loads(cleaned)
        if isinstance(value, dict):
            return value
    except Exception:
        pass
    start = text.find("{")
    if start < 0:
        raise LLMError("The model did not return JSON.")
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                snippet = text[start : index + 1]
                try:
                    value = json.loads(snippet)
                    if isinstance(value, dict):
                        return value
                except Exception:
                    pass
                break
    raise LLMError("The model response did not contain valid JSON.")


def image_data_uri(path: str, max_side: int = 1200, quality: int = 90) -> str:
    from PIL import ImageOps

    image = Image.open(path)
    image = ImageOps.exif_transpose(image)
    if image.mode not in ("RGB", "L"):
        if image.mode in ("RGBA", "LA") or "transparency" in image.info:
            background = Image.new("RGBA", image.size, (255, 255, 255, 255))
            image = Image.alpha_composite(background, image.convert("RGBA")).convert("RGB")
        else:
            image = image.convert("RGB")
    image.thumbnail((max_side, max_side), Image.LANCZOS)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=quality)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{encoded}"


def describe_image(path: str, context: str = "") -> str:
    if not configured():
        raise LLMError("No vision language model is configured.")
    uri = image_data_uri(path)
    model = str(config.value("llm_vision_model") or config.value("llm_model") or "gpt-4o-mini")
    prompt = (
        "Write a short, concrete prompt (one or two sentences) that a 3D model generator "
        "could use to recreate the subject in this image. Describe form, proportions and "
        "surface character; do not mention the image or photography. If it is an object, "
        "name it. If it is abstract, describe the shapes."
    )
    if context:
        prompt += " Extra context from the user: " + context[:800]
    content = [
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": uri}},
    ]
    return chat(
        [{"role": "user", "content": content}],
        model=model,
        timeout=120,
        temperature=0.5,
    )
