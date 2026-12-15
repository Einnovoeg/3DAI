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

Requires Xcode 16+ and `xcodegen` (`brew install xcodegen`).

For development, open `ThreeDAI.xcodeproj` and run the `ThreeDAI` scheme.

## Engine dependencies

The app also needs the engine's Python environment:

```sh
cd ../app
python3 -m venv env
env/bin/pip install -r requirements.txt
```

The native app and the Web Studio share the same engine in `app/`.

## How it finds the engine

The app looks for a folder containing `worker.py` and `env/bin/python`, in order:

1. `enginePath` in `UserDefaults` (Settings → Engine folder)
2. `FORGE_ENGINE` environment variable
3. `3DAI.app/Contents/Resources/engine`
4. an `engine/` folder next to the app bundle
5. each parent folder of the app bundle plus `app/` (finds the checkout when built in `native/build`)
6. `~/3DAI/app`, `~/Projects/3DAI/app`, and your home folder

The default data folder is `~/Library/Application Support/3DAI/data`. Change it in
Settings; it is also where every job, export and stereo pair is written.

## What it does

- **Studio** — drop a photo, video, audio clip or 3D file, type or dictate a prompt,
  pick an engine, choose formats and generate. `⌘↩` generates.
- **Library** — 3D preview (SceneKit, from a USDZ the app exports on demand), print
  report, extra exports, stereo/spatial pack, files, logs, delete.
- **Convert** — any 3D format in, any format out.
- **Settings** — engine path, data folder, local model paths, about and credits.

Engines: local Stable Fast 3D image → 3D, photo reliefs (brightness or AI depth),
lithophanes, procedural forms, cloud image → 3D (needs a key), custom command, and
import/convert. Everything except the cloud engine runs offline.

## Local models

The AI engines are optional. Without them the app still makes reliefs, lithophanes,
procedural forms and conversions. Weights are not bundled.

| Model | Path setting | Default |
| --- | --- | --- |
| Stable Fast 3D + CLIP | `sf3d_dir`, `sf3d_clip_file` | `~/Library/Application Support/3DAI/models/stable-fast-3d`, `.../clip/open_clip_pytorch_model.bin` |
| Depth Anything V2 Small | `depth_dir` | `~/Library/Application Support/3DAI/models/depth-anything` |

Set them in Settings → Local models. Package list: `app/requirements-local.txt`.

## Menus and shortcuts

- **Go** — Studio `⌘1`, Library `⌘2`, Convert `⌘3`, Settings `⌘,`
- **Model** — Generate `⌘↩`, Reveal data folder `⇧⌘R`

Closing the last window quits the app, which also stops the Python worker.

## Known limits

- The app is ad-hoc signed and not notarized. Other Macs may show a Gatekeeper warning.
- Blender must be installed for DAE, FBX and BLEND formats.
- Local AI weights must be downloaded separately.
- The phone/headset PWA and VR Studio live in the Web Studio, not in this SwiftUI app.
- See the main [README](../README.md#what-does-not-work-yet--needs-work) for the full list and how to help fix issues.
