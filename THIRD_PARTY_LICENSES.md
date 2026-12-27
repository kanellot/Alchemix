# Third-Party Licenses & Open-Source Attributions — Alchemix

Alchemix itself is licensed under the **MIT License** (see [LICENSE](./LICENSE)).

This document lists the third-party libraries, fonts, AI models, and build/packaging tools used by Alchemix (`v0.1.0`), verified against `pyproject.toml`, `uv.lock`, `frontend/package-lock.json`, `manifests/models_manifest.json`, and `frontend/public/fonts/`.

> **Important Distribution Note (Thin Bootstrapper):**
> The Alchemix release installers (`Alchemix-x64-windows.exe`, `Alchemix-x86_64-linux.AppImage`, `Alchemix-arm64-macos.dmg`) bundle only the lightweight launcher, `uv`, application source, compiled frontend (`frontend/dist/`), offline fonts, and metadata. Heavy Python/PyTorch runtimes and AI model checkpoints are **downloaded directly from their official upstream repositories** onto the user's machine on demand — they are not redistributed inside the installer archive.

---

## 1. Python Runtime & Direct Dependencies

| Package | Version (lockfile/venv) | License | Upstream |
| :--- | :---: | :--- | :--- |
| `Python` | `>=3.11,<3.13` | PSF-2.0 | https://www.python.org/ |
| `python-build-standalone` *(provisioned by `uv`)* | Managed by `uv` | PSF-2.0 / MIT | https://github.com/indygreg/python-build-standalone |
| `fastapi` | `0.168.3` | MIT | https://github.com/fastapi/fastapi |
| `uvicorn` | `0.58.0` | BSD-3-Clause | https://github.com/Kludex/uvicorn |
| `pywebview` | `6.2.1` | BSD-3-Clause | https://pywebview.flowrl.com/ |
| `pydantic` | `2.14.4` | MIT | https://github.com/pydantic/pydantic |
| `numpy` | `2.5.5` | BSD-3-Clause (with 0BSD, MIT, Zlib, CC0-1.0 components) | https://numpy.org/ |
| `scipy` | `1.18.1` | BSD-3-Clause | https://scipy.org/ |
| `soundfile` *(wraps `libsndfile`)* | `0.14.0` | BSD-3-Clause (`soundfile`) / **LGPL-2.1** (`libsndfile`) | https://github.com/bastibe/python-soundfile |
| `audio-separator` (`python-audio-separator`) | `0.45.0` *(0.24.1 on some markers)* | MIT | https://github.com/karaokenerds/python-audio-separator |
| `audioread` | `3.1.0` | MIT | https://github.com/beetbox/audioread |
| `huggingface-hub` | `2.8.0` | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| `platformdirs` | `4.16.0` | MIT | https://github.com/tox-dev/platformdirs |
| `httpx` | `0.29.0` | BSD-3-Clause | https://github.com/encode/httpx |
| `torch` *(optional backend extra)* | `2.14.1` *(per extra)* | BSD-3-Clause (with Apache-2.0 / MIT components) | https://pytorch.org/ |
| `torchaudio` *(optional backend extra)* | `2.11.0` *(per extra)* | BSD-2-Clause | https://github.com/pytorch/audio |

---

## 2. Key Transitive Python Dependencies (Installed by `uv` at Runtime)

