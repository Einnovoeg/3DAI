# Third-Party Notices and Credits

3DAI is licensed under the MIT License (see `LICENSE`). It uses and bundles
software from the projects below. Full credit goes to the original authors.
Each component remains under its own license.

---

## Bundled in this repository

### Three.js

- **Project:** three.js — <https://threejs.org> / <https://github.com/mrdoob/three.js>
- **Files:** `app/web/vendor/three.module.js`, `app/web/vendor/addons/**`
- **License:** MIT License
- **Copyright:** © 2010-2025 three.js authors
- **License text:** `app/web/vendor/THREE-LICENSE`

### Stable Fast 3D (Stability AI)

- **Project:** Stable Fast 3D — <https://github.com/Stability-AI/stable-fast-3d>
- **Model:** `stabilityai/stable-fast-3d` — <https://huggingface.co/stabilityai/stable-fast-3d>
- **Files:** `app/vendor/sf3d/**` (source only; model weights are not bundled)
- **License:** Stability AI Community License — <https://stability.ai/community-license>
- **Copyright:** © Stability AI Ltd. All Rights Reserved
- **License text:** `app/vendor/sf3d/LICENSE.md`
- **Required attribution notice:** “This Stability AI Model is licensed under the Stability AI Community License, Copyright © Stability AI Ltd. All Rights Reserved.”
- **UI attribution:** “Powered by Stability AI” is shown in the Web Studio (footer, Settings, Help), in the macOS app (Settings → About), and in `README.md`.
- **Changes made to the bundled copy (as required by the license):**
  - `texture_baker` is patched so its Metal baker uses its own command queue and can run off the main thread.
  - DINOv2 and CLIP tokenizers load from local configuration/weight files instead of downloading from Hugging Face at run time.
  - Demo assets, ComfyUI/Gradio launchers and build outputs were removed from the bundled copy.

### 3DAI project (this repository)

- **License:** MIT License — see `LICENSE`
- **Copyright:** © 2026 Einnovoeg

---

## Optional components (not bundled)

These are downloaded or installed separately by the user. They are not
distributed in this repository, and they are disabled or absent by default.

### Depth Anything V2

- **Project:** Depth Anything V2 — <https://github.com/DepthAnything/Depth-Anything-V2>
- **Authors:** Lihe Yang, Bingyi Kang, Zilong Huang, Zhen Zhao, Xiaogang Wang, Jiashi Feng, Hengshuang Zhao
- **Model:** `depth-anything/Depth-Anything-V2-Small` — <https://huggingface.co/depth-anything/Depth-Anything-V2-Small>
- **License:** Apache License 2.0 for the Small model (see the model card for the exact terms; other sizes have different licenses)
- **Use in 3DAI:** optional AI depth source for photo reliefs. Weights are loaded from the folder chosen in Settings.

### OpenCLIP / CLIP ViT-B/32

- **Project:** OpenCLIP — <https://github.com/mlfoundations/open_clip>, Ilharco et al., “OpenCLIP”
- **Weights used:** `laion2b_s34b_b79k` (OpenCLIP) inside Stable Fast 3D
- **License:** MIT License (OpenCLIP code); see the OpenCLIP repository and model card for weight terms
- **Use in 3DAI:** optional roughness/metallic prediction inside the local SF3D engine.

### REMBG / U²-Net

- **Project:** rembg — <https://github.com/danielgatis/rembg>, Copyright © Daniel Gatis (MIT License)
- **Usage:** removes the background of a photo before Stable Fast 3D. The U²-Net model is downloaded by rembg on first use.
- **License:** rembg is MIT; U²-Net is by Xuebin Qin et al. (Apache License 2.0).

### Blender

- **Project:** Blender — <https://www.blender.org>, Copyright © Blender Foundation
- **License:** GNU General Public License v3 (Blender is invoked as a separate external program; it is not linked into 3DAI)
- **Use in 3DAI:** optional DAE, FBX and BLEND import/export. Not bundled.

### cloudflared

- **Project:** Cloudflare Tunnel client — <https://github.com/cloudflare/cloudflared>, Copyright © Cloudflare, Inc.
- **License:** Apache License 2.0
- **Use in 3DAI:** optional temporary HTTPS tunnel for WebXR headsets and phone viewing. Not bundled.

### ffmpeg / ffprobe

- **Project:** FFmpeg — <https://ffmpeg.org>
- **License:** LGPL/GPL depending on the build (invoked as an external program)
- **Use in 3DAI:** optional video keyframe extraction. Not bundled.

### Pinokio

- **Project:** Pinokio — <https://pinokio.co>
- **Use in 3DAI:** optional one-click launcher for the Web Studio. Not bundled.

---

## Python dependencies

Installed from PyPI by the user, under each project's own license. See the
package metadata (`pip show <package>`), the PyPI page or `env/lib/python*/site-packages/*.dist-info` for the exact license text.

| Package | Project | License (upstream) |
| --- | --- | --- |
| FastAPI | <https://github.com/fastapi/fastapi> | MIT |
| Uvicorn | <https://github.com/encode/uvicorn> | BSD-3-Clause |
| python-multipart | <https://github.com/Kludex/python-multipart> | Apache-2.0 |
| NumPy | <https://numpy.org> | BSD-3-Clause |
| SciPy | <https://scipy.org> | BSD-3-Clause |
| scikit-image | <https://scikit-image.org> | BSD-3-Clause |
| trimesh | <https://github.com/mikedh/trimesh> | MIT |
| lxml | <https://lxml.de> | BSD-3-Clause |
| fast-simplification | <https://github.com/pyvista/fast-simplification> | MIT |
| Pillow | <https://python-pillow.org> | MIT-CMU (HPND) |
| pillow-heif | <https://github.com/bigcat88/pillow_heif> | BSD-3-Clause |
| httpx | <https://github.com/encode/httpx> | BSD-3-Clause |
| qrcode | <https://github.com/lincolnloop/python-qrcode> | BSD-3-Clause |
| pywebview | <https://pywebview.flowrl.com> | BSD-3-Clause |
| PyTorch | <https://pytorch.org> | BSD-3-Clause |
| transformers | <https://github.com/huggingface/transformers> | Apache-2.0 |
| safetensors | <https://github.com/huggingface/safetensors> | Apache-2.0 |
| einops | <https://github.com/arogozhnikov/einops> | MIT |
| jaxtyping | <https://github.com/patrick-kidger/jaxtyping> | MIT |
| omegaconf | <https://github.com/omry/omegaconf> | BSD-3-Clause |
| open_clip_torch | <https://github.com/mlfoundations/open_clip> | MIT |
| rembg | <https://github.com/danielgatis/rembg> | MIT |
| gpytoolbox | <https://github.com/sgsellan/gpytoolbox> | MIT |
| pynanoinstantmeshes | <https://github.com/ctmt/pynanoinstantmeshes> | MIT |

If you believe a credit or license entry is missing or wrong, please open an
issue at <https://github.com/Einnovoeg/3DAI/issues> or a pull request. We will
correct it promptly.

---

## Support

3DAI is free and open source. If it helps you, you can support development:
**Buy Me a Coffee — <https://buymeacoffee.com/einnovoeg>**
