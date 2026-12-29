# Alchemix (v0.1.0)

**100% local desktop AI audio separation studio** — *Estudio de escritorio 100 % local para separación de audio con IA*.

---

## English

Alchemix is an open-source, offline-first desktop application for extracting **Acapella**, **Instrumental**, and multi-track **Stems** (4 or 6 tracks) with zero cloud dependencies, zero mandatory accounts/tokens, and a **Zero-Idle VRAM/RAM** isolated subprocess inference architecture. Its trilingual UI (`CAT | ES | EN`, defaulting to Spanish) pairs a native `pywebview` desktop window with a synchronized Web Audio API multitrack player.

### Alpha Testing / Installation

1. Download the single-file installer for your platform from **GitHub Releases**:
   * **Windows (`x64`):** `Alchemix-x64-windows.exe`
   * **Linux (`x86_64`):** `Alchemix-x86_64-linux.AppImage`
   * **macOS (Apple Silicon `arm64`):** `Alchemix-arm64-macos.dmg`
2. On first launch, Alchemix automatically detects your hardware and sets up an isolated Python `.venv` via `uv` — no global Python or PATH changes required.
3. **Note:** Alpha builds are currently **unsigned** (you may see a **Windows SmartScreen** or **macOS Gatekeeper** prompt on first run).

### Quick Start (Mini-Manual)

1. **Load audio:** Open or drop a `WAV`, `FLAC`, or `MP3` file (also supports `OGG`, `AIFF`, `AIF`).
2. **Choose & download a quality mode:** Pick `light`, `normal`, or `studio`. Downloads are atomic per mode and show a **blue** progress bar.
3. **Separate:** Press the main action button (`✦ DALE VA` / `✦ FOT-LI` / `✦ JUST DO IT`) and choose **Acapella**, **Instrumental**, or **Stems**. Extraction runs in an isolated subprocess with a **red** progress bar and transactional cancel.
4. **Preview:** Play the synchronized tracks with **Solo / Mute** and mutual pause (`stopAll()`).
5. **Auto-saved lossless output:** Results are saved automatically as **`WAV` (`PCM_24`, 44.1 kHz)** in `~/Music/Alchemix` (`%USERPROFILE%\Music\Alchemix` on Windows) using anti-collision folder numbering (`_1`, `_2`, ...).

### Quality Modes & Hardware

Alchemix uses a single unified **`PyTorch`** backend with 7 MIT-licensed, non-gated (`gated: false`) models:

| Backend | Platform / Hardware | Modes Available |
| :--- | :--- | :--- |
| `cuda` (`cu130`) | NVIDIA Turing (`sm_75`+) on Windows / Linux | `light`, `normal`, `studio` (VRAM-gated) |
| `rocm` | AMD GPUs on Linux (`/dev/kfd`); native Windows 11 RDNA 3/4 wheels planned for a future update | `light`, `normal`, `studio` (VRAM-gated) |
| `xpu` | Intel Arc / Core Ultra | `light`, `normal`, `studio` (VRAM-gated) |
| `macos` (MPS) | Apple Silicon (`arm64`, macOS 14+) | `light` (8 GB+), `normal` (16 GB+), `studio` (24 GB+) |
| `cpu` | Fallback when no supported GPU backend is available | `light` only |

* **Diagnostic Logs:** Toggleable in **Settings** (enabled by default), stored as up to 5 rotating plain-text files in `<data_dir>/logs/` with secret redaction.
* **Install, Update & Clean Uninstall:** Upgrading in place preserves `models/`, `.venv/`, `uv/`, `logs/`, and `config.json`. Exported audio in `output_dir` is **never** deleted.
  * **Windows:** Uninstall from **Settings → Apps** (or **Control Panel → Programs and Features**). Removes `%LOCALAPPDATA%\Alchemix` (`.venv/`, `models/`, `uv/`, `logs/`, `app/`), `%APPDATA%\Alchemix` (`config.json`), shortcuts, and registry entries while preserving `output_dir`.
  * **macOS:** Use **Settings → Uninstall Alchemix…** to remove `Alchemix.app`, `~/Library/Application Support/Alchemix`, caches, logs, preferences, saved state, and WebKit/HTTP storage (or remove manually / via `python3 scripts/uninstall.py --include-os-traces`).
  * **Linux:** Use **Settings → Uninstall Alchemix…** to remove the `.AppImage`, XDG data/config/cache/state dirs, and `alchemix*.desktop`/icon files (or remove manually / via `python3 scripts/uninstall.py --include-os-traces`).
  * Full per-OS guide: [docs/usuarios/README.md](./docs/usuarios/README.md).

---

## Español

Alchemix es una aplicación de escritorio open source y 100 % local para extraer **Acapella**, **Instrumental** y **Stems** (4 o 6 pistas), sin nube, sin cuentas ni tokens obligatorios y con ejecución aislada en subprocesos (**Zero-Idle VRAM/RAM**). Su interfaz trilingüe (`CAT | ES | EN`, por defecto en español) combina una ventana nativa `pywebview` con un reproductor multipista sincronizado Web Audio API.

### Pruebas Alpha / Instalación