| Package | Version | License | Notes / Upstream |
| :--- | :---: | :--- | :--- |
| `anyio` | `4.16.0` | MIT | https://github.com/agronholm/anyio |
| `beartype` | `0.18.5` | MIT | https://beartype.readthedocs.io |
| `bottle` | `0.13.5` | MIT | http://bottlepy.org/ |
| `certifi` | `2026.11.20` | **MPL-2.0** | https://github.com/certifi/python-certifi |
| `cffi` | `2.1.1` | MIT-0 | https://github.com/python-cffi/cffi |
| `charset-normalizer` | `3.5.3` | MIT | https://github.com/jawah/charset_normalizer |
| `click` | `8.5.1` | BSD-3-Clause | https://github.com/pallets/click/ |
| `clr_loader` | `0.3.1` | MIT | https://github.com/pythonnet/clr-loader |
| `colorama` | `0.4.6` | BSD-3-Clause | https://github.com/tartley/colorama |
| `decorator` | `5.3.2` | BSD-2-Clause | https://github.com/micheles/decorator |
| `einops` | `0.8.2` | MIT | https://github.com/arogozhnikov/einops |
| `filelock` | `4.6.2` | MIT | https://github.com/tox-dev/filelock |
| `fsspec` | `2026.9.0` | BSD-3-Clause | https://github.com/fsspec/filesystem_spec |
| `h11` | `0.16.0` | MIT | https://github.com/python-hyper/h11 |
| `hf-xet` | `1.8.2` | Apache-2.0 | https://github.com/huggingface/xet-core |
| `httpcore` / `httpcore2` | `1.0.9` / `2.18.1` | BSD-3-Clause | https://www.encode.io/httpcore/ |
| `httptools` | `0.9.0` | MIT | https://github.com/MagicStack/httptools |
| `idna` | `3.22` | BSD-3-Clause | https://github.com/kjd/idna |
| `Jinja2` | `3.1.6` | BSD-3-Clause | https://github.com/pallets/jinja/ |
| `joblib` | `1.6.0` | BSD-3-Clause | https://joblib.readthedocs.io |
| `julius` | `0.2.8` | MIT | https://github.com/adefossez/julius |
| `lazy-loader` | `0.6` | BSD-3-Clause | https://github.com/scientific-python/lazy-loader |
| `librosa` | `1.0.1` | ISC | https://librosa.org |
| `llvmlite` | `0.50.0` | BSD-2-Clause AND Apache-2.0 WITH LLVM-exception | http://llvmlite.readthedocs.io |
| `MarkupSafe` | `3.0.4` | BSD-3-Clause | https://github.com/pallets/markupsafe/ |
| `ml_collections` | `1.1.0` | Apache-2.0 | https://github.com/google/ml_collections |
| `mpmath` | `1.3.0` | BSD-3-Clause | http://mpmath.org/ |
| `msgpack` | `1.2.4` | Apache-2.0 | https://msgpack.org/ |
| `networkx` | `3.7` | BSD-3-Clause | https://networkx.org/ |
| `numba` | `0.68.1` | BSD-2-Clause | https://numba.pydata.org |
| `onnx` / `onnx2torch-py313` | `1.25.0.dev` / `1.6.0` | Apache-2.0 | https://onnx.ai/ / https://enot.ai |
| `packaging` | `26.4` | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| `pillow` | `13.0.0` | MIT-CMU | https://github.com/python-pillow/Pillow |
| `pooch` | `1.9.0` | BSD-3-Clause | https://github.com/fatiando/pooch |
| `protobuf` | `7.37.0` | BSD-3-Clause | https://developers.google.com/protocol-buffers/ |
| `proxy_tools` | `0.1.0` | MIT | https://github.com/jtushman/proxy_tools |
| `pycparser` | `3.12` | BSD-3-Clause | https://github.com/eliben/pycparser |
| `pydantic_core` | `2.50.5` | MIT | https://github.com/pydantic/pydantic |
| `pydub` | `0.25.1` | MIT | http://pydub.com |
| `python-dotenv` | `1.2.4` | BSD-3-Clause | https://github.com/theskumar/python-dotenv |
| `pythonnet` | `3.2.1` | MIT | https://pythonnet.github.io/ |
| `PyYAML` | `6.0.5` | MIT | https://pyyaml.org/ |
| `requests` | `2.34.2` | Apache-2.0 | https://github.com/psf/requests |
| `resampy` | `0.4.3` | ISC | https://github.com/bmcfee/resampy |
| `rotary-embedding-torch` | `0.6.5` | MIT | https://github.com/lucidrains/rotary-embedding-torch |
| `samplerate` | `0.1.0` | MIT | https://github.com/tuxu/python-samplerate |
| `scikit-learn` | `1.10.0` | BSD-3-Clause | https://scikit-learn.org |
| `six` | `1.17.0` | MIT | https://github.com/benjaminp/six |
| `soxr` | `1.2.0` | **LGPL-2.1-or-later** | https://github.com/dofuuz/python-soxr |
| `starlette` | `1.11.0` | BSD-3-Clause | https://github.com/Kludex/starlette |
| `sympy` | `1.14.0` | BSD-3-Clause | https://sympy.org |
| `threadpoolctl` | `3.8.0` | BSD-3-Clause | https://github.com/joblib/threadpoolctl |
| `tqdm` | `4.70.2` | **MPL-2.0** AND MIT | https://tqdm.github.io |
| `typing_extensions` | `4.16.0` | PSF-2.0 | https://github.com/python/typing_extensions |
| `urllib3` | `2.8.1` | MIT | https://github.com/urllib3/urllib3 |
| `watchfiles` | `1.3.0` | MIT | https://github.com/samuelcolvin/watchfiles |
| `websockets` | `17.4` | BSD-3-Clause | https://github.com/python-websockets/websockets |

