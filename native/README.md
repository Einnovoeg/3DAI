# 3DAI for macOS

[☕ Buy Me a Coffee](https://buymeacoffee.com/einnovoeg) · [MIT License](../LICENSE) · [Third-party notices](../THIRD_PARTY_NOTICES.md)

A native SwiftUI app — no browser, no local server, no open ports. It talks to the
Python geometry engine over a private JSON-lines pipe (`app/worker.py`, stdin/stdout).
Every control has a hover tooltip (`.help(...)`). Local image-to-3D uses Stable Fast 3D:
**Powered by Stability AI**.

## Build

```sh
cd native
./build.sh                     # xcodegen + Release build
open build/Build/Products/Release/3DAI.app
```

Requires Xcode 16+ and `xcodegen` (`brew install xcodegen`). Spatial export also needs the Xcode command-line tools (`swiftc` compiles the helper on first use) and, for spatial video, macOS 15 or newer on Apple Silicon.

For development, open `ThreeDAI.xcodeproj` and run the `ThreeDAI` scheme.

## Engine dependencies

The app also needs the engine's Python environment:

```sh
cd ../app
python3 -m venv env
env/bin/pip install -r requirements.txt
```

The app is the only front end. It starts the Python engine as a private worker process over stdin/stdout; there is no web UI, server or daemon.

## How it finds the engine

The app looks for a folder containing `worker.py` and `env/bin/python`, in order:

1. `enginePath` in `UserDefaults` (Settings → Engine folder)
2. `FORGE_ENGINE` environment variable
3. `3DAI.app/Contents/Resources/engine`
4. an `engine/` folder next to the app bundle
5. each parent folder of the app bundle plus `app/` (finds the checkout when built in `native/build`)
6. `~/3DAI/app`, `~/Projects/3DAI/app`, and your home folder

The default data folder is `~/Library/Application Support/3DAI/data`. Change it in
Settings; it is also where every job, export, stereo pair and spatial export is written.

## What it does

- **Studio** — drop a photo, video, audio clip or 3D file (or choose with `⌘O`),
  type or dictate a prompt, and use **Describe** to turn the first attached reference
  (photo, video, audio clip or 3D file) into prompt text. **Speak** records your
  voice, shows a level bar and fills the prompt with the transcript. Pick one of
  nine engines, choose formats and generate. `⌘↩` generates.
- **Library** — search models (`⌘F`), 3D preview (SceneKit, from a USDZ the app
  exports on demand), print report, video frames and contact sheet for video
  inputs, extra exports with **Share** and drag-out to Finder or another 3D app,
  Apple spatial export (MV-HEVC spatial video, stereo HEIC photo and optional flat
  stereo fallback), files, logs, delete.
- **Convert** — any of the 16 supported 3D formats in, any format out. Choose a
  file with `⌘O` and run with `⌘↩`. Options include **Resize to the Studio size**
  (millimetres), solidify watertight, smooth, and **Open in Library**. Drag
  finished files out to Finder or another 3D app.
- **Settings** — engine path, data folder, local model paths, status and
  **Download** buttons for optional local models, **Voice & transcription**
  fallback settings, optional AI and cloud keys (OpenAI-compatible LLM, fal.ai,
  Replicate), custom engine command template, a keyboard-shortcut cheat sheet,
  about and credits.

A short welcome card appears on first launch with the main shortcuts. The app
follows the Mac's Light and Dark appearance, and every control has a hover tooltip.

Engines: Auto, local Stable Fast 3D image → 3D, photo reliefs (brightness or AI
depth), lithophanes, procedural forms, AI designer (needs an LLM), cloud image →
3D (needs a key), custom command, and import/convert. Everything except the cloud,
AI designer and custom command engines runs offline. Generated meshes with open
edges are sealed automatically with a voxel remesh so the print files are
watertight.

## Apple spatial export

The **Spatial** section in Library renders the selected model as a stereo pair and
writes real Apple spatial media using `app/spatial_export.swift` (compiled to
`app/bin/spatial_export` with `swiftc` on first use; `THREEDAI_SPATIAL_HELPER`
overrides the binary and `THREEDAI_SWIFTC` the compiler):

- **Spatial video** — a stereo-tagged MV-HEVC QuickTime `.mov` (`spatial_video.mov`)
  written with `AVAssetWriter` tagged pixel buffer groups, with left/right eye
tags, 32° rectilinear projection, baseline/FOV/disparity metadata and the chosen
duration and frame rate.
- **Spatial photo** — a stereo HEIC `.heic` (`spatial_photo.heic`) with two HEVC
  images, a HEIF `ster` stereo group, `SimplifiedPinhole` camera
  intrinsics/extrinsics and disparity UUID metadata on both eyes.
- **Flat fallback** — left/right PNGs, depth map, geometric disparity map,
  side-by-side JPG and MP4 (needs `ffmpeg`/`ffprobe`), cross-eye JPG,
  red/cyan anaglyph and a two-frame MPO.

Controls: toggles for **Spatial video**, **Spatial photo** and **Flat fallback**;
image width (640–1500 px); separation slider; video duration (0.5–5 s in the
picker); disparity adjustment slider; **Render Spatial Pack**. Every control has a
`.help(...)` tooltip. After export, the section shows a verified summary (for example
"MV-HEVC spatial video + stereo HEIC spatial photo + flat stereo pack"), any
warnings, and **Open video**, **Open photo**, **Open MP4** and **Reveal** buttons.
Warnings are also stored in the job and listed in `spatial_diagnostics.json` when a
requested format fails; disabling **Flat fallback** and requesting only Apple
formats fails with a clear error if nothing verified was produced.

Requirements and limits: spatial video needs macOS 15+ and Apple Silicon with
HEVC hardware decode; spatial photo needs macOS 14+; both need Xcode
command-line tools on first use. Verified by AVFoundation/ImageIO readback on
macOS 27.3 arm64; older macOS versions and Intel Macs were not tested.

Player check (macOS 27.3, Apple Silicon): QuickTime Player 10.5 opens
`spatial_video.mov` (900×900, 2.0 s), plays 0 → 2.0 s, and enables
**View → Spatial Video → Display as Spatial Video / Both Eyes Side by Side /
Left Eye / Right Eye** only for the spatial MOV (disabled for a normal H.264
MP4 and the flat side-by-side MP4). Switching **Display as Spatial Video**
shows both eyes side by side; **Both Eyes Side by Side**, **Left Eye** and
**Right Eye** become enabled, and selecting **Right Eye** shows a single-eye
900×900 view. On a 2D Mac display QuickTime shows both eyes side by side in this mode,
not head-tracked stereo. Preview 11.0 opens `spatial_photo.heic` as two eye
pages (1 and 2) with its spatial preview hidden (`mvdAvailable=0` in its log).
Photos 12.0, tested in an isolated temporary library, imports the HEIC, logs it
as `subtype: spatial media` with depth data, and displays the photo; no
interactive spatial view is available on this 2D Mac (Explore is disabled).
Head-tracked playback on Vision Pro/iPhone or a compatible spatial display was
not tested. These are renders of the 3D model, not camera captures (baseline =
mesh max extent × separation, FOV 32°, disparity default +2%). Accessibility identifiers: `library.spatial-video`,
`library.spatial-photo`, `library.spatial-flat`, `library.spatial-width`,
`library.spatial-separation`, `library.spatial-duration`,
`library.spatial-disparity`, `library.make-spatial`, `library.spatial-summary`,
`library.spatial-warnings`, `library.spatial-error`, `library.reveal-spatial`,
`library.open-spatial-video`, `library.open-spatial-photo` and
`library.open-spatial-mp4`.

## Voice prompts

1. In **Studio**, click **Speak**. macOS asks for **Microphone** and **Speech
   Recognition** permission the first time. Both descriptions are in Info.plist;
   the app is not sandboxed, so no extra entitlement is needed.
2. Speak, then click **Speak** again to stop.
3. The microphone tap feeds Apple Speech (`SFSpeechRecognizer`) live when it is
   authorized and available, with on-device recognition when supported. At the
   same time `VoiceAudio.swift` writes the audio to a temporary 16 kHz mono
   16-bit WAV file.
4. If the live transcript is empty, Apple Speech is denied or unavailable, or
   recognition fails, the WAV is sent to the engine's `transcribe` command:
   - a **local transcription command** with `{input}` is tried first (for example
     `whisper-cli -m /path/ggml-base.en.bin -f {input} -nt`); it must print the
     text to stdout;
   - otherwise an **OpenAI-compatible endpoint** (`llm_base_url`,
     `llm_api_key`, `transcribe_model`) is used via `/audio/transcriptions`.
5. The transcript is added to the prompt. **Generate** then makes a watertight
   STL and the other chosen formats.

The state of the fallback is shown in **Settings → Voice & transcription**
(green check = ready, orange warning = not set or missing `{input}`). If Apple
Speech and the fallback both fail, Studio shows the reason and a **Voice
settings…** link. Temporary recordings are deleted after transcription.

Apple Speech needs no key. Without Apple Speech permission, configure a fallback
in Settings; the app does not import any speech model itself.

### Key-free offline fallback (faster-whisper)

`app/voice_fallback.py` is a small helper that runs faster-whisper on the CPU.
It needs no API key and is offline after the one-time model download.

1. Install the package and fetch the default `base` model (about 150 MB):

   ```bash
   cd app
   env/bin/python -m pip install -r requirements-voice.txt
   env/bin/python voice_fallback.py --download
   ```

2. In **Settings → Voice & transcription → Local transcription command**, enter
   (quote paths that contain spaces):

   ```text
   "<engine-folder>/env/bin/python" "<engine-folder>/voice_fallback.py" {input}
   ```

   Press **Save voice settings**. The status line turns green with a checkmark and shows
   "Fallback ready: local transcription command."
3. Speak or attach audio. The engine runs the helper and puts its stdout into
   the prompt.

The model is stored in `~/Library/Application Support/3DAI/models/faster-whisper`
unless `THREEDAI_VOICE_MODEL_DIR` is set. `--model` / `THREEDAI_VOICE_MODEL`
selects another model; `--download --model NAME` prepares it while online.
`requirements-voice.txt` pins `av<19` because faster-whisper 1.2 does not work
with PyAV 19.

### Voice UI test hook

Two environment variables let automated tests drive the real app without a
macOS microphone permission or a human voice. They do nothing in normal use:

- `THREEDAI_VOICE_TEST_FILE=/path/speech.wav` — **Speak** feeds that WAV through
  `VoiceAudioRecorder` and the real fallback path instead of the microphone.
- `THREEDAI_VOICE_TEST_KEEP_WAV=/path/captured.wav` — keeps a copy of the WAV
  written by the capture path for inspection.

Key controls expose accessibility identifiers: `studio.speak`, `studio.prompt`,
`studio.voice-status`, `studio.voice-message`, `studio.voice-settings`,
`studio.generate`, `settings.voice-status`, `settings.transcribe-cmd`,
`settings.transcribe-model` and `settings.save-voice`.

## Local models

The AI engines are optional. Without them the app still makes reliefs, lithophanes,
procedural forms and conversions. Weights are not bundled.

**Settings → Local models** lists Stable Fast 3D, CLIP, Depth Anything V2 and
background removal (`u2net`) with **Ready** or **Missing** status. Press **Download**
to fetch the missing files, with live progress; use **Retry** if a download
fails. Partial files resume and size/SHA-256 are checked. The same helper works
in Terminal:

```bash
app/env/bin/python app/model_setup.py status
app/env/bin/python app/model_setup.py download depth
app/env/bin/python app/model_setup.py download --all
```

| Model | Path setting | Default |
| --- | --- | --- |
| Stable Fast 3D + CLIP | `sf3d_dir`, `sf3d_clip_file` | `~/Library/Application Support/3DAI/models/stable-fast-3d`, `.../clip/open_clip_pytorch_model.bin` |
| Depth Anything V2 Small | `depth_dir` | `~/Library/Application Support/3DAI/models/depth-anything` |
| Background removal (`u2net`) | `U2NET_HOME` | `~/.u2net/u2net.onnx` |

Set `THREEDAI_MODELS_DIR` to override the model folder. Package list:
`app/requirements-local.txt`. Textured photo → 3D results also write the unsealed
surface as `model_textured.glb` next to the watertight print mesh.

## Menus and shortcuts

- **Go** — Studio `⌘1`, Library `⌘2`, Convert `⌘3`, Settings `⌘,`
- **Model** — Generate `⌘↩` (Studio and Library), Convert `⌘↩` (Convert screen), Reveal data folder `⇧⌘R`
- **Choose files** — `⌘O` in Studio and Convert
- **Search models** — `⌘F` in Library
- **Welcome card** — Return closes it and starts in Studio

Shortcut hints appear beside the sidebar rows and the primary buttons, and the
full list is in **Settings → Keyboard shortcuts**. Closing the last window quits
the app, which also stops the Python worker.

## Known limits

- The app is ad-hoc signed and not notarized. Other Macs may show a Gatekeeper warning.
- Blender must be installed for DAE, FBX and BLEND formats.
- Local AI weights must be downloaded separately with the Settings buttons or
  `app/model_setup.py`. Depth Anything V2 Small is used for optional AI-depth
  reliefs; photo reliefs work without it. Sealed print meshes lose the photo
texture, so the unsealed textured surface is saved separately as
`model_textured.glb`.
- The AI designer needs an OpenAI-compatible endpoint and model. The cloud engine
  needs a fal.ai or Replicate key and provider credits. The custom command engine
  needs a command template. Set them in Settings → Optional AI & cloud.
- Voice prompts need a working microphone and approval of the macOS Microphone and
  Speech Recognition prompts. Apple Speech availability, accents, languages and
  on-device models vary by Mac. The key-free offline fallback needs the one-time
  faster-whisper install and model download above (or another command such as
  whisper.cpp). Live microphone capture and Apple Speech have not been tested
  automatically; the installed app and the offline fallback were verified with a
  spoken `say` WAV through the test hook. See the main README for details.
- Apple spatial export is real AVFoundation/ImageIO output, not a flat pack renamed:
  readback verified the MV-HEVC stereo eye tags, Rectilinear projection,
  baseline/FOV/disparity metadata, dimensions, duration, frame count and decode of
  `spatial_video.mov`, and the two HEVC images, `ster` stereo group and disparity
  metadata of `spatial_photo.heic`. Spatial video needs macOS 15+; spatial photo
  needs macOS 14+; both need `swiftc` on first use and were verified on macOS 27.3
  arm64. Player checks on this 2D Mac: QuickTime Player 10.5 opens and plays the
  spatial MOV and enables Display as Spatial Video / Both Eyes Side by Side /
  Left Eye / Right Eye; Preview 11.0 opens the HEIC as two eye pages with spatial
  preview hidden (`mvdAvailable=0`); Photos 12.0 recognizes and displays it as
  `subtype: spatial media` with depth data but offers no interactive spatial view
  here. Intel Macs, older macOS versions and head-tracked playback on Vision Pro,
  iPhone or a compatible 3D display were not tested. Baseline is derived from
  model size × separation, FOV is 32° and disparity is +2% by default. The
  fallback side-by-side MP4 needs `ffmpeg`/`ffprobe`.
- 3DAI is macOS only. There is no Windows app, Linux app, web app or server version.
- See the main [README](../README.md#what-does-not-work-yet--needs-work) for the full list and how to help fix issues.