1. Descarga el instalador de archivo único para tu sistema desde **GitHub Releases**:
   * **Windows (`x64`):** `Alchemix-x64-windows.exe`
   * **Linux (`x86_64`):** `Alchemix-x86_64-linux.AppImage`
   * **macOS (Apple Silicon `arm64`):** `Alchemix-arm64-macos.dmg`
2. Al abrir Alchemix por primera vez, detecta tu hardware automáticamente y crea un entorno aislado `.venv` mediante `uv`, sin tocar el Python global ni el `PATH` del sistema.
3. **Nota:** Las compilaciones alpha actualmente **no están firmadas** (pueden mostrar avisos de **Windows SmartScreen** o **macOS Gatekeeper** en la primera ejecución).

### Inicio Rápido (Mini-Manual)

1. **Carga un audio:** Abre o arrastra un archivo `WAV`, `FLAC` o `MP3` (también compatible con `OGG`, `AIFF`, `AIF`).
2. **Elige y descarga un modo de calidad:** `light`, `normal` o `studio`. La descarga es atómica por modo y muestra una barra de progreso **azul**.
3. **Separa:** Pulsa el botón principal (`✦ DALE VA` / `✦ FOT-LI` / `✦ JUST DO IT`) y elige **Acapella**, **Instrumental** o **Stems**. La extracción corre en un subproceso aislado con barra de progreso **roja** y cancelación transaccional.
4. **Escucha:** Previsualiza las pistas sincronizadas con **Solo / Mute** y pausa mutua (`stopAll()`).
5. **Guardado automático sin pérdida:** Los resultados se guardan automáticamente como **`WAV` (`PCM_24`, 44.1 kHz)** en `~/Music/Alchemix` (`%USERPROFILE%\Music\Alchemix` en Windows) con numeración anti-colisión (`_1`, `_2`, ...).

### Modos de Calidad y Hardware

Alchemix utiliza un único motor **`PyTorch`** unificado con 7 modelos bajo licencia MIT (`gated: false`):

| Backend | Plataforma / Hardware | Modos Disponibles |
| :--- | :--- | :--- |
| `cuda` (`cu130`) | NVIDIA Turing (`sm_75`+) en Windows / Linux | `light`, `normal`, `studio` (según VRAM) |
| `rocm` | GPU AMD en Linux (`/dev/kfd`); wheels nativos para Windows 11 RDNA 3/4 previstos en una futura actualización | `light`, `normal`, `studio` (según VRAM) |
| `xpu` | Intel Arc / Core Ultra | `light`, `normal`, `studio` (según VRAM) |
| `macos` (MPS) | Apple Silicon (`arm64`, macOS 14+) | `light` (8 GB+), `normal` (16 GB+), `studio` (24 GB+) |
| `cpu` | Respaldo cuando no hay GPU compatible disponible | Solo `light` |

* **Logs de diagnóstico:** Activables desde **Ajustes** (activos por defecto); hasta 5 archivos rotativos en texto plano dentro de `<data_dir>/logs/` con ocultación de secretos.
* **Instalación, Actualización y Desinstalación Limpia:** Actualizar encima de una instalación previa conserva `models/`, `.venv/`, `uv/`, `logs/` y `config.json`. Los audios exportados en `output_dir` **nunca** se borran.
  * **Windows:** Desinstala desde **Configuración → Aplicaciones** (o **Panel de Control → Programas y características**). Elimina `%LOCALAPPDATA%\Alchemix` (`.venv/`, `models/`, `uv/`, `logs/`, `app/`), `%APPDATA%\Alchemix` (`config.json`), accesos directos y registro, conservando `output_dir`.
  * **macOS:** Usa **Ajustes → Desinstalar Alchemix…** para eliminar `Alchemix.app`, `~/Library/Application Support/Alchemix`, cachés, logs, preferencias, estado guardado y datos de WebKit/HTTPStorage (o manualmente / vía `python3 scripts/uninstall.py --include-os-traces`).
  * **Linux:** Usa **Ajustes → Desinstalar Alchemix…** para eliminar el `.AppImage`, los directorios XDG de datos/configuración/caché/estado y las entradas `alchemix*.desktop`/iconos (o manualmente / vía `python3 scripts/uninstall.py --include-os-traces`).
  * Guía completa por SO: [docs/usuarios/README.md](./docs/usuarios/README.md).

---

## Development Setup & Verification / Desarrollo y Verificación

```bash
# Install Python environment (backend extra: cuda | rocm | xpu | macos | cpu)
uv sync --extra cpu --dev

# Install frontend dependencies
npm --prefix frontend ci

# Run tests, lint, typecheck, and local build
uv run pytest tests/ -v
uv run ruff check .
uv run mypy src/ launcher/
python scripts/build_local.py
```

## Documentation & Licenses / Documentación y Licencias

* User Guide / Guía de Usuario: [docs/usuarios/README.md](./docs/usuarios/README.md)
* Developer Guide / Guía de Desarrollo: [docs/developers/README.md](./docs/developers/README.md)
* Project License / Licencia del Proyecto: [LICENSE](./LICENSE) (**MIT**)
* Third-Party & Model Notices / Avisos de Terceros y Modelos: [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md) — *Note: `audio-separator` transitively installs `diffq`/`diffq-fixed` (`CC-BY-NC-4.0`) from PyPI at runtime; it is not vendored by Alchemix.*
