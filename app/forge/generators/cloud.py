"""Cloud image-to-3D providers (fal.ai and Replicate)."""
from __future__ import annotations

import io
import base64
import time
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx
import trimesh

from .. import config
from ..errors import GenerationError, UserError
from ..llm import image_data_uri
from ..mesh_ops import load_mesh

MESH_EXTENSIONS = {".glb", ".gltf", ".obj", ".stl", ".ply"}


def _progress(progress: Optional[Callable[[int, str], None]], value: int, message: str) -> None:
    if progress:
        progress(value, message)


def _mesh_urls(value: Any) -> List[str]:
    urls: List[str] = []
    if isinstance(value, str):
        if value.startswith("http") and any(value.lower().split("?")[0].endswith(ext) for ext in MESH_EXTENSIONS):
            urls.append(value)
        elif value.startswith("http") and ".zip" in value.lower().split("?")[0]:
            urls.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            urls.extend(_mesh_urls(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            urls.extend(_mesh_urls(item))
    return urls


def _normalize_url(url: str) -> str:
    if url.startswith("//"):
        return "https:" + url
    if not url.startswith("http"):
        return "https://" + url.lstrip("/")
    return url


def _save_downloaded(response: httpx.Response, destination: Path) -> Path:
    content = response.content
    if not content:
        raise GenerationError("The cloud provider returned an empty file.")
    if content[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                candidates = [
                    name
                    for name in archive.namelist()
                    if Path(name).suffix.lower() in MESH_EXTENSIONS
                ]
                if not candidates:
                    raise GenerationError("The downloaded archive contains no mesh file.")
                # Prefer GLB and the largest mesh in the archive.
                candidates.sort(
                    key=lambda name: (
                        0 if name.lower().endswith(".glb") else 1,
                        -archive.getinfo(name).file_size,
                    )
                )
                member = candidates[0]
                destination = destination.with_suffix(Path(member).suffix)
                with archive.open(member) as source, destination.open("wb") as target:
                    target.write(source.read())
                return destination
        except zipfile.BadZipFile:
            pass
    suffix = Path(response.url.path if hasattr(response, "url") else "").suffix
    if suffix.lower() in MESH_EXTENSIONS:
        destination = destination.with_suffix(suffix)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(content)
    return destination


def _fal_generate(
    image_path: Path,
    workdir: Path,
    progress: Optional[Callable[[int, str], None]],
) -> Tuple[Path, Dict[str, Any]]:
    key = config.secret("fal_key")
    if not key:
        raise UserError("Add a fal.ai API key in Settings, or choose a local engine.")
    endpoint = str(config.value("fal_endpoint") or "fal-ai/trellis").strip().strip("/")
    input_field = "input_image_url" if "hunyuan3d" in endpoint else "image_url"
    data_uri = image_data_uri(str(image_path), max_side=1400)
    headers = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    timeout = httpx.Timeout(connect=30, read=180, write=180, pool=30)
    _progress(progress, 20, "Submitting image to fal.ai")
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(
                f"https://queue.fal.run/{endpoint}",
                headers=headers,
                json={input_field: data_uri},
            )
            if response.status_code in (401, 403):
                raise UserError("fal.ai rejected the API key. Check it in Settings.")
            if response.status_code == 402:
                raise UserError("fal.ai says this account has insufficient credit.")
            response.raise_for_status()
            submission = response.json()
            request_id = submission.get("request_id")
            status_url = _normalize_url(str(submission.get("status_url") or ""))
            response_url = _normalize_url(str(submission.get("response_url") or ""))
            if not status_url or not response_url:
                raise GenerationError("fal.ai did not return polling URLs.")
            deadline = time.time() + 15 * 60
            while time.time() < deadline:
                status_response = client.get(status_url, headers=headers)
                status_response.raise_for_status()
                status = status_response.json()
                state = str(status.get("status") or "").upper()
                if state == "COMPLETED":
                    result_response = client.get(response_url, headers=headers)
                    result_response.raise_for_status()
                    result = result_response.json()
                    urls = _mesh_urls(result)
                    if not urls:
                        raise GenerationError(
                            "fal.ai finished but no mesh URL was found in the result."
                        )
                    download = client.get(urls[0], follow_redirects=True, timeout=300)
                    download.raise_for_status()
                    output = _save_downloaded(download, workdir / "cloud_result.glb")
                    return output, {
                        "provider": "fal.ai",
                        "endpoint": endpoint,
                        "request_id": request_id,
                        "source_url": urls[0],
                    }
                if state in {"FAILED", "ERROR", "CANCELED"}:
                    detail = status.get("error") or status.get("logs") or state
                    raise GenerationError(f"fal.ai generation failed: {detail}")
                _progress(progress, 30, f"fal.ai is working ({state.title() or 'queued'})")
                time.sleep(3.0)
            raise GenerationError("fal.ai took too long to finish (15 minute limit).")
    except httpx.HTTPStatusError as exc:
        snippet = ""
        try:
            snippet = exc.response.text[:500]
        except Exception:
            pass
        raise GenerationError(
            f"fal.ai returned HTTP {exc.response.status_code}. {snippet}"
        ) from exc
    except (GenerationError, UserError):
        raise
    except Exception as exc:
        raise GenerationError(f"fal.ai request failed: {exc}") from exc


def _replicate_upload(client: httpx.Client, image_path: Path, token: str) -> str:
    headers = {"Authorization": f"Bearer {token}"}
    with image_path.open("rb") as handle:
        response = client.post(
            "https://api.replicate.com/v1/files",
            headers=headers,
            files={"file": (image_path.name, handle, "application/octet-stream")},
        )
    if response.status_code in (401, 403):
        raise UserError("Replicate rejected the API token. Check it in Settings.")
    response.raise_for_status()
    data = response.json()
    url = ((data.get("urls") or {}).get("get") or data.get("url") or "").strip()
    if not url:
        raise GenerationError("Replicate did not return an upload URL.")
    return url


def _replicate_generate(
    image_path: Path,
    workdir: Path,
    progress: Optional[Callable[[int, str], None]],
) -> Tuple[Path, Dict[str, Any]]:
    token = config.secret("replicate_token")
    if not token:
        raise UserError("Add a Replicate API token in Settings, or choose a local engine.")
    model = str(config.value("replicate_model") or "firtoz/trellis").strip()
    if not model:
        raise UserError("Set a Replicate model in Settings.")
    timeout = httpx.Timeout(connect=30, read=180, write=180, pool=30)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        with httpx.Client(timeout=timeout) as client:
            _progress(progress, 16, "Uploading image to Replicate")
            image_url = _replicate_upload(client, image_path, token)
            payload = {"input": {"image": image_url}}
            if ":" in model:
                url = "https://api.replicate.com/v1/predictions"
                payload["version"] = model.split(":", 1)[1]
            elif "/" in model:
                url = f"https://api.replicate.com/v1/models/{model}/predictions"
            else:
                raise UserError("The Replicate model must look like owner/name (or a version).")
            response = client.post(url, headers=headers, json=payload)
            if response.status_code in (401, 403):
                raise UserError("Replicate rejected the API token. Check it in Settings.")
            if response.status_code == 402:
                raise UserError("Replicate says this account has insufficient credit.")
            if response.status_code == 404:
                raise UserError(
                    f"Replicate model “{model}” was not found or is not available to this account."
                )
            response.raise_for_status()
            prediction = response.json()
            prediction_id = prediction.get("id")
            poll_url = ((prediction.get("urls") or {}).get("get")) or (
                f"https://api.replicate.com/v1/predictions/{prediction_id}"
            )
            deadline = time.time() + 15 * 60
            while time.time() < deadline:
                poll = client.get(poll_url, headers=headers)
                poll.raise_for_status()
                prediction = poll.json()
                status = str(prediction.get("status") or "").lower()
                if status == "succeeded":
                    urls = _mesh_urls(prediction.get("output"))
                    if not urls:
                        raise GenerationError(
                            "Replicate finished but no mesh URL was found in the output. "
                            "Try a different model."
                        )
                    download = client.get(urls[0], follow_redirects=True, timeout=300)
                    download.raise_for_status()
                    output = _save_downloaded(download, workdir / "cloud_result.glb")
                    return output, {
                        "provider": "replicate",
                        "model": model,
                        "prediction_id": prediction_id,
                        "source_url": urls[0],
                    }
                if status in {"failed", "canceled"}:
                    detail = prediction.get("error") or status
                    raise GenerationError(f"Replicate generation failed: {detail}")
                _progress(progress, 30, f"Replicate is working ({status.title() or 'starting'})")
                time.sleep(3.0)
            raise GenerationError("Replicate took too long to finish (15 minute limit).")
    except httpx.HTTPStatusError as exc:
        snippet = ""
        try:
            snippet = exc.response.text[:500]
        except Exception:
            pass
        raise GenerationError(
            f"Replicate returned HTTP {exc.response.status_code}. {snippet}"
        ) from exc
    except (GenerationError, UserError):
        raise
    except Exception as exc:
        raise GenerationError(f"Replicate request failed: {exc}") from exc


def build_cloud_mesh(
    image_path: str | Path,
    workdir: str | Path,
    options: Optional[Dict[str, Any]] = None,
    progress: Optional[Callable[[int, str], None]] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    options = options or {}
    image_path = Path(image_path)
    workdir = Path(workdir)
    if not image_path.exists():
        raise UserError("Cloud image-to-3D needs an image input.")
    provider = str(options.get("cloud_provider") or config.value("cloud_provider") or "auto")
    fal_key = config.secret("fal_key")
    replicate_token = config.secret("replicate_token")
    if provider == "auto":
        provider = "fal" if fal_key else ("replicate" if replicate_token else "")
    if provider == "fal":
        output, meta = _fal_generate(image_path, workdir, progress)
    elif provider in {"replicate", "rep"}:
        output, meta = _replicate_generate(image_path, workdir, progress)
    else:
        raise UserError(
            "No cloud provider is configured. Add a fal.ai key or Replicate token in Settings, "
            "or use the local relief / procedural engines."
        )
    _progress(progress, 62, "Downloading generated mesh")
    mesh = load_mesh(output)
    if len(mesh.faces) == 0:
        raise GenerationError("The cloud provider returned an unreadable mesh.")
    meta["downloaded_file"] = output.name
    meta["source_format"] = output.suffix.lstrip(".").lower()
    return mesh, meta
