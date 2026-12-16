# 3DAI

**Any input. One printable object.**

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-support%203DAI-f0a45e?logo=buy-me-a-coffee&logoColor=white)](https://buymeacoffee.com/einnovoeg)

3DAI turns a **typed prompt, a voice prompt, a photo, a video, an audio clip or an existing 3D file** into a 3D object you can print or edit in Blender and other 3D tools. It checks the mesh for printing, previews it in 3D, converts between common 3D formats, renders flat stereo views and real Apple spatial video and spatial photo exports, and opens the model in VR.

There are two ways to run it:

- **3DAI for macOS** — a native SwiftUI app that drives the Python geometry engine over a private local pipe. No browser, no local server, no open ports.
- **3DAI Web Studio** — a three.js / PWA studio served by the local engine. Use it for development, on phones and tablets (view-only), in VR headsets over an optional tokenized tunnel, or through Pinokio on macOS, Windows and Linux.

Everything runs on your computer. Files, models and API keys stay local. Cloud engines are optional and only run when you add your own key.

---

## Features

| Input | What 3DAI makes |
| --- | --- |
| Text prompt | A printable procedural sculpture from a local library of 22 forms (vase, planter, gear, medallion, ring, bowl, cup, box, robot, chess piece, tower, planet, molecule, lattice, coral, abstract blob, table, bust, trophy and more), or an AI-designed signed-distance shape. |
| Voice | In the native macOS app, **Speak** uses Apple Speech live and falls back to the recorded WAV through a local transcription command or an OpenAI-compatible `/audio/transcriptions` endpoint. In the Web Studio, dictated with the Web Speech API (or recorded and sent to the same engine fallback). |
| Image | A relief plaque, a lithophane, or a full textured 3D mesh with the local Stable Fast 3D engine. |
| Video | Keyframes are extracted with ffmpeg, the best frame is chosen automatically, then it becomes a photo relief or a local AI model. The extracted frames and contact sheet are shown in Library / Web Studio. |
| Audio | Transcribed, then treated as a typed prompt. |
| STL / OBJ / PLY / GLB / glTF / 3MF / AMF / OFF / X3D / USDZ / USDA / USDC / DAE / FBX / BLEND | Imported, repaired, optionally solidified and rescaled, then converted to any supported format. |

**Export formats (16):** binary STL, ASCII STL, OBJ, PLY, GLB, glTF, 3MF, AMF, OFF, X3D, USDZ, USDA, and — when Blender is installed — USDC, DAE, FBX and BLEND. Print files use millimetres and Z-up; GLB/glTF/X3D use metres and Y-up; USDZ/USDA/USDC use Y-up with a 1 mm stage unit. GLB and glTF embed their buffers and images so the file is self-contained. Textured GLB/glTF imports keep their image; STL, 3MF, AMF, OBJ, PLY, OFF and X3D do not carry image textures.

**Apple spatial export (and flat stereo fallback):** the Spatial export renders your 3D model as a stereo pair, then writes a real **Apple spatial video** (`spatial_video.mov`, stereo-tagged MV-HEVC in a QuickTime container) and a real **stereo HEIC spatial photo** (`spatial_photo.heic` with a HEIF `ster` stereo group, camera intrinsics/extrinsics and disparity metadata) using a small Swift helper (`app/spatial_export.swift`, compiled automatically on first use). Readback verification is written to `spatial_verification.json`; a manifest lists every verified file. The flat fallback pack stays available alongside or instead of the Apple files: left/right PNGs, depth map, geometric disparity map, side-by-side JPG and MP4, cross-eye JPG, red/cyan anaglyph and a two-frame MPO. These are renders of the model, not camera captures: baseline comes from the model's largest dimension × separation, the field of view is 32°, and disparity defaults to +2%.

Spatial export requirements: macOS 15 or newer for the MV-HEVC spatial video, macOS 14 or newer for the HEIC photo, Apple Silicon with HEVC hardware decode, and Xcode command-line tools (`swiftc`) on first use (the helper compiles to `app/bin/spatial_export`, which is not committed). The flat side-by-side MP4 needs `ffmpeg`/`ffprobe`. This pass verified both Apple formats by AVFoundation/ImageIO readback on macOS 27.3 arm64; older macOS versions and Intel Macs are untested. If a requested Apple format cannot be written, 3DAI publishes only verified files, keeps the flat fallback if enabled, records the exact error in `spatial_diagnostics.json` and job warnings, and fails clearly if nothing verified was produced.

**Player verification (macOS 27.3, Apple Silicon):** QuickTime Player 10.5 opens `spatial_video.mov` (900×900, 2.0 s) and plays it from 0 to 2.0 s. Its **View → Spatial Video** menu is enabled only for the spatial MOV (it is disabled for a normal H.264 MP4 and for the flat side-by-side MP4). **Display as Spatial Video** switches to a both-eyes side-by-side window; **Both Eyes Side by Side**, **Left Eye** and **Right Eye** then become enabled (selecting **Right Eye** switched to a single-eye 900×900 view), and toggling **Display as Spatial Video** off returns to the single 900×900 view. On a 2D Mac display QuickTime shows both eyes side by side in this mode, not head-tracked stereo. Preview 11.0 opens `spatial_photo.heic` as a two-page document showing the two eye images as pages 1 and 2, but its spatial preview stays hidden on this Mac (`mvdAvailable=0` in Preview's log). Photos 12.0, tested in an isolated temporary library, imports the HEIC and records it as `subtype: spatial media` with depth data and displays the photo correctly, but no interactive spatial view is available on this 2D Mac (its Explore control is disabled). Head-tracked stereo playback on Vision Pro, iPhone or a compatible spatial display was not tested.

**Print check:** watertightness, connected bodies, millimetre size, volume, triangle count, winding consistency, downward-facing area and warnings. It does not guarantee a print — supports, orientation, wall thickness and material still matter.

**3D preview and VR:** SceneKit preview in the macOS app; three.js preview and WebXR in the Web Studio.

---

## Install 3DAI for macOS (native app)

Requirements:

- macOS 14 or newer on Apple Silicon (spatial video needs macOS 15 or newer; Intel works, but local AI engines are much slower and spatial export was not tested on Intel)
- Xcode 16+ (with command-line tools)
- [xcodegen](https://github.com/yonaskolb/XcodeGen) (`brew install xcodegen`)
- Python 3.10–3.12 (3.12 was used for testing)

```bash
git clone https://github.com/Einnovoeg/3DAI.git
cd 3DAI/app
python3 -m venv env
env/bin/pip install -r requirements.txt
env/bin/pip install -r requirements-desktop.txt   # optional: app window for desktop.py
cd ../native
./build.sh
open build/Build/Products/Release/3DAI.app
```

The built app looks for the engine folder (`app/worker.py`) in this order: the folder chosen in **Settings → Engine folder**, the `FORGE_ENGINE` environment variable, `3DAI.app/Contents/Resources/engine`, an `engine/` folder next to the app, every parent folder of the app bundle (this finds `app/` when the app is built inside `native/build`), then `~/3DAI/app` and `~/Projects/3DAI/app`.

The native app uses these tabs:

- **Studio** — drop photos, video, audio or 3D files, type or dictate a prompt, pick an engine, detail, size and export formats, then generate (`⌘↩`).
- **Library** — 3D preview, print report, video frames and contact sheet when a video was used, extra exports, Apple spatial export (MV-HEVC spatial video, stereo HEIC photo and optional flat stereo fallback), files, logs and delete.
- **Convert** — any of the 16 supported 3D formats in, any format out.
- **Settings** — engine folder, job data folder, local model paths, status and **Download** buttons for optional local models, optional AI/cloud keys, and **Voice & transcription** fallback settings.

Closing the last window quits the app and stops the Python worker.

### Voice prompts (native macOS app)

1. Open **Studio** and click **Speak**. Grant **Microphone** and **Speech Recognition** access when macOS asks.
2. Speak the prompt, then click **Speak** again to stop. A small level bar shows microphone input.
3. Apple Speech fills the prompt live when it is available (on-device when the Mac supports it; no key needed). The same microphone tap also writes a temporary 16 kHz mono WAV file. If Apple Speech is off, denied, gives no text, or fails, the app sends that WAV to the engine fallback:
   - **Local transcription command** (tried first): any command with the `{input}` placeholder (for example `whisper-cli -m /path/ggml-base.en.bin -f {input} -nt`). It must print the prompt text to stdout. Quote paths that contain spaces.
   - **OpenAI-compatible transcription endpoint**: `POST {llm_base_url}/audio/transcriptions` with the `llm_api_key` and `transcribe_model` (for example `whisper-1`, or a local server URL with no key).
4. The transcript goes into the prompt text box. Click **Generate** to make a watertight, printable STL (and any other chosen formats).

Set the fallback in **Settings → Voice & transcription**. The card shows whether a fallback is ready or not set. If Apple Speech and the fallback are both unavailable, Studio shows an orange message and a **Voice settings…** link instead of failing silently. Temporary recordings are deleted after transcription. You can also attach an audio clip and click **Describe** to transcribe it into the prompt. No speech model is bundled; Apple Speech is part of macOS, and the key-free offline fallback below needs a one-time package and model download.

#### Key-free offline fallback (faster-whisper)

3DAI includes `app/voice_fallback.py`, a small helper that runs faster-whisper on the CPU, needs no key and, after the model download, needs no network. Install it once in the engine environment and download the default `base` model (about 150 MB):

```bash
app/env/bin/python -m pip install -r app/requirements-voice.txt
app/env/bin/python app/voice_fallback.py --download
```

Then enter this command in **Settings → Voice & transcription → Local transcription command** and press **Save voice settings** (quote paths that contain spaces):

```text
"<engine-folder>/env/bin/python" "<engine-folder>/voice_fallback.py" {input}
```

The same value can be set as `transcribe_cmd` in `config.json`. The helper prints only the transcript to stdout. The model lives in `~/Library/Application Support/3DAI/models/faster-whisper` unless `THREEDAI_VOICE_MODEL_DIR` is set; use `--model` or `THREEDAI_VOICE_MODEL` for another model (default `base`, multilingual; `tiny.en` is smaller). The `av<19` pin in `requirements-voice.txt` is needed because faster-whisper 1.2 uses an API removed in PyAV 19. A `whisper.cpp` command works too, for example `whisper-cli -m /path/ggml-base.en.bin -f {input} -nt`.

---

## Install the Web Studio (development, phones, other platforms)

### With Pinokio (macOS, Windows, Linux)

1. Install this folder in [Pinokio](https://pinokio.co). This creates `app/env`, installs the Python requirements and adds the desktop window (`pywebview`).
2. Start it. 3DAI opens as its own window. If the computer cannot open a native window, it opens in your default browser instead.
3. Afterwards you can also double-click `3DAI.command` (macOS) or `3DAI.bat` (Windows).

### Manual launch

```bash
cd app
python3 -m venv env
env/bin/pip install -r requirements.txt
env/bin/pip install -r requirements-desktop.txt   # the app window (pywebview)
env/bin/python desktop.py
```

Engine only (headless development):

```bash
cd app
env/bin/python server.py --host 127.0.0.1 --port 7860
```

`desktop.py --no-window` starts the engine, checks `/api/health`, prints `FORGE_READY` and exits. `desktop.py --browser` skips the native window.

The engine listens on `127.0.0.1` only. There is no hosted service.

### Phone and tablet (PWA, view-only)

1. Open **VR Studio** on the computer and start the **tokenized tunnel** (needs `cloudflared`).
2. Open the HTTPS link or scan its QR code on the phone.
3. iPhone/iPad: **Share → Add to Home Screen**. Android Chrome: **Install app**.
4. Close the tunnel when you are done. The tunnel is view-only and uses a random per-session token; treat the link as a secret while it runs.

---

## Dependencies

### Python packages (3DAI engine)

`app/requirements.txt`:

| Package | Purpose |
| --- | --- |
| `fastapi`, `uvicorn[standard]`, `python-multipart` | Local HTTP API and web server |
| `numpy`, `scipy`, `scikit-image` | Mesh math, depth/height fields, marching cubes |
| `trimesh`, `fast-simplification`, `lxml` | Mesh loading, repair, simplification and 3MF |
| `pillow`, `pillow-heif` | Image processing, HEIC/HEIF support |
| `httpx` | Optional cloud and LLM requests |
| `qrcode` | QR code for the headset link |

`app/requirements-desktop.txt`:

| Package | Purpose |
| --- | --- |
| `pywebview` | Desktop app window for `desktop.py` (optional) |

`app/requirements-voice.txt` (optional key-free offline voice fallback):

| Package | Purpose |
| --- | --- |
| `faster-whisper` | Offline speech-to-text used by `app/voice_fallback.py` |
| `av` (>=11, <19) | Audio decoding for faster-whisper; pinned below 19 because faster-whisper 1.2 uses the older API |

`app/requirements-local.txt` (optional local AI engines):

| Package | Purpose |
| --- | --- |
| `torch`, `transformers`, `safetensors`, `einops`, `jaxtyping`, `omegaconf` | Stable Fast 3D and Depth Anything V2 inference |
| `open_clip_torch` | CLIP ViT-B/32 material prediction inside SF3D |
| `rembg` | Automatic background removal before SF3D |
| `gpytoolbox`, `pynanoinstantmeshes` | SF3D remeshing helpers |

The Python packages are installed into the app's `env/` folder. The `env/` folder does not need to live inside the project: it can be kept in a central library folder and linked from `app/env`. It is not part of the repository.

### System tools (optional)

| Tool | Used for |
| --- | --- |
| `ffmpeg` / `ffprobe` | Reading video, extracting keyframes and encoding the flat side-by-side MP4 fallback |
| `swiftc` (Xcode command-line tools) | Compiling the spatial export helper (`app/spatial_export.swift`) on first use |
| Blender 3.6+ (or 4.x) | DAE, FBX and BLEND import/export |
| `cloudflared` | Optional HTTPS tunnel for headsets and phones |
| Xcode 16+ and `xcodegen` | Building the native macOS app (macOS only) |
| whisper.cpp (`whisper-cli`) or faster-whisper | Optional offline transcription command for the voice fallback |

### Optional local models

These run offline and are **not bundled**. The native app and Web Studio show which files are ready and offer a **Download** button in Settings (Web Studio: Settings → Optional models). Downloads stream to a `.part` file, resume after a pause, and verify size and SHA-256 before the file is moved into place. The command-line helper does the same without opening the app:

```bash
app/env/bin/python app/model_setup.py status
app/env/bin/python app/model_setup.py download depth
app/env/bin/python app/model_setup.py download clip u2net
app/env/bin/python app/model_setup.py download --all
app/env/bin/python app/model_setup.py download --dry-run --all
```

Set `THREEDAI_MODELS_DIR` to use another model folder. `u2net` follows `U2NET_HOME` (default `~/.u2net`). Paths saved in Settings override the default folder for that model.

| Model | Used for | Size | Default folder |
| --- | --- | --- | --- |
| Stable Fast 3D (`stabilityai/stable-fast-3d`) | Local AI image → 3D | about 4.0 GB | `~/Library/Application Support/3DAI/models/stable-fast-3d` |
| CLIP ViT-B/32 `laion2b_s34b_b79k` | Roughness/metallic prediction inside SF3D | about 577 MB | `~/Library/Application Support/3DAI/models/clip/open_clip_pytorch_model.bin` |
| Depth Anything V2 Small | AI depth reliefs | about 95 MB | `~/Library/Application Support/3DAI/models/depth-anything` |
| Background removal (`u2net`, rembg) | Cutout before SF3D | about 176 MB | `~/.u2net/u2net.onnx` |
| faster-whisper `base` (Systran) | Key-free offline voice fallback | about 150 MB | `~/Library/Application Support/3DAI/models/faster-whisper` |

The Stable Fast 3D folder needs `config.yaml`, `model.safetensors` and `dinov2-large-config.json`. The Depth Anything V2 folder needs `config.json` and `model.safetensors` (or `weights.safetensors`). The vendored source code is in `app/vendor/sf3d`. After installing `app/requirements-local.txt`, build its two Metal helpers once from `app/vendor/sf3d`:

```bash
CPATH=/opt/homebrew/opt/libomp/include LIBRARY_PATH=/opt/homebrew/opt/libomp/lib \
USE_METAL=1 USE_CUDA=0 ../env/bin/python -m pip install --no-build-isolation ./texture_baker ./uv_unwrapper
```

### Optional API keys

Everything local works without keys. Add these in **Settings** only if you want the matching feature.

| Feature | Setting | Environment variable |
| --- | --- | --- |
| Cloud image → 3D (fal.ai) | `fal_key` | `FAL_KEY` |
| Cloud image → 3D (Replicate) | `replicate_token` | `REPLICATE_API_TOKEN` |
| AI designer, vision descriptions, voice transcription | `llm_api_key` | `OPENAI_API_KEY` |
| Any OpenAI-compatible server | `llm_base_url` | `OPENAI_BASE_URL` |
| Voice transcription model | `transcribe_model` | — |
| Offline voice transcription command | `transcribe_cmd` | — |

For `transcribe_cmd`, `{input}` is replaced with the shell-quoted WAV file path; the command prints the prompt text to stdout. If both a local command and an API key are set, the local command is tried first.

Keys are saved in `app/data/config.json` with mode 600 (or in `~/Library/Application Support/3DAI/data/` for the native app) and are never returned by the API.

---

## Engines

- **Auto** — reads the inputs: a mesh becomes a conversion, an image becomes AI 3D when the weights are installed (otherwise a relief), a video uses its best keyframe (AI 3D when installed, otherwise a relief), audio becomes a prompt, text becomes a procedural form. Type “lithophane” to force a backlit thickness model.
- **Photo → 3D model (local AI)** — Stable Fast 3D rebuilds the subject of a photo as a mesh on the Mac GPU (MPS) and removes the background automatically. When the model output has open edges, 3DAI seals it with a voxel remesh so the print files are watertight; this sealing removes the photo texture. The original textured surface is saved as `model_textured.glb` (not watertight) next to the sealed print mesh.
- **Photo relief** — heightfield plaque from image brightness or real monocular depth, rectangle or round, with frame and base.
- **Lithophane** — thickness follows brightness; print vertically against a light.
- **Procedural** — local signed-distance library of 22 printable forms, watertight after a print transform.
- **AI designer** — asks an OpenAI-compatible chat model for a whitelisted signed-distance expression, AST-checked (no imports, calls or escapes), then meshes it locally.
- **Cloud image → 3D** — sends the image to fal.ai or Replicate and downloads the mesh. Needs your key and credits.
- **Custom engine** — runs any installed local 3D command with shell-quoted `{input}`, `{prompt}`, `{output}` and `{jobdir}` placeholders.
- **Import / convert** — loads one of the 16 supported mesh formats, repairs it, keeps print-space units and texture where the format supports it, and exports the chosen formats.

---

## What does not work yet / needs work

3DAI 1.0 is an honest first release. These are the known limits and the work that is still needed:

- **Local AI models are not bundled.** Local image → 3D (Stable Fast 3D) and AI depth reliefs only work after the weights are downloaded. Use the Download buttons in native Settings / Web Studio Settings or run `app/model_setup.py`; the helper resumes partial files and verifies sizes and SHA-256. Real downloads and progress were tested with Depth Anything, and this Mac's Stable Fast 3D and CLIP files ran real AI 3D jobs. A clean-machine test with no pre-existing weights is still needed.
- **Native app signing.** The macOS app is built locally with ad-hoc signing and is not notarized. macOS Gatekeeper may warn on another computer. Developer ID signing, notarization and a packaged `.dmg`/`.zip` release are still needed.
- **Windows and Linux.** There is no native desktop shell for Windows or Linux yet. Only the Pinokio / web path works there.
- **Blender-dependent formats.** DAE, FBX and BLEND import/export require a working Blender install and its bundled Python. If Blender is missing or broken, those formats are hidden or return an error.
- **Cloud generators** depend on the provider, model version and credits. Open cloud meshes are sealed with the same automatic voxel remesh, but the cloud engines still need live testing with each provider.
- **Voice transcription.** Proven in the installed native app with accessibility automation and a test-audio hook (a macOS `say` WAV, so no microphone permission was needed): Studio **Speak** was enabled, started capture and wrote a 2.85 s 16 kHz mono 16-bit WAV; without a fallback it showed the Settings guidance and the **Voice settings…** link, and the Settings card said "Fallback not set"; after configuring the key-free offline fallback (`app/voice_fallback.py` with real faster-whisper `base`), Studio showed "Fallback ready", transcribed the captured WAV into the prompt ("A twisted ceramic base with a honeycomb lattice."), and **Generate** produced a watertight 137,868-triangle STL (120 mm). Still not tested: live microphone capture and approval of the macOS Microphone and Speech Recognition prompts, Apple Speech recognition of a human voice, other languages/accents, and the OpenAI-compatible API fallback with a real user key (it was tested only with a local mock server). faster-whisper and its model are not bundled; install them with the one-time steps above. Web Studio voice varies by browser and OS; Web Speech is not available in every browser, and its recorder fallback needs an OpenAI-compatible key or a local transcription command.
- **Apple spatial export.** The Spatial panel, API and CLI produce a real stereo-tagged MV-HEVC QuickTime `.mov` (`AVAssetWriter` with tagged pixel buffer groups) and a true stereo HEIC `.heic` (ImageIO two-image HEIC with a HEIF `ster` stereo group, `SimplifiedPinhole` camera intrinsics/extrinsics and disparity metadata) from the app's rendered stereo pair. Readback via AVFoundation/ImageIO verified left/right eye flags, `hvc1`, Rectilinear projection, baseline/FOV/disparity metadata, dimensions, duration, frame count and decode, plus the HEIC stereo group and disparity association on both eyes. The flat fallback pack still works (left/right PNG, depth, geometric disparity, side-by-side JPG/MP4, cross-eye, anaglyph, MPO). Spatial video needs macOS 15+ and Apple Silicon with HEVC hardware decode; spatial photo needs macOS 14+; both need `swiftc` on first use, and the fallback side-by-side MP4 needs `ffmpeg`/`ffprobe`. Verified by AVFoundation/ImageIO readback and in player apps on macOS 27.3 arm64: QuickTime Player 10.5 opens and plays the MOV and enables its View → Spatial Video modes (both eyes, left eye, right eye), Preview 11.0 opens the HEIC as two eye pages with its spatial preview hidden (`mvdAvailable=0`), and Photos 12.0 imports it as `subtype: spatial media` with depth data and displays it. Intel Macs and older macOS versions are untested, and head-tracked spatial playback on Vision Pro, iPhone or a compatible 3D display was not tested. If real export fails, only verified files are published, the flat pack remains if enabled, and warnings plus `spatial_diagnostics.json` record the exact error; with flat disabled and no verified output the job fails with a clear error. These are renders of the 3D model, not camera captures: baseline is the model's largest dimension × separation, FOV is fixed at 32°, and disparity adjustment defaults to +2%.
- **Sealed print meshes lose their photo texture.** Local AI image → 3D output is voxel-sealed for printing, so the print GLB and STL/3MF/AMF/OBJ/PLY/OFF/X3D files do not carry the photo texture. When the source has a texture, 3DAI also saves the unsealed, textured surface as `model_textured.glb`; GLB/glTF imports keep their texture in GLB/glTF exports. A watertight retopology pass that keeps the texture on the print mesh is still needed.
- **Performance.** Reliefs, lithophanes, procedural forms, conversions and stereo renders run on the CPU. High resolutions and large meshes are slow. There is no GPU acceleration outside SF3D/Depth Anything.
- **Pinokio scripts are secondary.** They are kept for convenience; the native macOS app is the main path and has had less testing in Pinokio since the native rewrite.
- **End-to-end UI testing.** Automated checks cover the Python engine, exports, spatial export, and app packaging. The installed macOS app was driven through Accessibility for voice, model status/download, all 16 Convert format chips, video frames, and the Spatial controls (toggling video/photo/flat, rendering from the UI, and verifying the produced MV-HEVC video and stereo HEIC by independent AVFoundation/ImageIO readback). Web model-download and spatial controls are backed by tested API/CLI paths; full manual testing of every button in every browser, phone and headset combination is still incomplete.
- **Security review.** The local API blocks cross-origin writes, enforces upload limits and makes the tunnel view-only, but it has not had an independent third-party security audit.
- **More formats.** STEP, IGES and native CAD formats are not supported. Only mesh formats are converted.
- **No test files are published in this repository.** The smoke test lives only in the local development copy (`app/tests/smoke.py`) and is excluded from Git.

### Help wanted

**If you find a bug, a format that fails, or a step that is unclear, please help fix it.** Open an issue or a pull request at <https://github.com/Einnovoeg/3DAI/issues>:

- Bug reports: what you did, what you expected, what happened, your OS and app version, and the job log if possible.
- Contributions: fixes, new export formats, tests, docs, Windows/Linux support, model setup scripts and UI polish are all welcome.
- Please do not attach private photos, keys or personal data to issues.

---

## Security notes

- The HTTP engine binds to `127.0.0.1` only. Requests with a non-local `Host` or proxy headers are not treated as local.
- Non-GET API requests from another website's origin are rejected (CSRF protection).
- Uploads are limited to 500 MB per request across all upload endpoints.
- Job files are served only from inside that job's folder (path traversal is blocked).
- While a headset tunnel is running, remote API access needs the per-session token and is read-only; stop the tunnel when finished.
- The custom-engine command template is intentionally executed with the user's shell. It is a local power-user feature and is disabled for tunnel clients.
- Security headers (CSP, `nosniff`, frame deny, referrer policy, permissions policy) are sent on responses.
- API keys are stored in `config.json` with mode 600 and are never returned by the API.
- No secrets, personal paths or account details are in the source. The only external link is the author's Buy Me a Coffee page.

---

## Project layout

```text
app/
  desktop.py                  Desktop window + in-process engine
  server.py                   Headless engine entry point
  worker.py                   JSON-lines worker used by the macOS app
  model_setup.py              CLI: check/download optional local AI models
  spatial_cli.py              CLI: Apple spatial video/photo + flat stereo pack
  spatial_export.swift        Swift AVFoundation/ImageIO helper (compiled to app/bin/spatial_export)
  forge/                      FastAPI engine, pipelines, mesh ops, exporters, spatial and stereo renderer
  web/                        Studio UI, PWA manifest, service worker, icons, three.js (vendored)
  vendor/sf3d/                Stable Fast 3D source (Stability AI Community License)
  requirements*.txt           Python dependencies
native/
  project.yml, build.sh       XcodeGen project and build script
  Sources/                    SwiftUI app (Studio, Library, Convert, Settings)
icon.png                      App icon
LICENSE                       MIT License (this project)
NOTICE                        Third-party attribution notices
THIRD_PARTY_NOTICES.md        Full third-party credits and licenses
```

The local-only `app/tests/`, `AGENTS.md`, `session*.md`, `app/env/`, `app/data/` and `native/build/` are excluded from Git.

---

## Engine API

- `GET /api/health`, `GET /api/state`
- `GET /api/models`, `POST /api/models/download` — JSON `{ "component": "depth", "force": false }`
- `POST /api/jobs` — multipart `prompt`, `mode`, `options` JSON, `files`
- `GET /api/jobs`, `GET /api/jobs/{id}`, `DELETE /api/jobs/{id}`
- `POST /api/jobs/{id}/export` — JSON `{ "formats": [...] }`
- `POST /api/jobs/{id}/spatial` — JSON `{ "width": 900, "separation": 3.5, "video": true, "photo": true, "flat": true, "seconds": 2, "fps": 30, "disparity_adjustment": 2 }` (`video`/`photo` select Apple MV-HEVC `.mov` and stereo HEIC `.heic`; `flat` selects the fallback stereo pack; `seconds` 0.5–10, `fps` 10–60, `disparity_adjustment` -10..10 percent)
- `POST /api/describe`, `POST /api/transcribe`
- `POST /api/config`
- `GET /api/headset`, `POST /api/headset/tunnel`, `DELETE /api/headset/tunnel`
- `GET /api/qr?data=...`
- `GET /api/jobs/{id}/files/{path}`

Jobs are stored in `app/data/jobs/<id>/` with `job.json`, inputs and outputs.

---

## Development

- `app/desktop.py` — opens the app window and runs the engine in-process.
- `app/server.py` — the engine alone (headless development).
- `app/forge/` — FastAPI engine, generation pipelines, mesh operations, exporters, stereo renderer.
- `app/web/` — studio UI, app manifest, service worker and icons.
- `app/tests/smoke.py` — local end-to-end self-check; not published in this repository.

```bash
cd app
env/bin/python tests/smoke.py
```

Spatial export from any supported model:

```bash
cd app
env/bin/python spatial_cli.py --input ../model.stl --output ../spatial-out \
  --width 900 --separation 3.5 --seconds 2 --fps 30 --disparity-adjustment 2 --json
```

Flags: `--video/--no-video`, `--photo/--no-photo`, `--flat/--no-flat`, `--width`, `--separation`, `--seconds` (0.5–10), `--fps` (10–60), `--disparity-adjustment` (-10..10 percent), `--output`, `--json`. The same options are exposed in the native Library Spatial panel, the Web Studio Spatial panel, and the worker/HTTP protocols. The Swift helper can be overridden with `THREEDAI_SPATIAL_HELPER`; `THREEDAI_SWIFTC` selects a different Swift compiler.

---

## Credits and license

3DAI is released under the **MIT License**. See [LICENSE](LICENSE).

Third-party credits (full text in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and vendor license files):

- **Three.js** — MIT License, Copyright © 2010-2025 three.js authors. License text: `app/web/vendor/THREE-LICENSE`.
- **Stable Fast 3D** by Stability AI — Stability AI Community License. **Powered by Stability AI.** License text: `app/vendor/sf3d/LICENSE.md`. Required notice: “This Stability AI Model is licensed under the Stability AI Community License, Copyright © Stability AI Ltd. All Rights Reserved.”
- **Depth Anything V2** — optional, not bundled.
- **OpenCLIP / CLIP ViT-B-32** — optional, not bundled.
- **Blender** — optional external tool, not bundled.
- **FastAPI, Uvicorn, NumPy, SciPy, scikit-image, trimesh, Pillow, and the other Python packages** — their own licenses; see `THIRD_PARTY_NOTICES.md`.

If you use 3DAI, you can support development here:

**☕ [Buy Me a Coffee — buymeacoffee.com/einnovoeg](https://buymeacoffee.com/einnovoeg)**
