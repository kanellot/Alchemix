# Alchemix (v0.1.0)

**100% local desktop AI audio separation studio** — *Estudio de escritorio 100 % local para separación de audio con IA*.

---

## English

Alchemix is an open-source, offline-first desktop application for extracting **Acapella**, **Instrumental**, and multi-track **Stems** (4 or 6 tracks) from `WAV`, `FLAC`, and `MP3` files with zero cloud dependencies, zero mandatory accounts/tokens, and a **Zero-Idle VRAM/RAM** isolated subprocess inference architecture.

### Key Features (v0.1.0)

* **3 Separation Tasks:** Acapella (vocals), Instrumental, and Stems (`vocals`, `drums`, `bass`, `guitar`, `piano`, `other`).
* **3 Atomic Quality Modes:** `light` (CPU/iGPU friendly), `normal` (6+ GB VRAM / 16 GB Apple Silicon), and `studio` (8+ GB VRAM / 24+ GB Apple Silicon, including sequential Instrumental ensemble).
* **Single Unified Inference Stack (v0.1.0):** PyTorch (`PyTorchBackend`) with native `.ckpt`/`.th` checkpoints across `cuda` (NVIDIA `>= sm_75`), `rocm` (AMD RDNA 3/4 on Win11 [tracked in E26] / Linux), `xpu` (Intel Arc / Core Ultra), `macos` (Apple Silicon `arm64` macOS 14+ PyTorch MPS), and `cpu` (`light` mode only).
* **100% MIT Open-Source Models (`gated: false`):** MDX23C InstVoc HQ, HTDemucs v4, HTDemucs 6s, Mel-Band RoFormer, and BS-RoFormer.
* **Lossless Linear PCM Output:** Direct `WAV` (`PCM_24`, 44.1 kHz) output with collision-safe folder numbering (`_1`, `_2`, ...).
* **Trilingual UI (`CAT | ES | EN`):** Native desktop window (`pywebview`) + Web Audio API multitrack player with Solo/Mute and `wavesurfer.js` core.

---

## Español

Alchemix es una aplicación de escritorio open source y 100 % local para extraer **Acapella**, **Instrumental** y **Stems** (4 o 6 pistas) a partir de archivos `WAV`, `FLAC` y `MP3`, sin nube, sin cuentas ni tokens obligatorios y con ejecución aislada en subprocesos (**Zero-Idle VRAM/RAM**).

### Características Principales (v0.1.0)

* **3 Tareas de Separación:** Acapella (voz), Instrumental y Stems (`vocals`, `drums`, `bass`, `guitar`, `piano`, `other`).
* **3 Modos Atómicos de Calidad:** `light` (apto para CPU/iGPU), `normal` (≥ 6 GB VRAM / 16 GB Apple Silicon) y `studio` (≥ 8 GB VRAM / ≥ 24 GB Apple Silicon, con Ensemble secuencial para Instrumental).
* **Motor Único Unificado (v0.1.0):** PyTorch (`PyTorchBackend`) con checkpoints nativos `.ckpt`/`.th` en `cuda` (NVIDIA `>= sm_75`), `rocm` (AMD RDNA 3/4 en Win11 [seguimiento en E26] / Linux), `xpu` (Intel Arc / Core Ultra), `macos` (Apple Silicon `arm64` macOS 14+ PyTorch MPS) y `cpu` (solo modo `light`).
* **Modelos 100 % MIT (`gated: false`):** MDX23C InstVoc HQ, HTDemucs v4, HTDemucs 6s, Mel-Band RoFormer y BS-RoFormer.
* **Salida PCM Lineal Sin Pérdida:** Archivos `WAV` (`PCM_24`, 44.1 kHz) con numeración anti-colisión (`_1`, `_2`, ...).
* **Interfaz Trilingüe (`CAT | ES | EN`):** Ventana nativa (`pywebview`) y reproductor multipista Web Audio API con Solo/Mute y `wavesurfer.js` core.

---

## Development Setup / Entorno de Desarrollo

```bash
# Install Python environment with target backend (cuda | rocm | xpu | macos | cpu)
uv sync --extra cpu --dev

# Run unit tests
uv run pytest tests/
```

## License / Licencia

MIT License. See individual model and runtime specifications in `manifests/models_manifest.json` and `spec/`.