> **Special Upstream Dependency Disclosure (`diffq` / `diffq-fixed`):**
> `audio-separator` (`0.45.0`) currently declares a transitive dependency on `diffq` (non-Windows) / `diffq-fixed` (`0.2.4`, Windows). Its package metadata states **`Creative Commons Attribution-NonCommercial 4.0 International (CC-BY-NC-4.0)`**, which is **not** an OSI-approved open-source license and restricts commercial use. Alchemix itself does not vendor or redistribute `diffq`/`diffq-fixed` in its repository or release installers (it is resolved from PyPI by `uv` on the end user's system). Users intending commercial usage should review `diffq`/`diffq-fixed` terms carefully. Future releases will evaluate removing or replacing this transitive requirement if upstream `audio-separator` makes it optional.

---

## 3. Frontend Dependencies (`frontend/package-lock.json`)

| Package | Version | License | Scope |
| :--- | :---: | :--- | :--- |
| `wavesurfer.js` *(core only; no commercial plugins)* | `7.12.12` | BSD-3-Clause | Runtime |
| `vite` | `5.4.21` | MIT | Build-time (dev) |
| `typescript` | `5.9.3` | Apache-2.0 | Build-time (dev) |
| `esbuild` *(+ platform binaries `@esbuild/*`)* | `0.21.5` | MIT | Build-time (dev) |
| `rollup` *(+ platform binaries `@rollup/*`)* | `4.71.1` | MIT | Build-time (dev) |
| `postcss` | `8.5.35` | MIT | Build-time (dev) |
| `nanoid` | `3.3.20` | MIT | Build-time (dev) |
| `picocolors` | `1.1.1` | ISC | Build-time (dev) |
| `source-map-js` | `1.3.0` | BSD-3-Clause | Build-time (dev) |
| `@types/estree` | `1.0.11` | MIT | Build-time (dev) |
| `fsevents` *(macOS optional)* | `2.3.3` | MIT | Build-time (dev) |

---

## 4. Bundled Offline Fonts (`frontend/public/fonts/`)

| Font Family | Files | License |
| :--- | :--- | :--- |
| `Uncial Antiqua` | `UncialAntiqua-Regular.woff2` | **SIL Open Font License 1.1 (SIL OFL 1.1)** |
| `Almendra` | `Almendra-Regular.woff2`, `Almendra-Bold.woff2`, `Almendra-Italic.woff2` | **SIL Open Font License 1.1 (SIL OFL 1.1)** |

*Web Audio API* is a W3C open web standard provided natively by the operating system WebView (Edge WebView2 / WKWebView / WebKit2GTK).

---

## 5. Pre-Trained AI Models (`manifests/models_manifest.json`)

All models are downloaded directly from public, non-gated repositories (`gated: false`) upon user selection; none are bundled in the repository or installers.

| Model ID | Name | License | Primary Source |
| :--- | :--- | :---: | :--- |
| `mdx23c_instvoc_hq` | MDX23C InstVoc HQ | MIT | Hugging Face (`lainlives/audio-separator-models-old` / `Politrees/UVR_resources`) |
| `htdemucs_v4` | HTDemucs v4 (4-Stem) | MIT | Hugging Face (`puar-playground/htdemucs`) / `dl.fbaipublicfiles.com` |
| `htdemucs_6s` | HTDemucs 6s (6-Stem) | MIT | Hugging Face (`puar-playground/htdemucs`) / `dl.fbaipublicfiles.com` |
| `mel_band_roformer_vocals` | Mel-Band RoFormer Vocals | MIT | Hugging Face (`becruily/mel-band-roformer-vocals` / `Sucial/MSST-WebUI`) |
| `mel_band_roformer_inst` | Mel-Band RoFormer Instrumental | MIT | Hugging Face (`becruily/mel-band-roformer-instrumental` / `Sucial/MSST-WebUI`) |
| `bs_roformer_viperx_1297` | BS-RoFormer Viperx 1297 | MIT | Hugging Face (`Politrees/UVR_resources`) / `TRvlvr/model_repo` |
| `bs_roformer_sw_6s` | BS-RoFormer-SW (6-Stem) | MIT | Hugging Face (`Noshibest/BS-Roformer-SW` / `FractalSurfer/BS-RoFormer-SW-6stem` / `Politrees/UVR_resources`) |

---

## 6. Build, Testing & Packaging Tools

| Tool | Role | License | Notes |
| :--- | :--- | :--- | :--- |
| `uv` *(Astral)* | Python package/venv manager *(bundled in release installers)* | MIT / Apache-2.0 | https://github.com/astral-sh/uv |
| `PyInstaller` | Frozen bootstrapper packager (build-time) | **GPLv2 with Bootloader Exception** | Exception explicitly allows distributing non-GPL binaries built with PyInstaller. |
| `NSIS` | Windows installer generator (build-time) | zlib/libpng | https://nsis.sourceforge.io/ |
| `AppImageKit` (`appimagetool`) | Linux AppImage packager (build-time) | MIT | https://github.com/AppImage/AppImageKit |
| `hatchling` | Python build backend (build-time) | MIT | https://github.com/pypa/hatch |
| `ruff` | Python linter & formatter (dev/CI) | MIT | https://docs.astral.sh/ruff |
| `mypy` | Python static typechecker (dev/CI) | MIT | https://www.mypy-lang.org/ |
| `pytest` | Python test runner (dev/CI) | MIT | https://docs.pytest.org/ |
| `pytest-asyncio` | Async test plugin (dev/CI) | Apache-2.0 | https://github.com/pytest-dev/pytest-asyncio |
| `pathspec` *(dev/CI transitive)* | Pattern matcher | **MPL-2.0** | https://github.com/cpburnz/python-pathspec |

---

## 7. License Obligation Summary

* **MIT / BSD-2-Clause / BSD-3-Clause / ISC / Apache-2.0 / MIT-0 / PSF-2.0 / zlib:** Retain copyright notices and license disclaimers (covered here and in upstream packages).
* **LGPL-2.1 (`libsndfile`, `soxr`):** Dynamically loaded/linked unmodified as standard Python wheel libraries; users may replace the wheel/library in their `.venv`.
* **MPL-2.0 (`certifi`, `tqdm`, `pathspec`):** Used unmodified; file-level copyleft applies only to modifications of those upstream files.
* **SIL OFL 1.1 (`Uncial Antiqua`, `Almendra`):** Fonts are bundled unmodified in `frontend/public/fonts/` and not sold standalone.
* **GPLv2 with Bootloader Exception (`PyInstaller`):** Used at build time; the exception permits distributing the resulting Alchemix launcher under the MIT License.
* **`CC-BY-NC-4.0` (`diffq` / `diffq-fixed`, transitive via `audio-separator`):** Disclosed above; not vendored in this repository or installers.
