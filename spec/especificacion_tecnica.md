---
doc_id: SPEC-TECH
version: "0.1.11"
spec_series: "0.1"
implements_functional: "0.1.4"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2027-01-02"
---

# Especificación Técnica — Alchemix (v0.1.11)

> **Propósito del documento:** Definir la arquitectura de software, los contratos de módulos e interfaces (Python, REST/WebSocket, JSON), el pipeline de gráficos UI (`vector_svg_and_webgl`), los umbrales exactos de hardware, el entorno de desarrollo local y la estrategia de CI/CD para implementar **Alchemix v0.1.x**, cumpliendo estrictamente [especificacion_funcional.md](./especificacion_funcional.md) (`SPEC-FUNC v0.1.4`), [arquitectura_software.md](./arquitectura_software.md) (`SPEC-ARCH v0.1.4`), [ui_design_reference.md](../docs/developers/ui_design_reference.md) (`DOC-DEV-UI v0.1.7`) y los 11 registros de [ADRs.md](./ADRs.md) (`SPEC-ADR v0.1.4`).

---

## 1. Visión Arquitectónica y Estructura del Repositorio

### 1.1. Arquitectura General del Sistema

**Alchemix** sigue una arquitectura de **aplicación de escritorio híbrida 100 % local** compuesta por cuatro planos desacoplados (más el pipeline *build-time* de gráficos UI):

1. **Plano de Arranque y Provisionamiento (`launcher/`):** *Thin Bootstrapper* ligero (`< 80 MB`) sin dependencias pesadas que reutiliza la base 100 % stdlib `src/alchemix/platform/` (en dirección estricta `launcher → alchemix.platform`), aplica arranque optimista (*fast-path*) por hash de `uv.lock` y, cuando sincroniza o recupera el entorno, provisiona Python (`python-build-standalone`) y `.venv` con `uv sync --extra <backend>` (ADR-003).
2. **Plano de Presentación (`frontend/` + `pywebview`):** Ventana nativa del SO (`pywebview`, ADR-001) que renderiza un bundle estático ligero (Vite + TypeScript + `wavesurfer.js` core + Web Audio API + `i18n/{cat,es,en}.json` + SVG vectorial nativo y piedra WebGL 3-Pass *event-driven* con 0 % GPU en reposo e iconos SVG en `frontend/public/assets/ui/`, ADR-002, ADR-009, ADR-011) servido localmente por FastAPI.
3. **Plano de Control y Servicios (`src/alchemix/`):** Servidor local **FastAPI** enlazado exclusivamente a `127.0.0.1` en puerto efímero con autenticación por token de sesión por arranque. Orquesta configuración (`config.json`), catálogo (`models_manifest.json`), descargas transaccionales, decodificación/picos de audio (`soundfile`) y ciclo de vida de trabajos.
4. **Plano de Cómputo Aislado (Subproceso de Inferencia — Política Zero-Idle):** Cada tarea de separación de audio (**Acapella**, **Instrumental**, **Stems**) se ejecuta en un **subproceso hijo aislado** (`spawn`) que carga el modelo (`.ckpt` / `.th`) bajo demanda desde caché local, invoca el `InferenceRouter` sobre el único backend activo de v0.1 (`PyTorchBackend` vía `audio-separator`: `cuda`, `rocm`, `xpu`, `macos` MPS o `cpu`, ADR-004), escribe en `.tmp_<job_id>/` y garantiza cancelación instantánea con 0 residuos (ADR-008) y liberación del 100 % de VRAM/RAM al terminar (ADR-010).

> **Referencia visual y stack consolidado:** Para el diagrama arquitectónico completo, el diagrama de secuencia del ciclo de vida **Zero-Idle** y el inventario consolidado end-to-end del stack open source, consultar [arquitectura_software.md](./arquitectura_software.md) (`SPEC-ARCH v0.1.4`).

```mermaid
flowchart TD
    subgraph Desktop["Ventana Nativa (pywebview: WebView2 / WKWebView / WebKit2GTK)"]
        UI["Frontend Vite + TypeScript + i18n (CAT/ES/EN) + SVG nativo + WebGL event-driven (0 % GPU en reposo)"]
        PLAYER["Reproductor: Web Audio API (AudioContext + GainNodes + stopAll()) + wavesurfer.js core"]
    end

    subgraph Backend["Backend Local FastAPI (127.0.0.1:<puerto_efimero> + X-Session-Token)"]
        API["REST API + WebSocket (/api/v1/*, /ws/events)"]
        CFG["ConfigManager (config.json en platformdirs)"]
        AUDIO["AudioService (soundfile: validación, metadatos, picos)"]
        MOD["ModelManager + ResilientDownloader (*.part + SHA-256)"]
        JOB["JobManager (orquestación + limpieza .tmp_*)"]
    end

    subgraph WorkerProc["Subproceso Hijo Aislado (multiprocessing spawn)"]
        ROUTER["InferenceRouter (Hardware → Backend)"]
        ENG["PyTorchBackend (audio-separator): cuda | rocm | xpu | macos (MPS) | cpu"]
        TMP["Directorio Temporal .tmp_<job_id>/ → WAV PCM_24"]
    end

    UI <-->|"HTTP / WS + Token"| API
    PLAYER <-->|"Streaming Audio + Peaks JSON"| API
    API --> CFG
    API --> AUDIO
    API --> MOD
    API --> JOB
    JOB -->|"Spawn / Terminate / Progress IPC"| WorkerProc
    ROUTER --> ENG
    ENG --> TMP
    TMP -->|"Move atómico al completar"| OUT["Carpeta Destino Usuario (<cancion>_<tarea>[_N]/)"]
```

---

### 1.2. Estructura del Repositorio

```text
Alchemix/
├── .github/
│   └── workflows/
│       ├── ci.yml                     # Lint, mypy, pytest, check_versions.py, uv lock --check, vite build
│       └── release.yml                # Matriz Win/Linux/macOS invocando scripts/build_local.py + SHA256SUMS
├── docs/
│   ├── usuarios/                      # Guía de usuario final (mantenida por Specs Agent)
│   └── developers/                    # Documentación técnica, arquitectura y ui_design_reference.md
├── frontend/
│   ├── package.json                   # Dependencias mínimas: vite, typescript, wavesurfer.js (core)
│   ├── tsconfig.json                  # Tipado estricto TypeScript
│   ├── vite.config.ts                 # Proxy dev hacia 127.0.0.1:8765 y build estático a frontend/dist/
│   ├── index.html
│   ├── public/                        # Versionado en Git sin Git LFS (~1–2 MB totales)
│   │   ├── fonts/                     # Tipografías OFL 1.1 locales (*.woff2: Uncial Antiqua, Almendra)
│   │   └── assets/
│   │       └── ui/                    # 11 iconos SVG exportados + bake_manifest.json (vector_svg_and_webgl, hash de ui_graphics/)
│   ├── dist/                          # Ignorado en Git; bundle estático generado por Vite (servido por FastAPI)
│   └── src/
│       ├── main.ts                    # Punto de entrada y gestor de vistas (Wizard / Main / Modos)
│       ├── graphics/                  # Renderizado runtime: svgRenderer.ts y stoneWebGL.ts (event-driven)
│       ├── styles/                    # fonts.css (@font-face local) y theme-bg2.css (paleta BG2 y fallback sin WebGL)
│       ├── api/                       # client.ts (REST + X-Session-Token) y events.ts (WebSocket /ws/events)
│       ├── audio/                     # coordinator.ts (stopAll()), multitrack.ts (GainNodes), waveform.ts
│       ├── i18n/
│       │   ├── index.ts               # Cargador i18n (orden selector: CAT | ES | EN; fallback: en)
│       │   ├── cat.json               # Traducciones en catalán
│       │   ├── es.json                # Traducciones en español
│       │   └── en.json                # Traducciones en inglés (idioma por defecto / fallback)
│       └── ui/                        # TopBar.ts, MainWorkspace.ts, OnboardingWizard.ts, ExtractTaskModal.ts,
│                                      # TaskProgressModal.ts, ModeManagerView.ts, SettingsModal.ts,
│                                      # ErrorModal.ts, DownloadProgressModal.ts, WindowResizeHandles.ts
├── launcher/
│   ├── __init__.py
│   ├── bootstrap.py                   # Bootstrapper optimista (hash uv.lock) + uv sync + smoke test post-sync (importa alchemix.platform)
│   └── entrypoint.py                  # Lanzador congelado Thin Bootstrapper (log único, fast-path y recuperación reactiva máx. 1 reintento)
├── manifests/
│   └── models_manifest.json           # Catálogo versionado de modelos v0.1 (URLs, SHA-256, licencias, VRAM)
├── scripts/
│   ├── bake_ui_assets.py              # Pipeline local dev (100 % stdlib, sin Playwright/Chromium/Pillow): exporta 11 iconos SVG + bake_manifest.json (excluido del release)
│   ├── build_local.py                 # Script único multiplataforma de build/despliegue local y CI (valida hash UI y --check-stdlib-boundary, --paths src, excluye ui_graphics/, bake_ui_assets.py, dev_engines.py y packaging/)
│   ├── dev_engines.py                 # Helper manual multi-venv en Windows (stdlib, excluido de CI/release)
│   ├── packaging/                     # Plantillas PyInstaller, NSIS (.exe), AppRun/desktop (.AppImage)
│   └── uninstall.py                   # Desinstalación limpia completa 100 % stdlib (incluido en el archive de release por build_local.py)
├── spec/
│   ├── especificacion_funcional.md    # SPEC-FUNC v0.1.4
│   ├── especificacion_tecnica.md      # SPEC-TECH v0.1.11 (este documento)
│   ├── arquitectura_software.md       # SPEC-ARCH v0.1.4 (arquitectura visual, Zero-Idle y stack completo)
│   ├── ADRs.md                        # SPEC-ADR v0.1.4 (ADR-001 a ADR-011)
│   ├── FASES_DEL_PROYECTO.md          # SPEC-PHASES v0.1.3 (Fase 0 doc, Fase 1 impl v0.1, Fase 2 QA Win, Fase 3 alpha)
│   └── VERSIONS.md                    # Registro central de versiones
├── src/
│   └── alchemix/
│       ├── __init__.py                # __version__ = "0.1.0" (barrera 100 % stdlib validada en build/release/test AST)
│       ├── app.py                     # Thin entrypoint: higiene de arranque, FastAPI 127.0.0.1:0 y enlace con desktop/
│       ├── assets/                    # Iconos oficiales del caldero dorado (alchemix.{ico,icns,png})
│       ├── desktop/                   # Integración de ventana nativa frameless, iconos y ciclo de vida (pywebview)
│       │   ├── __init__.py            # Re-exportación pública del subpaquete desktop
│       │   ├── app_icon.py            # Resolución/aplicación de icono nativo (assets/, Win HICON/AppUserModelID, macOS Dock)
│       │   ├── window_bounds.py       # Límites frameless exactos, arrastre/resize Win32 y reconciliación sleep/wake
│       │   └── window_lifecycle.py    # WindowLifecycleController (eventos nativos, timers debounced y cierre limpio)
│       ├── platform/                  # Subpaquete compartido 100 % stdlib (sin terceros ni imports del resto de alchemix)
│       │   ├── __init__.py            # Docstring normativo de barrera stdlib (importado por launcher/ y core/)
│       │   ├── hardware.py            # Sondeo OS/GPU/VRAM/RAM/drivers + serialización JSON HardwareProfile (stdlib + ctypes)
│       │   └── logging_base.py        # Redacción de secretos, rotación MAX_LOG_FILES y handlers stdlib de archivo de log
│       ├── core/
│       │   ├── config.py              # ConfigManager (platformdirs + escritura atómica config.json)
│       │   ├── cpu_tuning.py          # Detección de topología P/E-core, EcoQoS off y política dinámica de hilos
│       │   ├── logging_utils.py       # DiagnosticLogManager y resolve_session_log_path (reutiliza ALCHEMIX_LOG_PATH en append)
│       │   ├── runtime_backend.py     # Backend efectivo (override > config > detected > fallback; lee ALCHEMIX_HARDWARE_PROFILE)
│       │   ├── jobs.py                # JobManager (subproceso spawn, .tmp_<job_id>/, cancelación, numeración)
│       │   └── errors.py              # Jerarquía tipada de errores, warnings WARN_* y claves i18n
│       ├── audio_io/
│       │   └── audio.py               # AudioService (soundfile: validación, metadatos, picos y WAV PCM_24; NO reproduce)
│       ├── installer/
│       │   ├── manifest.py            # Carga y validación de manifests/models_manifest.json
│       │   ├── downloader.py          # Descarga resiliente por modo (<mode_id>/<model_id>/*.part, >=1.5x espacio, SHA-256)
│       │   └── manager.py             # Almacenamiento atómico por modo (install_mode, activar, reparar, borrar)
│       ├── engines/
│       │   ├── base.py                # Protocol InferenceBackend y dataclasses de entrada/salida
│       │   ├── router.py              # InferenceRouter (hardware efectivo → PyTorchBackend)
│       │   └── pytorch_backend.py     # Único backend activo v0.1: PyTorch (CUDA cu130 / ROCm / XPU / MPS / CPU, .ckpt/.th)
│       ├── tasks/
│       │   ├── base.py                # Contrato común SeparationTask
│       │   ├── acapella.py            # Pipeline Acapella (light / normal / studio)
│       │   ├── instrumental.py        # Pipeline Instrumental (incluye Ensemble secuencial en studio)
│       │   └── stems.py               # Pipeline Stems (HTDemucs 4s / HTDemucs 6s / BS-RoFormer-SW 6s)
│       └── api/
│           ├── server.py              # App FastAPI, middleware de token, estáticos y CORS dev
│           ├── routes_system.py       # /api/v1/system/* (hardware, config, i18n, carpetas, ventana, logs, uninstall)
│           ├── routes_models.py       # /api/v1/models/* y /api/v1/modes/* (catálogo, descarga por modo, activar, reparar, borrar modo)
│           ├── routes_audio.py        # /api/v1/audio/* (carga, metadatos, picos, streaming)
│           ├── routes_jobs.py         # /api/v1/jobs/* (lanzar tarea, cancelar, estado, resultados)
│           └── ws.py                  # WebSocket /ws/events (progreso descargas y tareas en tiempo real)
├── tests/
│   ├── unit/                          # Tests unitarios sin GPU (mocks HW, contratos, manifest, cancelación)
│   └── integration/                   # Tests API FastAPI + AudioService + JobManager con backend simulado
├── ui_graphics/                       # Solo desarrollo (excluido del release): shaders/ (GLSL 3-Pass) y svg_generators/ (ADR-011)
├── LICENSE                            # Licencia MIT del proyecto
├── pyproject.toml                     # Dependencias base, extras mutuamente excluyentes e índices explícitos uv
└── uv.lock                            # Lockfile reproducible multiplataforma
```

> **Invariante de dependencias y barrera 100 % stdlib (`launcher → alchemix.platform`):**
> * `src/alchemix/platform/` (`__init__.py`, `hardware.py`, `logging_base.py`) es un subpaquete estrictamente **100 % librería estándar de Python** (sin imports de terceros ni del resto de `alchemix`), compartido entre `launcher/` y `src/alchemix/core/`.
> * La dirección de dependencia es unidireccional: **`launcher/` importa de `alchemix.platform`**, y **`src/alchemix/` nunca importa de `launcher/`** (la aplicación es 100 % autocontenida en desarrollo o como *wheel*).
> * La barrera stdlib de `src/alchemix/platform/` y `src/alchemix/__init__.py` se protege de forma triple para no romper nunca el límite de **`< 80 MB`** del *Thin Bootstrapper*: (1) validación en build mediante `scripts/build_local.py --check-stdlib-boundary`, (2) puerta explícita en `.github/workflows/release.yml` antes de empaquetar, y (3) test guardián AST en `tests/`.

### 1.3. Contrato de Dependencias Multi-Backend (`pyproject.toml`)

* **Versión de Python soportada:** `requires-python = ">=3.11,<3.13"`.
* **Dependencias base (`dependencies`):** `fastapi`, `uvicorn[standard]`, `pywebview`, `pydantic>=2.9`, `numpy>=1.26`, `scipy>=1.13`, `soundfile>=0.12`, `audio-separator>=0.24` (MIT — `python-audio-separator`, orquestación de arquitecturas MDX23C/RoFormer/Demucs en `engines/`), `huggingface-hub>=0.27`, `platformdirs>=4.3`, `httpx>=0.27`.
* **Extras mutuamente excluyentes (`[tool.uv] conflicts`):** exactamente uno por entorno `.venv` (v0.1 **solo `PyTorch`**, 5 configuraciones):
  * `cuda`: `torch`, `torchaudio` (índice explícito `pytorch-cu130`) — NVIDIA Turing+ (`>= sm_75`, GTX 16xx / RTX 20–50) en Windows/Linux.
  * `rocm`: `torch`, `torchaudio` (índice explícito `pytorch-rocm` / `rocm6.2` en Linux; *pendiente de integración de wheels oficiales AMD ROCm para Windows 11*).
  * `xpu`: `torch`, `torchaudio` (índice explícito `pytorch-xpu`) — Intel Arc / Core Ultra en Windows/Linux.
  * `macos`: `torch`, `torchaudio` (condicionados a `sys_platform == 'darwin' and platform_machine == 'arm64'`, aceleración **`PyTorch MPS`** en macOS 14.0+).
  * `cpu`: `torch`, `torchaudio` (índice explícito `pytorch-cpu`) — fallback universal limitado estrictamente a modo **`light`**.
* **Rutas opcionales futuras (fuera de v0.1 / v0.2+):** CUDA `cu126` (Maxwell/Pascal `< sm_75`), ONNX Runtime / DirectML, OpenVINO y Apple MLX nativo no forman parte de los extras activos de v0.1.
* **Grupo de desarrollo (`[dependency-groups] dev`):** `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy`.
* **Grupo de empaquetado (`[dependency-groups] packaging`):** `pyinstaller` (separado de `dev` para no instalarse en `ci.yml`).

---

## 2. Definición Técnica y Contratos de los 4 Módulos

### 2.1. Módulo 1: Gestión de Motores de Inferencia y Ejecución de Tareas

**Responsabilidad:** Ejecutar el **único backend activo de v0.1 (`PyTorchBackend` vía `audio-separator`, ADR-004)** con formato único **`.ckpt` / `.th`**, ejecutar los pipelines de **Acapella**, **Instrumental** y **Stems** en subproceso aislado bajo política **Zero-Idle** (ADR-010, [arquitectura_software.md](./arquitectura_software.md)), garantizar salida `WAV` PCM lineal (ADR-006) y cancelación transaccional con 0 residuos (ADR-008).

#### Interfaz `InferenceBackend` (`src/alchemix/engines/base.py`)

```python
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Protocol
import numpy as np

BackendName = Literal["pytorch"]
TaskType = Literal["acapella", "instrumental", "stems"]
ModeId = Literal["light", "normal", "studio"]
ProgressCallback = Callable[[float, str], None]  # (progress_0_to_100, stage_key)

@dataclass(frozen=True)
class ModelSpec:
    model_id: str
    local_path: Path
    engine_preference: tuple[BackendName, ...]
    sample_rate: int          # 44100 en v0.1
    stems: tuple[str, ...]    # ej. ("vocals",) o ("vocals","drums","bass","guitar","piano","other")
    chunk_size: int | None = None
    overlap: int = 2

class InferenceBackend(Protocol):
    @property
    def name(self) -> BackendName: ...
    @property
    def device(self) -> str: ...  # "cuda:0", "rocm:0", "xpu:0", "mps", "cpu"

    def smoke_test(self) -> bool:
        """Verifica ejecución mínima de tensor en el dispositivo objetivo."""
        ...

    def load_model(self, spec: ModelSpec) -> None: ...

    def separate(
        self,
        audio: np.ndarray,       # float32, shape (channels, samples) a 44.1 kHz
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, np.ndarray]:  # mapa stem_name -> float32 (channels, samples)
        ...

    def unload(self) -> None:
        """Libera pesos del modelo y ejecuta limpieza de caché VRAM/RAM."""
        ...
```

#### Reglas de Enrutamiento (`InferenceRouter`) y Tabla Maestra Hardware × SO

En **v0.1**, todos los equipos enrutan al único motor **`PyTorchBackend`** (`audio-separator`, modelos **`.ckpt` / `.th`**), aplicando la siguiente matriz normativa (precedencia del backend efectivo: **`override > config > detected > fallback`**):

| SO | Hardware | Config PyTorch | Aceleración | Modos permitidos |
| :--- | :--- | :--- | :---: | :--- |
| **Windows** | NVIDIA `>= sm_75` (GTX 16xx / RTX 20–50) | `cuda` (`cu130`) | GPU | `light` (`<6 GB`), `light+normal` (`6–8 GB`), `light+normal+studio` (`>=8 GB`, *chunking* `<12 GB`) |
| **Windows** | NVIDIA `< sm_75` (GTX 10xx Pascal / GTX 9xx Maxwell) | `cpu` | CPU | `light` únicamente |
| **Windows 11** | AMD RDNA 3/4 (RX 7000/9000, Ryzen AI) | `rocm` *(pendiente de wheels oficiales Win11)* | GPU | según VRAM (`<6` / `6–8` / `>=8 GB`) |
| **Windows 10** | AMD RDNA 3/4 | `cpu` | CPU | `light` únicamente |
| **Windows** | AMD RX 6000 / anteriores, iGPUs antiguas, ARM/Snapdragon, sin GPU | `cpu` | CPU | `light` únicamente |
| **Windows** | Intel Arc / Core Ultra | `xpu` | GPU | según VRAM (`<6` / `6–8` / `>=8 GB`) |
| **Linux** | NVIDIA `>= sm_75` | `cuda` (`cu130`) | GPU | según VRAM (`<6` / `6–8` / `>=8 GB`) |
| **Linux** | AMD ROCm soportado | `rocm` (`rocm6.2`) | GPU | según VRAM (`<6` / `6–8` / `>=8 GB`) |
| **Linux** | Intel Arc / Core Ultra | `xpu` | GPU | según VRAM (`<6` / `6–8` / `>=8 GB`) |
| **Linux** | NVIDIA `< sm_75`, iGPUs antiguas, sin GPU | `cpu` | CPU | `light` únicamente |
| **macOS 14+** | Apple Silicon (`arm64`) | `macos` (`PyTorch MPS`, MLX futuro) | GPU | `light` (`<16 GB`), `light+normal` (`16–24 GB`), `light+normal+studio` (`>=24 GB`) |
| **macOS** | Intel (`x86_64`) o macOS `< 14` | `cpu` | CPU | `light` únicamente |

* En **`cpu`** se fija `torch.set_num_threads(physical_cores)` y solo se permite el modo **`light`**.
* **Fuera de v0.1 (futuro v0.2+):** CUDA `cu126` (Maxwell/Pascal), ONNX Runtime / DirectML (`ORTBackend`), OpenVINO (`OpenVINOBackend`) y Apple MLX nativo (`MLXBackend`).
2. **Pipelines por tarea (`src/alchemix/tasks/`):**
   * **`AcapellaTask`:** Carga el modelo asignado al modo activo (`MDX23C` / `Mel-Band RoFormer Vocals` / `BS-RoFormer Viperx 1297`) y devuelve `{"vocals": ndarray}`.
   * **`InstrumentalTask`:**
     * En `light`: usa `MDX23C InstVoc HQ` y extrae directamente la salida instrumental.
     * En `normal`: usa `Mel-Band RoFormer Inst`.
     * En `studio` (**Ensemble secuencial obligatorio**): carga `BS-RoFormer Viperx 1297` → infiere rama 1 (0–45 % progreso) → `backend.unload()` + limpieza de VRAM → carga `Mel-Band RoFormer Inst` → infiere rama 2 (45–90 % progreso) → `backend.unload()` → promedio ponderado (`0.5 * out_bs + 0.5 * out_mel`, 90–100 %). Nunca coexisten ambos modelos en VRAM.
   * **`StemsTask`:** Carga `HTDemucs v4` (4 pistas: `vocals`, `drums`, `bass`, `other`), `HTDemucs 6s` (6 pistas: añade `guitar`, `piano`) o `BS-RoFormer-SW` (6 pistas) con *chunking* adaptativo si la VRAM libre es `< 12 GB`.

#### Ejecución Aislada, Salida `WAV` PCM y Cancelación Transaccional (`src/alchemix/core/jobs.py`)

* **Validación previa:** Antes de lanzar el subproceso, `JobManager` verifica que: (1) existe un `active_mode` válido e íntegro (si `active_mode is None` o `installed_modes == []` devuelve `ERR_NO_MODE_INSTALLED`; si falta algún archivo o falla SHA-256 en `<models_dir>/<active_mode>/` devuelve `ERR_MODE_INCOMPLETE`), (2) no hay otro trabajo de inferencia activo (v0.1 ejecuta 1 trabajo a la vez), y (3) el espacio libre en el volumen de `output_dir` es `>= 2.0 × estimated_output_bytes` (calculado según duración × pistas × 44.1 kHz × 2 canales × 3 bytes `PCM_24`).
* **Subproceso hijo aislado y política Zero-Idle (ADR-010):** En estado *idle* el proceso padre mantiene **0 modelos cargados en VRAM y RAM**. Cada tarea se crea mediante `multiprocessing.get_context("spawn").Process`, comunicando progreso (`0.0–100.0`, `stage`, incluyendo `"loading_model"`) y resultado/error vía `Queue`. El modelo se carga bajo demanda desde caché local dentro del subproceso y, al finalizar con éxito o cancelarse, el subproceso termina para que el SO libere el **100 % de la VRAM y RAM** de forma instantánea (cero fugas de CUDA/PyTorch/MLX).
* **Directorio temporal transaccional:** El subproceso escribe todos los archivos `WAV` (`soundfile.write(..., samplerate=44100, subtype="PCM_24")`) exclusivamente en `<output_dir>/.tmp_<job_id>/`.
* **Cancelación inmediata (ADR-008):**
  1. `JobManager.cancel(job_id)` marca el estado `cancelling`, invoca `process.terminate()`, espera hasta `2.0 s` (`process.join(timeout=2.0)`) y si sigue vivo invoca `process.kill()` + `process.join()`.
  2. Elimina recursivamente `<output_dir>/.tmp_<job_id>/` con política de reintento breve (hasta 5 intentos × 150 ms en Windows por liberación de descriptores).
  3. Emite evento WebSocket `job.cancelled` garantizando **0 archivos residuales** en disco.
* **Commit atómico y nomenclatura anti-colisión (`SPEC-FUNC §6`):**
  * Al finalizar con éxito, `JobManager` resuelve la carpeta destino evitando sobrescrituras:
    * Base: `<song_stem>_<task>/` (ej. `mi_cancion_acapella/`, `mi_cancion_instrumental/`, `mi_cancion_stems/`).
    * Si ya existe, busca el menor entero `N >= 1` libre: `<song_stem>_<task>_1/`, `<song_stem>_<task>_2/`, etc.
  * Los archivos internos siguen estrictamente:
    * Acapella: `<song_stem>_acapella.wav` (o `<song_stem>_acapella_<N>.wav` si la carpeta lleva sufijo `_<N>`).
    * Instrumental: `<song_stem>_instrumental.wav` (o `_<N>.wav`).
    * Stems: `<song_stem>_stems_<pista>.wav` (ej. `mi_cancion_stems_vocals.wav`, `..._drums.wav`, `..._bass.wav`, `..._guitar.wav`, `..._piano.wav`, `..._other.wav`, con sufijo `_<N>` en caso de colisión).
  * Renombrado atómico `os.replace(tmp_dir, final_dir)` (mismo volumen = operación atómica O(1)).
* **Higiene al arrancar:** Al iniciar `alchemix`, se eliminan automáticamente posibles carpetas huérfanas `.tmp_*` en `output_dir` y archivos `*.part` en el directorio de modelos derivados de cierres abruptos del SO.

---

### 2.2. Módulo 2: Instalador y Gestor de Motores y Modelos

**Responsabilidad:** Detectar el hardware sin PyTorch, provisionar el entorno aislado con `uv`, gestionar descargas resilientes/transaccionales y administrar el almacenamiento **atómico y aislado por modo**.

#### Detección de Hardware Sin Dependencias Pesadas (`src/alchemix/platform/hardware.py`)

Reside en el subpaquete aislado **`src/alchemix/platform/`** (100 % stdlib, sin imports de terceros ni del resto de `alchemix`), compartido por `launcher/` y `src/alchemix/core/` (dirección estricta `launcher → alchemix.platform`; `src/alchemix/` nunca importa de `launcher/`). Devuelve un objeto `HardwareProfile` serializable/deserializable en JSON usando únicamente la librería estándar de Python (`platform`, `subprocess`, `ctypes`, `os`, `pathlib`, `json`):

```python
@dataclass(frozen=True)
class GPUAdapter:
    name: str
    vendor: Literal["nvidia", "amd", "intel", "apple", "unknown"]
    vram_gb: float
    driver_version: str | None
    is_discrete: bool
    score: int  # NVIDIA discreta > AMD discreta > Intel Arc > Apple Silicon > iGPU

@dataclass(frozen=True)
class HardwareProfile:
    os_name: Literal["windows", "linux", "macos"]
    arch: Literal["x86_64", "arm64"]
    os_version: str
    cpu_cores_physical: int
    ram_total_gb: float
    gpus: tuple[GPUAdapter, ...]
    selected_gpu: GPUAdapter | None
    recommended_backend: Literal["cuda", "rocm", "xpu", "macos", "cpu"]
    allowed_modes: tuple[ModeId, ...]
    recommended_mode: ModeId
    warnings: tuple[dict[str, str], ...]  # code, i18n_key, actionable_cmd (opcional)
```

* **Sondeo y mitigaciones obligatorias por plataforma (ADR-003, ADR-004):**
  * **Windows / Linux NVIDIA:** Consulta `nvml.dll` / `/dev/nvidia0` (fallback `nvidia-smi`). Verifica **arquitectura Turing+ (`compute capability >= 7.5`, `sm_75`: GTX 16xx / RTX 20–50)** y driver compatible para **`cuda` (`cu130`)**. Si la GPU es `< sm_75` (Pascal GTX 10xx / Maxwell GTX 9xx) o el driver es incompatible, añade advertencia accionable (`WARN_NVIDIA_DRIVER_OUTDATED` cuando proceda) y degrada a **`cpu` (solo `light`)**.
  * **Windows AMD / Intel:** Enumera **todos** los adaptadores vía DXGI (`dxgi.dll` o `Get-CimInstance Win32_VideoController`), descartando *Microsoft Basic Render Driver* y puntuando para elegir siempre la GPU discreta en portátiles híbridos (Optimus / Switchable Graphics).
    * **Intel Arc / Core Ultra** → `xpu`.
    * **AMD RDNA 3/4 (RX 7000, RX 9000, Ryzen AI) en Windows 11** → `rocm` (*pendiente de integración de wheels oficiales AMD ROCm para Windows 11*; hasta entonces o si falla el *smoke test* → **`cpu` solo `light`**).
    * **AMD RDNA 3/4 en Windows 10, AMD RX 6000 / anteriores, iGPUs antiguas, ARM/Snapdragon o sin GPU** → **`cpu` (solo `light`)**.
  * **Linux:** Comprueba `/dev/nvidia0` + `nvidia-smi` (`cuda` si `>= sm_75`, si no `cpu` solo `light`); `/dev/kfd` + `lspci -nn` (`1002:`) verificando acceso real `os.access("/dev/kfd", os.R_OK | os.W_OK)` (`rocm` `rocm6.2`). Si falta permiso, añade advertencia `WARN_LINUX_KFD_PERMISSIONS` con comando accionable `sudo usermod -aG render,video $USER` y degrada automáticamente a **`cpu` (solo `light`)**. Para Intel Arc / Core Ultra (`8086:`) usa `xpu`.
  * **macOS:** Comprueba `platform.machine()`, `sysctl -n hw.memsize` y `sw_vers -productVersion`. Si `arm64` y macOS `>= 14.0` → **`macos` (`PyTorch MPS`, MLX futuro)**; si `x86_64` o macOS `< 14.0` → **`cpu` (solo `light`)**.

#### Bootstrapper Optimista y Recuperación Reactiva (`launcher/bootstrap.py`, `launcher/entrypoint.py`)

1. Ubica el directorio de datos gestionado (`get_managed_data_dir()`, equivalente a `platformdirs.user_data_dir("Alchemix", appauthor=False)`) y, si `enable_diagnostic_logs != false` en `config.json`, abre el único archivo de log de la sesión usando `alchemix.platform.logging_base` (ver `§4.5`).
2. **Aislamiento de `uv` dentro de `<data_dir>/uv/` (`E36`, `ADR-003`):**
   * Al preparar el entorno de ejecución (`sync_env`) para `uv python install` y `uv sync`, fija explícitamente:
     * `UV_PROJECT_ENVIRONMENT=<data_dir>/.venv`
     * `UV_PYTHON_INSTALL_DIR=<data_dir>/uv/python`
     * `UV_CACHE_DIR=<data_dir>/uv/cache`
   * De este modo, el intérprete Python descargado por `python-build-standalone` y la caché de *wheels* residen íntegramente dentro de `<data_dir>/uv/` y se eliminan por completo al desinstalar Alchemix, **sin modificar ni borrar jamás un `uv` global del usuario** (`~/.local/share/uv`, `~/.cache/uv`, `%APPDATA%\uv`, `%LOCALAPPDATA%\uv`).
   * **Retrocompatibilidad:** en instalaciones previas donde `.venv` ya exista y `.venv/.alchemix_lock_hash` coincida con `uv.lock`, no se fuerza reinstalación ni se rompe el arranque. El aislamiento entra en efecto al crear o resincronizar el entorno.
3. **Estrategia optimista (*fast-path*) por hash de `uv.lock`:**
   * Comprueba la existencia de `.venv` y la coincidencia exacta del hash SHA-256 del `uv.lock` empaquetado contra `.venv/.alchemix_lock_hash`:
     * **Si coincide (`needs_sync == False`):** omite `detect_hardware()` y omite el *smoke test* previo, cierra el `FileHandler` del log de sesión (para evitar bloqueos en Windows) y lanza directamente `python -m alchemix.app` propagando `ALCHEMIX_LOG_PATH`.
     * **Si NO coincide (`needs_sync == True`):** ejecuta `detect_hardware()` desde `alchemix.platform.hardware`, ejecuta `uv python install 3.12` (si hace falta, dentro de `UV_PYTHON_INSTALL_DIR`) y `uv sync --frozen --no-default-groups --extra <backend>` en el `.venv` aislado, ejecuta el *smoke test* mínimo de tensor post-sync (con degradación segura a **`cpu` solo `light`** si el acelerador no responde) y pasa **`ALCHEMIX_HARDWARE_PROFILE`** (JSON serializado) y **`ALCHEMIX_LOG_PATH`** al Proceso 1 para evitar trabajo duplicado.
4. **Recuperación reactiva (máx. 1 reintento):**
   * Si `alchemix.app` falla al arrancar (`returncode != 0` en arranque temprano / fallo de entorno), el launcher reabre el mismo archivo de log en modo *append* (si está habilitado), regenera `.venv` **una única vez** (ejecutando `detect_hardware()` + `uv sync` + *smoke test* post-sync), cierra de nuevo el `FileHandler` y relanza `alchemix.app` con `ALCHEMIX_HARDWARE_PROFILE` y `ALCHEMIX_LOG_PATH`.
   * Si el segundo intento falla, **no vuelve a reintentar**: registra el fallo y expone/eleva el error fatal al usuario.
5. **Ejecución standalone (sin launcher, p. ej. desarrollo / PyCharm):**
   * El Proceso 1 lee `ALCHEMIX_HARDWARE_PROFILE` desde el entorno si está presente y es válido; en caso contrario, ejecuta `alchemix.platform.hardware.detect_hardware()` una sola vez.

#### Descargador Resiliente y Gestor de Modos (`src/alchemix/installer/`)

* **Almacenamiento atómico y aislado por modo (sin compartir archivos entre modos):**
  * Cada modo guarda sus propios checkpoints en un directorio independiente: **`<models_dir>/<mode_id>/<model_id>/<filename>`**.
  * **Sin deduplicación entre modos distintos:** Si un mismo modelo se utiliza en dos modos diferentes (por ejemplo, `mel_band_roformer_inst` en `normal` y `studio`), se descarga y almacena por separado dentro de `<models_dir>/normal/` y `<models_dir>/studio/`. Esta duplicación es intencionada para garantizar máxima simplicidad lógica y borrado atómico sin conteo de referencias cruzadas.
  * **Deduplicación solo intramodo:** Dentro del *mismo* modo, un modelo usado por más de una tarea se guarda una sola vez (ej. `mdx23c_instvoc_hq` para Acapella e Instrumental en `light`, o `bs_roformer_viperx_1297` para Acapella e Instrumental Ensemble en `studio`).
* **Descarga transaccional (`downloader.py`, ADR-008):**
  1. Resuelve la lista única de modelos requeridos por las **3 tareas** de `mode_id` (deduplicando únicamente dentro del mismo modo) y omite archivos ya presentes con SHA-256 válido en `<models_dir>/<mode_id>/` (lo que cubre tanto instalaciones nuevas como reparaciones).
  2. Comprueba espacio libre en disco: exige **`free_bytes >= 1.5 * total_pending_bytes`**; si no alcanza, aborta antes de abrir sockets devolviendo `ERR_INSUFFICIENT_DISK_SPACE`.
  3. Descarga secuencial o con concurrencia máxima de `2` descargas a **`<models_dir>/<mode_id>/<model_id>/<filename>.part`** usando `huggingface_hub` (público, sin token, `gated: false`) con fallback automático a `httpx` streaming + cabecera `Range` ante bloqueos de red.
  4. Emite eventos de progreso (`bytes_downloaded`, `total_bytes`, `speed_bps`, `eta_sec`) por WebSocket cada 200 ms.
  5. Al finalizar, calcula **SHA-256 en streaming**; si coincide con `models_manifest.json`, ejecuta `os.replace(part_path, final_path)` hacia `<models_dir>/<mode_id>/<model_id>/<filename>`. Si falla el hash, borra `.part` y prueba el siguiente `source` del manifiesto.
  6. **Cancelación:** cierra la conexión inmediatamente, elimina todos los `*.part` de la operación cancelada y, si se trataba de la instalación de un modo nuevo (no presente previamente en `installed_modes`), elimina también cualquier archivo/subcarpeta parcial creada dentro de `<models_dir>/<mode_id>/` (0 residuos).
* **Gestor de Modos y Almacenamiento (`manager.py`, `SPEC-FUNC §4`):**
  * `get_modes_summary()` devuelve el estado de cada modo (`installed` | `incomplete` | `not_installed`), su espacio individual real en disco (`<models_dir>/<mode_id>/`) y el desglose informativo de sus modelos por tarea (`acapella`, `instrumental`, `stems`). *(No se requiere ni se muestra un total global de espacio ocupado en disco en la UI.)*
  * `install_mode(mode_id)`:
    * Descarga de forma atómica en `<models_dir>/<mode_id>/` todos los assets necesarios para las 3 tareas de `mode_id`, sin modificar ni eliminar ningún otro modo instalado.
    * Añade `mode_id` a `config.json -> installed_modes` y, si no existía `active_mode` previo (o durante el Onboarding), fija `active_mode = mode_id`.
    * *(Eliminado cualquier flujo automático o parámetro `keep_previous_modes`: el usuario decide explícitamente en la tabla qué instala y qué elimina.)*
  * `activate_mode(mode_id)`: establece `active_mode = mode_id` (validando previamente que `mode_id` está instalado e íntegro; un modo no descargado nunca puede activarse).
  * `delete_mode(mode_id)`: elimina de forma íntegra y atómica la carpeta `<models_dir>/<mode_id>/` sin afectar a ningún otro modo y devuelve `freed_bytes`. **Se permite eliminar cualquier modo instalado, incluido el modo activo y el último modo instalado:**
    * Si se elimina `active_mode` pero quedan otros modos en `installed_modes`, `active_mode` cambia automáticamente al primer modo instalado restante.
    * Si se elimina el último modo instalado, `installed_modes` pasa a `[]` y `active_mode` pasa a `null`.
    * *(Se elimina el borrado individual de modelos sueltos en `v0.1.1`.)*
  * `validate_mode_integrity(mode_id)` y `repair_mode(mode_id)`: comprueba la existencia y el hash SHA-256 de todos los archivos esperados en `<models_dir>/<mode_id>/`. Si falta algún archivo o falla el hash, marca el modo como `incomplete` y `repair_mode(mode_id)` redescarga transaccionalmente solo los archivos faltantes o corruptos de ese modo.

---

### 2.3. Módulo 3: Interfaz de Usuario (UI), Precocinado Gráfico e Internacionalización (i18n)

**Responsabilidad:** Ofrecer una experiencia de escritorio nativa con la identidad visual oficial **Alchemix** (estilo RPG de finales de los 90, `DOC-DEV-UI v0.1.1`), guiada y trilingüe (**`CAT | ES | EN`**, autodetección del SO en primer arranque con fallback a **Inglés `"en"`**), conectada de forma segura al backend local FastAPI.

#### Seguridad y Ciclo de Vida de Ventana (`src/alchemix/app.py`, `src/alchemix/desktop/`, `src/alchemix/api/server.py`, `src/alchemix/api/routes_system.py`)

* FastAPI se inicia en `127.0.0.1` con puerto efímero (`port=0`) asignado por el SO.
* En cada arranque se genera un token aleatorio criptográfico (`secrets.token_urlsafe(32)`) inyectado en el `pywebview` y requerido en toda petición `/api/v1/*` (`Header: X-Session-Token`) y `/ws/events?token=...`.
* **Ventana *frameless* e inicio maximizado (`M01`, `M03`):**
  * `webview.create_window(...)` se crea con **`frameless=True`**, **`easy_drag=False`** y **`maximized=True`**, eliminando la barra de título nativa del SO (icono, título y botones de sistema de Windows) y abriendo la aplicación maximizada por defecto (respetando la barra de tareas / área de trabajo del SO).
  * `width=config.ui_preferences.window_width` y `height=config.ui_preferences.window_height` (por defecto `1280×820`) se preservan como el **tamaño restaurado (desmaximizado)** de la ventana.
  * Al usar `easy_drag=False`, el arrastre de ventana queda restringido exclusivamente a la región libre marcada con `pywebview-drag-region` en `TopBar`, evitando interferencias con botones, selectores de idioma y controles interactivos.
  * El estado maximizado real (`is_maximized`) se rastrea en backend (inicializado a `True` cuando la ventana arranca maximizada y sincronizado ante transiciones maximizar/restaurar) para que el botón *Maximizar/Restaurar* de `TopBar` muestre siempre el icono y tooltip correctos.
* **Coordinación de eventos y cierre limpio (`src/alchemix/desktop/window_lifecycle.py`):**
  * `WindowLifecycleController` encapsula la suscripción a eventos nativos (`shown`, `activated`, `minimized`, `maximized`, `restored`, `closed`), la reconciliación de límites con *debounce*/*settle* (`BOUNDS_RECONCILE_DEBOUNCE_SEC = 0.30`, `BOUNDS_RECONCILE_SETTLE_SEC = 1.20`) y el teardown idempotente (`cleanup()`), admitiendo `timer_factory` y `on_close` inyectables. En Windows (`native_drag=True`), `on_shown()` aplica el icono nativo, calcula los límites restaurados por defecto, maximiza sobre `rcWork` mediante `apply_maximized_bounds()` y adjunta `WindowSystemEventsWatcher`.
  * Tanto el evento nativo de cierre de la ventana como el botón personalizado *Cerrar* (`POST /api/v1/system/window/close`) ejecutan `WindowLifecycleController.on_closed()` / `cleanup()` y el callback `on_close` de `app.py`: cancelan cualquier descarga o tarea activa (`state.cancel_all_operations()`, limpieza transaccional ADR-008) y detienen `uvicorn` (`server.should_exit = True`, seguido de `server_thread.join(timeout=2.0)`) sin dejar procesos huérfanos.

#### Pipeline de Gráficos UI (`vector_svg_and_webgl`, `ui_graphics/` + `scripts/bake_ui_assets.py`, ADR-011)

* El código fuente procedural del tema visual (shaders GLSL 3-Pass y generadores SVG de pergaminos/tinta/mármol rojo y azul, adaptados de `pruebas de diseño UI/`) se mantiene en **`ui_graphics/`** (excluido del release).
* El script **`scripts/bake_ui_assets.py`** (**100 % Python stdlib**, sin Playwright, Chromium ni Pillow) exporta los **11 iconos SVG** hacia **`frontend/public/assets/ui/icons/`** y actualiza **`frontend/public/assets/ui/bake_manifest.json`** (`bake_mode: "vector_svg_and_webgl"`).
* En producción, el frontend renderiza **SVG vectorial nativo**, piedra tallada **WebGL 3-Pass *event-driven*** (**0 % GPU en reposo**, **0 *tiling*** y fallback automático a CSS) y fuentes locales `.woff2` (`Uncial Antiqua` y `Almendra`, SIL OFL 1.1).

#### Flujos de UI Obligatorios (`SPEC-FUNC §§3, 4, 5, 6, 8` y `DOC-DEV-UI`)

1. **Asistente de Primer Arranque (`OnboardingWizard` — `02`):**
   * **Barra superior persistente:** Selector de idioma en orden obligatorio **`CAT | ES | EN`** (preseleccionado automáticamente según el idioma del SO en primer arranque si es `cat`/`es`/`en`, o **Inglés `"en"`** como fallback).
   * **Diagnóstico de Hardware:** Barra de piedra hundida mostrando SO, GPU detectada, VRAM / Memoria unificada, backend asignado y avisos accionables si existen (ej. driver NVIDIA antiguo o `/dev/kfd`).
   * **Selección de Modo (sin checkboxes de tareas):** 3 pergaminos para **Ligero**, **Normal** y **Estudio**. Cada modo incluye automáticamente las **3 tareas** (**Acapella**, **Instrumental** y **Stems**) y muestra su tamaño en disco. Los modos no incluidos en `allowed_modes` para el **backend efectivo** aparecen **deshabilitados** tanto para selección como para descarga, mostrando la razón exacta de restricción (`mode_restrictions`).
   * **Confirmación y Descarga:** Botón *Confirmar e Instalar* que abre el diálogo modal de descarga **`08`** con **barra de progreso en mármol azul**, fases de descarga + verificación SHA-256 en pergamino y botón *Cancelar descarga* (0 residuos).
2. **Vista Principal de Trabajo (`MainWorkspace` — `01a`, `01b`, `01c`):**
   * **Cabecera (`TopBar`):**
     * Izquierda: Marca `Alchemix` + caldero humeante e indicador visible del **Modo Activo** (o aviso *«Sin modo instalado»* cuando `active_mode == null`).
     * Derecha: acceso a **Gestión de Modos**, **Ajustes** (`06`), selector de **Idioma (`CAT | ES | EN`)** y, **a su derecha**, los **3 controles de ventana integrados en estética BG2** (**Minimizar**, **Maximizar/Restaurar** reflejando el estado real `is_maximized` y **Cerrar**) con iconos SVG y tooltips/etiquetas accesibles trilingües (`CAT | ES | EN`). Estos controles permanecen visibles en todas las rutas (`onboarding`, `modes`, `workspace`).
     * **Zona de arrastre y doble clic:** El espacio libre de `.bg2-topbar` actúa como **`pywebview-drag-region`** sin interceptar clics sobre los controles interactivos (marca clicable, insignia de modo, navegación, `CAT | ES | EN` ni botones de ventana); hacer doble clic en esa área libre alterna *maximizar/restaurar*.
   * **Scrollbar tallado BG2 global (`M02`):** El estilo de barra de desplazamiento tallada BG2 (carril de piedra oscura, pulgar metálico biselado, `::-webkit-scrollbar-button` y `::-webkit-scrollbar-corner` integrados/ocultos, soporte estándar `scrollbar-width`/`scrollbar-color` y compatibilidad bajo `html.bg2-webgl-fallback`) se aplica **globalmente** a toda la interfaz (`html`/`body`, `.bg2-modal-backdrop`, `.bg2-stem-list.is-scrollable` y cualquier contenedor con scroll), sin limitarse únicamente a la lista de stems.
   * **Zona de Carga y Reproductor Original:** Área *Drag & Drop* + botón selector de archivos nativo (`pywebview` dialog, filtro `WAV`/`FLAC`/`MP3`). Al cargar, muestra la forma de onda y controles completos.
   * **Botón Principal de Acción centrado (`✦ FOT-LI` | `✦ DALE VA` | `✦ JUST DO IT`):**
     * **Detención de audio:** Pulsarlo invoca inmediatamente `AudioTransportCoordinator.stopAll()`.
     * **Sin modos instalados (`installed_modes == []` / `active_mode == null`):** No abre `TaskDialog`; abre directamente `ModeManager` (`05`) con un banner de aviso indicando que es necesario tener al menos un modo instalado.
     * **Modo activo incompleto:** Muestra aviso de integridad y acceso directo a **«REPARAR»** en `ModeManager` (`05`).
     * **Modo activo íntegro:** Abre `TaskDialog` (`03`) con las **3 tareas (`Acapella`, `Instrumental`, `Stems`) siempre habilitadas**, iconos a pluma y selección única mediante sello de lacre.
   * **Progreso y Cancelación de Tarea (`04`):** Muestra diálogo modal con **barra de progreso en mármol rojo**, fases actuales, nota de limpieza transaccional y botón *Cancelar tarea* inmediato.
   * **Reproductor de Resultados:** Muestra exclusivamente el resultado de la **última tarea ejecutada** (`01b` 1 pista para Acapella/Instrumental; `01c` 4 o 6 pistas sincronizadas con Solo/Mute para Stems, habilitando **scroll vertical interno estilo BG2** cuando hay 6+ pistas y no caben en pantalla). Al cargar un nuevo audio original o lanzar una nueva tarea, el resultado anterior desaparece de la UI.
   * **Barra inferior `Carpeta de guardado` siempre visible:** Barra de piedra hundida debajo del panel de resultados que siempre muestra una ruta: la ruta por defecto (`output_dir`) o configurada cuando no hay resultado (`01a` y estado inicial sin canción cargada), y la subcarpeta generada cuando hay resultado (`01b`/`01c`), junto al botón *Abrir carpeta*.
3. **Pantalla de Gestión de Modos y Modelos (`ModeManager` — `05`):**
   * **3 pergaminos de modo** con el desglose de modelos por tarea (`Acapella`, `Instrumental`, `Stems`). **Los modos no descargados muestran candado y no se pueden seleccionar** hasta descargarlos desde la tabla inferior.
   * **Tabla de acciones por modo:** Muestra el tamaño individual de cada modo y las acciones directas **`↓ DESCARGAR`** (abre `08` con barra azul; **deshabilitada si el modo no está en `allowed_modes`, mostrando el motivo exacto de `mode_restrictions`**), **`REPARAR`** (si está incompleto, abre `08` con barra azul) y **`ELIMINAR`** (borrado íntegro de `<models_dir>/<mode_id>/`, permitido incluso si es el activo o el último modo instalado). **Sin indicador/barra de espacio total ocupado en disco y sin flujo de «conservar vs. eliminar modo anterior».**
   * **Barra inferior de piedra hundida:** Muestra el **Motor de inferencia activo**.
4. **Diálogos de Aviso y Error (`07`):**
   * Plantilla unificada de pergamino con iconos a pluma para *Espacio insuficiente en disco*, *Sin conexión a internet*, *Archivo de audio no válido/corrupto* y *Asset inaccesible por URL / error SHA-256*.
5. **Ajustes, Logs de Diagnóstico y Desinstalación Limpia (`SettingsModal` — `06`, `E16`, `E17`, `E36`):**
   * Incluye carpeta de resultados configurable, ruta de modelos gestionada en solo lectura, selector **`CAT | ES | EN`** y versión de Alchemix.
   * Incorpora el toggle trilingüe **«Logs de diagnóstico»** (activado por defecto en la serie `0.1.x` (`enable_diagnostic_logs: true`), desactivable por el usuario, guardado en borrador con *Guardar cambios*) y el botón **«Abrir carpeta de logs»** (`POST /api/v1/system/logs/open-folder`, ver `§4.5`).
   * **Desinstalación diferenciada por SO** (consultando `GET /api/v1/system/platform`, sin depender únicamente de `navigator.userAgent`):
     * **En Windows (`uninstall_via_os: true`):** sustituye el botón de desinstalación directa por un **aviso localizado** explicando que la desinstalación se realiza desde el sistema operativo y un botón que abre **Configuración → Aplicaciones** (`POST /api/v1/system/open-apps-settings` → `ms-settings:appsfeatures` con fallback seguro), evitando duplicar dos mecanismos incoherentes.
     * **En macOS y Linux (`uninstall_via_os: false`):** incorpora la acción discreta de peligro **«Desinstalar Alchemix…»** (`CAT | ES | EN`: *«Desinstal·lar Alchemix…»* / *«Desinstalar Alchemix…»* / *«Uninstall Alchemix…»*) que invoca `stopAll()` y abre un diálogo modal de confirmación explícita detallando qué se **eliminará** (aplicación `.app`/`.AppImage`, `models/`, `.venv/`, `uv/`, `logs/`, `config.json`, cachés/preferencias/integraciones de escritorio) y qué se **conservará** (audios exportados en `output_dir`). Al confirmar, llama a `POST /api/v1/system/uninstall` (ver contrato completo en `§4.4`).

#### Contrato de API REST y WebSocket (`/api/v1/*`)

| Método y Ruta | Descripción | Payload / Respuesta Clave |
| :--- | :--- | :--- |
| `GET /api/v1/system/hardware` | Devuelve `HardwareProfile` detectado + `allowed_modes` y `mode_restrictions` calculados contra el **backend efectivo** (`override > config > detected > fallback`). | `{ os_name, selected_gpu, recommended_backend, effective_backend, allowed_modes, mode_restrictions, warnings }` |
| `GET /api/v1/system/platform` | Informa al frontend de forma fiable el SO y si la desinstalación se delega al sistema operativo (`E36`, sin depender solo de `navigator.userAgent`). | `{ os_name: "windows" \| "macos" \| "linux", uninstall_via_os: boolean }` |
| `POST /api/v1/system/open-apps-settings` | En Windows abre *Configuración → Aplicaciones* (`ms-settings:appsfeatures`, con fallback seguro a `control appwiz.cpl`). No-op seguro fuera de Windows (`E36`, requiere `X-Session-Token`). | `{ ok: boolean, supported: boolean }` |
| `GET /api/v1/system/config` | Lee `config.json` actual. | `{ language, onboarding_completed, active_mode, installed_modes, output_dir, ... }` |
| `PATCH /api/v1/system/config` | Actualiza idioma (`cat`/`es`/`en`), `output_dir` o preferencias (escritura atómica). | `{ language?, output_dir? }` → `200 OK` |
| `POST /api/v1/system/select-folder` | Abre diálogo nativo del SO vía `pywebview` para elegir `output_dir`. | `{ path: string \| null }` |
| `POST /api/v1/system/open-folder` | Abre en el explorador del SO la carpeta de resultados indicada. | `{ path: string }` → `204 No Content` |
| `GET /api/v1/system/window/state` | Devuelve el estado actual de la ventana nativa (para sincronizar icono y tooltip de *Maximizar/Restaurar* al iniciar y tras cambios). | `{ is_maximized: boolean }` *(devuelve `false` si no hay ventana nativa)* |
| `POST /api/v1/system/window/minimize` | Minimiza la ventana nativa `pywebview` (requiere `X-Session-Token`). | `{ ok: boolean, is_maximized: boolean }` |
| `POST /api/v1/system/window/toggle-maximize` | Alterna entre maximizar y restaurar la ventana nativa (respetando `window_width`/`window_height` al restaurar; requiere `X-Session-Token`). | `{ ok: boolean, is_maximized: boolean }` |
| `POST /api/v1/system/window/close` | Cancela operaciones activas y solicita cierre limpio de la ventana (`WindowLifecycleController.on_closed()` / `on_close`: detiene `uvicorn` sin procesos huérfanos; requiere `X-Session-Token`). | `{ ok: boolean }` |
| `POST /api/v1/system/uninstall` | Inicia la desinstalación limpia completa (`E16`, `E36`) en **macOS y Linux**: cancela operaciones activas, lanza `scripts/uninstall.py --wait-pid <pid> --yes --remove-self --data-dir <data_dir> --config-dir <config_dir> [--output-dir <output_dir>] [--app-path <ruta>]` desacoplado (copiado a directorio temporal) y programa `window.destroy()` diferido. En **Windows** devuelve `{ ok: false, supported: false, reason: "managed_by_os" }` (la vía oficial es `Uninstall.exe` desde el SO). Falla también de forma controlada en modo dev (checkout `.git/`), si `state.window is None` o si no hay intérprete Python externo fuera de `.venv/` (requiere `X-Session-Token`). | `{ ok: boolean, supported: boolean, reason?: string }` |
| `POST /api/v1/system/logs/open-folder` | Crea `<data_dir>/logs/` si no existe y la abre en el explorador de archivos del SO (`E17`, requiere `X-Session-Token`). | `{ ok: boolean, path: string }` |
| `POST /api/v1/system/logs/client-error` | Registra un error crítico del frontend en el log de sesión activo si `enable_diagnostic_logs` está activo (`E17`, payload acotado, requiere `X-Session-Token`). | Req: `{ message, source?, stack? }` → `{ ok: boolean }` |
| `GET /api/v1/models/catalog` | Catálogo completo por modo con estado de integridad (`installed` / `incomplete` / `not_installed`), desglose de modelos por tarea, tamaño por modo y requisitos de memoria. | `{ manifest_version, modes, models }` |
| `POST /api/v1/models/plan` | Calcula descarga y espacio necesario para las 3 tareas de `mode` antes de confirmar. **Rechaza con HTTP `409` (`ERR_MODE_UNSUPPORTED_BY_BACKEND`) cualquier modo fuera de `allowed_modes`.** | Req: `{ mode }` → `{ mode, assets_to_download, total_bytes, disk_free_bytes, sufficient_space }` |
| `POST /api/v1/models/download` | Inicia descarga transaccional atómica de todos los assets de `mode` en `<models_dir>/<mode>/` sin modificar otros modos. **Rechaza con HTTP `409` (`ERR_MODE_UNSUPPORTED_BY_BACKEND`) cualquier modo fuera de `allowed_modes`.** | Req: `{ mode }` → `{ download_id }` |
| `POST /api/v1/models/download/{id}/cancel` | Cancela descarga en curso y borra todos los `*.part` (y carpeta parcial si el modo era nuevo). | `200 OK` `{ status: "cancelled" }` |
| `POST /api/v1/modes/{mode_id}/activate` | Activa un modo ya instalado e íntegro como `active_mode` (rechaza modos no descargados con `409`). | `200 OK` `{ active_mode, installed_modes }` |
| `POST /api/v1/modes/{mode_id}/repair` | Valida integridad y redescarga transaccionalmente solo los archivos faltantes o corruptos de `mode_id`. | `200 OK` `{ download_id, missing_assets }` |
| `DELETE /api/v1/modes/{mode_id}` | Elimina de forma íntegra y atómica `<models_dir>/<mode_id>/` (permitido incluso si es el activo o el último modo instalado). | `200 OK` `{ freed_bytes, active_mode, installed_modes }` |
| `POST /api/v1/audio/load` | Valida y carga un archivo original (`WAV`/`FLAC`/`MP3`), extrae metadatos y calcula picos. | Req: `{ file_path }` → `{ audio_id, filename, duration_sec, sample_rate, channels, peaks }` |
| `GET /api/v1/audio/{audio_id}/stream` | Sirve el archivo de audio original o de resultado con soporte `Range` (HTTP 206). | Stream binario `audio/wav`, `audio/flac`, `audio/mpeg` |
| `GET /api/v1/audio/{audio_id}/peaks` | Devuelve el vector compacto de picos `(min, max)` precalculado en `soundfile`. | `{ sample_rate, duration_sec, points: number[] }` |
| `POST /api/v1/jobs` | Lanza tarea (`acapella` \| `instrumental` \| `stems`) sobre `audio_id` en el modo activo. | Req: `{ audio_id, task }` → `{ job_id, status: "running" }` |
| `GET /api/v1/jobs/{job_id}` | Consulta estado actual o resultado final del trabajo. | `{ job_id, status, progress, stage, output_dir?, tracks?: [{ stem, audio_id, file_path, peaks }] }` |
| `POST /api/v1/jobs/{job_id}/cancel` | Termina el subproceso hijo y elimina `.tmp_<job_id>/` (0 residuos). | `200 OK` `{ status: "cancelled" }` |
| `WS /ws/events?token=...` | Canal unidireccional de eventos en tiempo real al frontend. | Eventos: `download.progress`, `download.completed`, `download.cancelled`, `download.error`, `job.progress`, `job.completed`, `job.cancelled`, `job.error` |

#### Internacionalización (`src/alchemix/core/config.py` + `frontend/src/i18n/`)

* **Archivos externos JSON:** **`cat.json`**, **`es.json`** y **`en.json`** (idioma de *fallback* cuando el SO usa otro idioma o falla la detección).
* **Orden obligatorio en todos los selectores de idioma** (cabecera y Ajustes `06`): **`CAT | ES | EN`** (`Català`, `Español`, `English`).
* **Convención de claves por dominio:** `common.*`, `onboarding.*`, `workspace.*`, `tasks.*`, `player.*`, `modes.*`, `errors.*`.
* **Constante por defecto / fallback:** `DEFAULT_LANGUAGE = "en"` tanto en backend (`src/alchemix/core/config.py`) como en frontend (`frontend/src/i18n/index.ts`). En `t()`, el respaldo ante una clave ausente en el diccionario activo consulta `DICTS.en` antes de devolver la clave literal.
* **Normalización de variantes regionales (`normalize_language_code` en backend y `normalizeLanguage` en frontend):**
  * Normaliza a minúsculas, recorta espacios, elimina sufijos de codificación o modificadores (`.UTF-8`, `@euro`, etc.) y evalúa el subtag de idioma (separando por `-`, `_`, `.`, `@`, `:`).
  * Reglas de mapeo:
    * `cat` o prefijo `ca` (`ca`, `ca-ES`, `ca_ES.UTF-8`, `ca_AD`, `cat`, `ca-valencia`, etc.) → `"cat"`.
    * Prefijo `es` (`es`, `es-ES`, `es_MX`, `es_AR.UTF-8`, `es-419`, etc.) → `"es"`.
    * Prefijo `en` (`en`, `en-US`, `en_GB.UTF-8`, `en-AU`, etc.) → `"en"`.
    * Cualquier otro idioma (p. ej. `fr-FR`, `de_DE.UTF-8`, `ja-JP`), valor vacío, `None` o centinela POSIX (`C`, `POSIX`, `C.UTF-8`) → `"en"` (`DEFAULT_LANGUAGE`).
* **Detección multiplataforma en backend (`detect_system_language() -> LanguageCode` en `src/alchemix/core/config.py`):**
  * Se ejecuta en stdlib pura (sin dependencias externas) y captura cualquier excepción (`ctypes`, `subprocess`, `locale`) para no impedir nunca el arranque. Descarta valores vacíos y centinelas POSIX (`"C"`, `"POSIX"`, `"C.UTF-8"`, `"C.utf8"`).
  * **Windows (`sys.platform == "win32"`):**
    1. Consulta `ctypes.windll.kernel32.GetUserDefaultUILanguage()` (resolviendo el LANGID a tag BCP-47 vía `locale.windows_locale.get(langid)`).
    2. Como segundo recurso, consulta `ctypes.windll.kernel32.GetUserDefaultLocaleName(...)` (buffer UTF-16 de 85 caracteres, p. ej. `ca-ES`, `es-ES`, `en-US`).
    3. Como último recurso, consulta `locale.getlocale()[0]`.
  * **macOS (`sys.platform == "darwin"`):**
    1. Consulta las preferencias del sistema mediante `defaults read -g AppleLanguages` (ejecutado con `timeout=2` y parseando el primer tag válido de la lista plist, o `NSLocale` si estuviera disponible).
    2. Como fallback, consulta las variables de entorno `LC_ALL`, `LC_MESSAGES`, `LANGUAGE`, `LANG` y `locale.getlocale()[0]`.
  * **Linux / otros POSIX:**
    1. Evalúa en orden de precedencia `LC_ALL`, `LC_MESSAGES`, `LANGUAGE` (lista separada por `:`, conforme a la semántica de gettext: si contiene entradas válidas se evalúan en orden priorizando la primera que normalice a `cat`/`es`/`en`), `LANG` y finalmente `locale.getlocale()[0]`.
  * **Resultado:** En Windows y macOS (y en variables de valor único `LC_ALL`/`LC_MESSAGES`/`LANG`/`locale.getlocale()`), el primer identificador válido no centinela se normaliza a `cat` / `es` / `en`; si no corresponde a ninguno de los tres o no se obtiene ningún identificador válido, devuelve **`"en"`**.
* **Prioridad de `config.json` y ausencia de efectos secundarios en lectura:**
  * `AppConfig` usa `detect_system_language` como `default_factory` de `language`, y `AppConfig.from_dict()` solo invoca `detect_system_language()` cuando la clave `"language"` falta, es `None` o es cadena vacía.
  * Si `config.json` ya define un `"language"` explícito válido (`"cat"`, `"es"`, `"en"`), **tiene prioridad absoluta** y nunca se sobrescribe con el idioma del SO.
  * `ConfigManager.load()` permanece como operación de lectura pura (no crea ni modifica `config.json` en disco); el valor resuelto se expone en `GET /api/v1/system/config` y se persiste atómicamente en `config.json` cuando el usuario guarda configuración/preferencia o completa el onboarding.
* **Cambio manual en vivo:** El cambio de idioma desde el selector `CAT | ES | EN` actualiza el DOM inmediatamente sin recargar la app y persiste vía `PATCH /api/v1/system/config` (validando estrictamente los códigos canónicos `cat` | `es` | `en`).

---

### 2.4. Módulo 4: Reproductor de Audio

**Responsabilidad:** Decodificar y validar `WAV`, `FLAC` y `MP3`, renderizar formas de onda instantáneas y reproducir tanto pista única como hasta 6 pistas *Stems* perfectamente sincronizadas con controles *Solo/Mute*, pausa mutua y detención automática global (ADR-002, `SPEC-FUNC §5`).

#### Backend de Audio (`src/alchemix/audio_io/audio.py`)

* **Decodificación y validación:** Usa **`soundfile` / `libsndfile`** (BSD-3-Clause (`soundfile`) / LGPL-2.1 (`libsndfile`)) para abrir `WAV`, `FLAC` y `MP3` (y formatos adicionales soportados nativamente por `libsndfile` como `OGG`/`AIFF`). Rechaza archivos corruptos, truncados o no soportados con `ERR_AUDIO_UNSUPPORTED_OR_CORRUPT`.
* **Pre-cálculo de picos (*Waveform Peaks*):** Lee bloques con `soundfile`, mezcla a mono para visualización y calcula un vector compacto de `2.000` a `4.000` pares `(min, max)` normalizados en `[-1.0, 1.0]` (~16–32 KB en JSON), evitando decodificar el archivo completo en el frontend solo para pintar la onda.
* **Normalización interna para inferencia:** Convierte bajo demanda el archivo cargado a `float32` estéreo a `44.1 kHz` (remuestreando con `scipy.signal.resample_poly` si la entrada tiene otra frecuencia, ej. 48 kHz o 96 kHz).

#### Frontend de Audio (`frontend/src/audio/`)

* **Visualización (`WaveformView`):** Usa exclusivamente **`wavesurfer.js` core (BSD-3-Clause)** inicializado con los `peaks` precalculados por el backend (prohibido usar `wavesurfer-multitrack` comercial). Soporta clic en cualquier punto de la onda para *seek* exacto y cursor sincronizado a 60 fps (`requestAnimationFrame`). Paleta de ondas para 6 pistas: Voz (Ámbar), Batería (Violeta), Bajo (Esmeralda), Guitarra (Coral/Rosa `#FB7185`), Piano (Turquesa `#2DD4BF`), Otros (Azul cielo).
* **Motor multipista (`MultiTrackPlayer`):**
  * Un único `AudioContext` compartido y un `GainNode` dedicado por cada pista (`stem`) + un `GainNode` maestro de volumen.
  * Al pulsar *Play* o hacer *click-to-seek(offset)*, crea los `AudioBufferSourceNode` de todas las pistas y los arranca simultáneamente en `ctx.currentTime + 0.02` con el mismo `offset`, logrando sincronización exacta a nivel de muestra (cero deriva).
  * **Lógica determinista de `Solo` y `Mute`:**
    * Si una o más pistas tienen `Solo = true`, suenan únicamente las pistas con `Solo = true` (salvo que también estén explícitamente en `Mute`).
    * Si ninguna pista tiene `Solo = true`, suenan todas las pistas con `Mute = false`.
    * Los cambios de `Solo`/`Mute` aplican rampa suave de `5 ms` (`gain.setTargetAtTime`) para evitar clics audibles.
* **Exclusividad mutua y detención automática global (`AudioTransportCoordinator`):**
  * Coordina las dos instancias independientes (`originalPlayer` y `resultPlayer`).
  * Invocar `play()` en `originalPlayer` pausa inmediatamente `resultPlayer`, y viceversa. Nunca suenan ambos a la vez (`SPEC-FUNC §5.3`).
  * **`stopAll()` obligatorio ante cualquier acción o cambio de pantalla/modal:** El audio solo puede sonar mientras el usuario permanece en la vista principal interactuando con controles de reproducción (*Play/Pausa*, *seek*, *volumen*, *Solo*, *Mute*). Pulsar el botón principal, abrir cualquier diálogo o pantalla (`03`, `04`, `05`, `06`, `07`, `08`), cargar un nuevo archivo o iniciar una tarea invoca inmediatamente `AudioTransportCoordinator.stopAll()`.
* **Sustitución y gestión de memoria:**
  * Al cargar una nueva canción original o al iniciarse/completarse una nueva tarea, el coordinador invoca `stopAll()`, destruye los `AudioBufferSourceNode` previos, libera las referencias a los `AudioBuffer` anteriores (evitando retener ~300 MB de 6 stems en RAM) y limpia la vista de resultados.

---

## 3. Matriz Completa de Modos, Modelos y Límites Exactos de VRAM / Memoria Unificada

Referencia normativa: **ADR-005** (`SPEC-ADR v0.1.2`). Todos los modelos de v0.1 son **100 % licencia MIT** y **sin tokens (`gated: false`)**.

### 3.1. Catálogo Cerrado por Tarea × Modo (v0.1)

| Tarea | Modo Ligero (`light`) | Modo Normal (`normal`) | Modo Estudio (`studio`) |
| :--- | :--- | :--- | :--- |
| **Acapella** *(1 pista)* | `MDX23C InstVoc HQ` (~300 MB) | `Mel-Band RoFormer Vocals` (~450 MB) | `BS-RoFormer Viperx 1297` (~375 MB) |
| **Instrumental** *(1 pista)* | `MDX23C InstVoc HQ` *(deduplicado intramodo en `light`, 0 MB extra)* | `Mel-Band RoFormer Inst` (~450 MB) | `Ensemble BS-RoFormer + Mel-Band Inst` *(secuencial; reutiliza `BS-RoFormer` intramodo en `studio` y guarda su propia copia de `Mel-Band Inst` en `studio`)* |
| **Stems** *(multipista)* | `HTDemucs v4` *(4 pistas: Vocals, Drums, Bass, Other; ~300 MB)* | `HTDemucs 6s` *(6 pistas: Vocals, Drums, Bass, Guitar, Piano, Other; ~300 MB)* | `BS-RoFormer-SW` *(6 pistas: Vocals, Drums, Bass, Guitar, Piano, Other; ~450 MB)* |

### 3.2. Umbrales Exactos por Modo

| Modo (`id`) | Win/Linux VRAM Mín. | Win/Linux VRAM Rec. | Win/Linux RAM Sistema (Mín. / Rec.) | macOS Apple Silicon Mem. Unificada Mín. | macOS Apple Silicon Mem. Unificada Rec. | Espacio Atómico del Modo (3 tareas) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`light`** | **0 GB** *(CPU/iGPU)* | **≥ 4 GB** | 8 GB / 16 GB | **8 GB** | **16 GB** | ~600 MB |
| **`normal`** | **6 GB** *(GPU dedicada)* | **8 – 10 GB** | 8 GB / 16 GB | **16 GB** | **16 – 24 GB** | ~1.200 MB |
| **`studio`** | **8 GB** *(chunking en 6s)* | **≥ 12 GB** | 16 GB / 32 GB | **24 GB** | **≥ 32 GB** | ~1.275 MB |

> **Regla de aislamiento entre modos (`v0.1.1`):** Cada modo es completamente autocontenido en `<models_dir>/<mode_id>/`. La deduplicación aplica **únicamente dentro del mismo modo** (`mdx23c_instvoc_hq` en `light`; `bs_roformer_viperx_1297` en `studio`). Si el usuario conserva simultáneamente `normal` y `studio`, `mel_band_roformer_inst` (~450 MB) se almacena por separado en ambos directorios (~2.475 MB combinados) para garantizar borrado atómico e independencia total entre modos.

### 3.3. Umbrales Exactos por Modelo Individual

| `model_id` | Tamaño aprox. | Formato / Motor v0.1 | Win/Linux VRAM Mín. / Rec. | Win/Linux RAM Mín. | macOS Mem. Unif. Mín. / Rec. |
| :--- | :---: | :--- | :---: | :---: | :---: |
| `mdx23c_instvoc_hq` | ~300 MB | `.ckpt` / PyTorch | 0 GB (CPU) · 2 GB (GPU) / 4–8 GB | 8 GB | 8 GB / 16 GB |
| `htdemucs_v4` | ~300 MB | `.th` / PyTorch | 0 GB (CPU) · 3 GB (GPU) / 4–6 GB | 8 GB | 8 GB / 16 GB |
| `htdemucs_6s` | ~300 MB | `.th` / PyTorch | 4 GB (6 GB Normal) / 6 GB | 8 GB | 8 GB (16 GB en Normal) / 16 GB |
| `mel_band_roformer_vocals` | ~450 MB | `.ckpt` / PyTorch | 6 GB / 8–10 GB | 8 GB | 16 GB / 16–24 GB |
| `mel_band_roformer_inst` | ~450 MB | `.ckpt` / PyTorch | 6 GB / 8–10 GB | 8 GB | 16 GB / 16–24 GB |
| `bs_roformer_viperx_1297` | ~375 MB | `.ckpt` / PyTorch | 6 GB (8 GB Studio) / 10–12 GB | 16 GB | 16 GB (24 GB Studio) / 24–32 GB |
| `bs_roformer_sw_6s` | ~450 MB | `.ckpt` / PyTorch | 8 GB (chunking) / ≥ 12 GB | 16 GB | 24 GB / 32 GB |

### 3.4. Reglas Deterministas de Habilitación / Restricción en API y UI

Evaluadas siempre contra el **backend efectivo** (`override > config > detected > fallback`) y aplicadas tanto en `GET /api/v1/system/hardware` como en `POST /api/v1/models/plan` y `POST /api/v1/models/download` (HTTP `409 ERR_MODE_UNSUPPORTED_BY_BACKEND`), alineadas con la tabla maestra **Hardware × SO** de `§2.1`:

1. **Windows (`cuda`, `rocm`, `xpu`, `cpu`) y Linux (`cuda`, `rocm`, `xpu`, `cpu`):**
   * **`cpu`** (NVIDIA `< sm_75`, AMD Win 10, AMD RX 6000 / anteriores, iGPUs antiguas, ARM/Snapdragon, sin GPU) o GPU acelerada con VRAM `< 6 GB`: solo `light` habilitado (`normal` y `studio` bloqueados con explicación).
   * VRAM `6.0 – 7.9 GB` (`cuda` `>= sm_75`, `rocm`, `xpu`): `light` + `normal` (`normal` recomendado); `studio` bloqueado.
   * VRAM `8.0 – 11.9 GB` (`cuda` `>= sm_75`, `rocm`, `xpu`): todos habilitados (`normal` recomendado; `studio` con nota de *chunking* automático).
   * VRAM `≥ 12.0 GB` (`cuda` `>= sm_75`, `rocm`, `xpu`): todos habilitados (`studio` recomendado).
   * **AMD RDNA 3/4 en Windows 11 (`rocm`):** *pendiente de integración de wheels oficiales AMD ROCm para Windows 11*; hasta entonces o si falla el *smoke test* → `cpu` (solo `light`).
   * **Linux AMD sin acceso a `/dev/kfd`:** degrada a `cpu` → solo `light` habilitado + comando `sudo usermod -aG render,video $USER`.
2. **macOS:**
   * **Apple Silicon (`arm64`, macOS ≥ 14, backend `macos` / `PyTorch MPS`):** `< 16 GB` → solo `light`; `16 – < 24 GB` → `light` + `normal` (`normal` rec.); `>= 24 GB` → todos (`studio` con *chunking* en 24 GB; `studio` rec. en `≥ 32 GB`).
   * **Intel (`x86_64`) o macOS `< 14`:** backend `cpu` → solo `light` habilitado.

---

## 4. Esquemas de Configuración y Catálogo (ADR-007)

### 4.1. Rutas Estándar por Sistema Operativo (`platformdirs`)

| Recurso | Windows | Linux | macOS |
| :--- | :--- | :--- | :--- |
| **Configuración (`config.json`)** | `%APPDATA%\Alchemix\config.json` | `~/.config/alchemix/config.json` | `~/Library/Application Support/Alchemix/config.json` |
| **Datos gestionados (`.venv` + `models/`)** | `%LOCALAPPDATA%\Alchemix\` | `~/.local/share/alchemix/` | `~/Library/Application Support/Alchemix/` |
| **Carpeta de resultados por defecto (`output_dir`)** | `%USERPROFILE%\Music\Alchemix` | `~/Music/Alchemix` | `~/Music/Alchemix` |

### 4.2. Esquema Completo de `config.json`

```json
{
  "schema_version": "0.1.1",
  "language": "en",
  "onboarding_completed": true,
  "enable_diagnostic_logs": true,
  "active_backend": "cuda",
  "active_mode": "normal",
  "installed_modes": ["light", "normal"],
  "output_dir": "C:\\Users\\usuario\\Music\\Alchemix",
  "ui_preferences": {
    "volume": 0.9,
    "window_width": 1280,
    "window_height": 820
  }
}
```

> **Invariantes de `language`, `active_mode`, `installed_modes` y `ui_preferences`:**
> * `language`: `"cat" | "es" | "en"`. En primer arranque (sin `config.json` o sin clave `"language"` / valor `null`), `AppConfig` resuelve el valor inicial mediante `detect_system_language()` (devuelve `"cat"`, `"es"` o `"en"` según el idioma del SO, con **fallback `"en"`** si el SO usa otro idioma o falla la detección). Un valor explícito guardado en `config.json` tiene siempre prioridad sobre la autodetección y no se sobrescribe. `ConfigManager.load()` no escribe en disco: el idioma se persiste al guardar preferencias o completar el onboarding. El orden visual de selección es siempre **`CAT | ES | EN`**.
> * `installed_modes`: lista de modos instalados (`ModeId[]`); **puede ser `[]`** si el usuario elimina todos los modos instalados.
> * `active_mode`: `"light" | "normal" | "studio" | null`. Es **`null`** exclusivamente cuando `installed_modes` está vacío (`[]`). Si se elimina el modo activo y quedan otros modos instalados, el backend reasigna automáticamente `active_mode` al primer modo disponible en `installed_modes`.
> * `enable_diagnostic_logs`: `boolean` opcional y retrocompatible (por defecto `true` en `0.1.x`; un `false` explícito se respeta siempre). Activa o desactiva la escritura de logs de diagnóstico rotativos en `<data_dir>/logs/` (`E17`, `E19`, `§4.5`).
> * `ui_preferences.window_width` / `window_height`: definen el tamaño **restaurado (desmaximizado)** de la ventana (`1280×820` por defecto). La aplicación arranca siempre **maximizada por defecto** (`maximized=True`) sin requerir nuevos campos en `config.json`.

### 4.3. Esquema Completo de `manifests/models_manifest.json`

```json
{
  "manifest_version": "0.1.0",
  "spec_series": "0.1",
  "mode_task_mapping": {
    "light": {
      "acapella": ["mdx23c_instvoc_hq"],
      "instrumental": ["mdx23c_instvoc_hq"],
      "stems": ["htdemucs_v4"]
    },
    "normal": {
      "acapella": ["mel_band_roformer_vocals"],
      "instrumental": ["mel_band_roformer_inst"],
      "stems": ["htdemucs_6s"]
    },
    "studio": {
      "acapella": ["bs_roformer_viperx_1297"],
      "instrumental": ["bs_roformer_viperx_1297", "mel_band_roformer_inst"],
      "stems": ["bs_roformer_sw_6s"]
    }
  },
  "models": [
    {
      "id": "mdx23c_instvoc_hq",
      "name": "MDX23C InstVoc HQ",
      "license": "MIT",
      "gated": false,
      "format": "ckpt",
      "sample_rate": 44100,
      "stems": ["vocals", "instrumental"],
      "engines": ["pytorch"],
      "size_bytes": 314572800,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 0.0,
        "vram_recommended_gb": 4.0,
        "ram_min_gb": 8.0,
        "unified_mem_min_gb": 8.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-mdx23c",
          "filename": "MDX23C-8KFFT-InstVoc_HQ.ckpt"
        }
      ]
    },
    {
      "id": "htdemucs_v4",
      "name": "HTDemucs v4 (4-Stem)",
      "license": "MIT",
      "gated": false,
      "format": "th",
      "sample_rate": 44100,
      "stems": ["vocals", "drums", "bass", "other"],
      "engines": ["pytorch"],
      "size_bytes": 314572800,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 0.0,
        "vram_recommended_gb": 4.0,
        "ram_min_gb": 8.0,
        "unified_mem_min_gb": 8.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-demucs",
          "filename": "htdemucs.th"
        }
      ]
    },
    {
      "id": "htdemucs_6s",
      "name": "HTDemucs 6s (6-Stem)",
      "license": "MIT",
      "gated": false,
      "format": "th",
      "sample_rate": 44100,
      "stems": ["vocals", "drums", "bass", "guitar", "piano", "other"],
      "engines": ["pytorch"],
      "size_bytes": 314572800,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 4.0,
        "vram_recommended_gb": 6.0,
        "ram_min_gb": 8.0,
        "unified_mem_min_gb": 8.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-demucs",
          "filename": "htdemucs_6s.th"
        }
      ]
    },
    {
      "id": "mel_band_roformer_vocals",
      "name": "Mel-Band RoFormer Vocals",
      "license": "MIT",
      "gated": false,
      "format": "ckpt",
      "sample_rate": 44100,
      "stems": ["vocals"],
      "engines": ["pytorch"],
      "size_bytes": 471859200,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 6.0,
        "vram_recommended_gb": 8.0,
        "ram_min_gb": 8.0,
        "unified_mem_min_gb": 16.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-roformer",
          "filename": "mel_band_roformer_vocals.ckpt"
        }
      ]
    },
    {
      "id": "mel_band_roformer_inst",
      "name": "Mel-Band RoFormer Instrumental",
      "license": "MIT",
      "gated": false,
      "format": "ckpt",
      "sample_rate": 44100,
      "stems": ["instrumental"],
      "engines": ["pytorch"],
      "size_bytes": 471859200,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 6.0,
        "vram_recommended_gb": 8.0,
        "ram_min_gb": 8.0,
        "unified_mem_min_gb": 16.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-roformer",
          "filename": "mel_band_roformer_inst.ckpt"
        }
      ]
    },
    {
      "id": "bs_roformer_viperx_1297",
      "name": "BS-RoFormer Viperx 1297",
      "license": "MIT",
      "gated": false,
      "format": "ckpt",
      "sample_rate": 44100,
      "stems": ["vocals", "instrumental"],
      "engines": ["pytorch"],
      "size_bytes": 393216000,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 8.0,
        "vram_recommended_gb": 10.0,
        "ram_min_gb": 16.0,
        "unified_mem_min_gb": 24.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-roformer",
          "filename": "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
        }
      ]
    },
    {
      "id": "bs_roformer_sw_6s",
      "name": "BS-RoFormer-SW (6-Stem)",
      "license": "MIT",
      "gated": false,
      "format": "ckpt",
      "sample_rate": 44100,
      "stems": ["vocals", "drums", "bass", "guitar", "piano", "other"],
      "engines": ["pytorch"],
      "size_bytes": 471859200,
      "sha256": "<sha256-verificado-en-fase-1>",
      "requirements": {
        "vram_min_gb": 8.0,
        "vram_recommended_gb": 12.0,
        "ram_min_gb": 16.0,
        "unified_mem_min_gb": 24.0
      },
      "sources": [
        {
          "type": "huggingface",
          "repo_id": "public-mirror/alchemix-roformer",
          "filename": "bs_roformer_sw_6s.ckpt"
        }
      ]
    }
  ]
}
```

> **Nota para Fase 1 (F1.1/F1.2):** Durante la implementación de Fase 1 (antes de liberar v0.1.0 en Fase 2), cada entrada de `models_manifest.json` fijará los `repo_id`, `filename`, `size_bytes` y `sha256` exactos verificados contra los repositorios públicos oficiales sin token.

### 4.4. Contrato de Desinstalación Limpia Multiplataforma Sin Rastros (`E16`, `E36`, ADR-003 / ADR-007)

Garantiza que el usuario pueda eliminar **Alchemix** por completo sin dejar residuos gestionados ni alterar jamás el Python global, el `uv` global del usuario ni el `PATH` del SO, preservando íntegramente los audios exportados (`output_dir`).

#### 1. Rutas Explícitas Gestionadas a Eliminar (Sin Globbing Ciego)

**Regla de seguridad absoluta:** queda **prohibido** realizar búsquedas o borrados por *globbing* ciego en `$HOME` o `/` por contener la cadena `"alchemix"`. Solo se eliminan las rutas explícitas listadas a continuación y la ruta validada del bundle/ejecutable (`.app` / `.AppImage`).

| Plataforma | `<data_dir>` (principal) | `<config_dir>` (`config.json` si es distinto) | Elementos base dentro de `<data_dir>` / `<config_dir>` |
| :--- | :--- | :--- | :--- |
| **Windows** | `%LOCALAPPDATA%\Alchemix` | `%APPDATA%\Alchemix` | `.venv/`, `models/`, `logs/`, `uv/` (`python/` + `cache/`), `app/`, `config.json` y restos gestionados |
| **macOS** | `~/Library/Application Support/Alchemix` | *(mismo que `<data_dir>`)* | `.venv/`, `models/`, `logs/`, `uv/` (`python/` + `cache/`), `config.json` y restos gestionados |
| **Linux** | `$XDG_DATA_HOME/alchemix` *(fallback `~/.local/share/alchemix`)* | `$XDG_CONFIG_HOME/alchemix` *(fallback `~/.config/alchemix`)* | `.venv/`, `models/`, `logs/`, `uv/` (`python/` + `cache/`), `config.json` y restos gestionados |

**Rutas explícitas adicionales de SO** *(solo en ejecución real de desinstalación; **nunca** cuando se invoca `scripts/uninstall.py` con `--data-dir` aislado en pruebas salvo que se pase explícitamente `--include-os-traces`)*:

* **macOS:**
  * `~/Library/Caches/Alchemix`
  * `~/Library/Caches/com.alchemix.desktop`
  * `~/Library/Logs/Alchemix`
  * `~/Library/Preferences/com.alchemix.desktop.plist`
  * `~/Library/Saved Application State/com.alchemix.desktop.savedState`
  * `~/Library/WebKit/com.alchemix.desktop`
  * `~/Library/HTTPStorages/com.alchemix.desktop`
  * Bundle `Alchemix.app` (validado vía `--app-path` o autodetección segura; ver guardas en §4.4.4).
* **Linux:**
  * `$XDG_CACHE_HOME/alchemix` *(fallback `~/.cache/alchemix`)*
  * `$XDG_STATE_HOME/alchemix` *(fallback `~/.local/state/alchemix`)*
  * Entradas de menú explícitas `~/.local/share/applications/alchemix*.desktop`
  * Iconos explícitos con nombre `alchemix` dentro de `~/.local/share/icons/` (p. ej. `alchemix.png`, `alchemix.svg` en `hicolor/*/apps/` o subdirectorios de iconos)
  * Archivo `.AppImage` (validado vía variable de entorno `APPIMAGE` o `--app-path`).

* **`logs/`** y **`uv/`** (`uv/python/` y `uv/cache/`) quedan cubiertos en el inventario de eliminación para alinear con `E17` y `E36`.
* **Límite estricto:** La desinstalación **nunca** modifica el intérprete global de Python, el `uv` global del usuario (`~/.local/share/uv`, `~/.cache/uv`, `%APPDATA%\uv`, `%LOCALAPPDATA%\uv`) ni el `PATH` del sistema. Cuando el usuario o una prueba pasa `--data-dir <path>` **sin** `--config-dir`, **no** se toca el `<config_dir>` real del sistema ni las rutas adicionales de SO (salvo `--include-os-traces`).

#### 2. Protección Obligatoria de `output_dir` (Audios del Usuario)

* **Prohibición absoluta:** `output_dir` (obtenido de `--output-dir`, de `config.json` si existe, o de la ruta por defecto `Music/Alchemix`) se resuelve con `Path.resolve()` y **jamás se elimina** (en Windows, macOS ni Linux, incluso si su nombre contiene `"Alchemix"`).
* **Caso borde (`output_dir` dentro de `<data_dir>` o `<config_dir>`):** Si `output_dir == target` o `output_dir.is_relative_to(target)`:
  * El desinstalador (tanto `Uninstall.exe` en Windows como `scripts/uninstall.py` en macOS/Linux) **rechaza eliminar `output_dir`** y emite un aviso explícito.
  * Recorre de forma selectiva los elementos gestionados dentro del directorio objetivo y elimina únicamente aquellos que **no coincidan ni contengan** a `output_dir` (preservando la cadena mínima de directorios ancestros necesaria para mantener `output_dir` y el 100 % de sus archivos WAV intactos).

#### 3. Contrato Windows: Instalador/Desinstalador NSIS (`scripts/packaging/windows/alchemix.nsi`)

En Windows la desinstalación oficial se realiza exclusivamente desde el sistema operativo (**Configuración → Aplicaciones** o **Panel de Control → Programas y características** → `Uninstall.exe`).

* **`Section "Alchemix"` (instalación y actualización encima):**
  * Instala en `$LOCALAPPDATA\Alchemix\app`.
  * **Sigue preservando** `models/`, `config.json`, `.venv/` y `uv/` cuando el usuario actualiza o reinstala encima de una versión previa.
  * **Registro de Windows (`HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix`):** además de `DisplayName`, `DisplayVersion`, `UninstallString`, `DisplayIcon`, `NoModify` y `NoRepair`, escribe obligatoriamente:
    * `Publisher` (string, p. ej. `"Alchemix"`)
    * `InstallLocation` (string, `"$INSTDIR"`)
    * `EstimatedSize` (DWORD en KiB, tamaño estimado del paquete instalado)
* **`Section "Uninstall"` (`Uninstall.exe`):**
  * Comprueba si `Alchemix.exe` sigue en ejecución y avisa/impide continuar hasta cerrarlo para evitar bloqueos parciales en `.venv/` o `app/`.
  * Lee `output_dir` desde `%APPDATA%\Alchemix\config.json` (con fallback a `%USERPROFILE%\Music\Alchemix`).
  * Elimina **por completo** `%LOCALAPPDATA%\Alchemix` (`.venv/`, `models/`, `logs/`, `uv/`, `app/` y restos gestionados) y `%APPDATA%\Alchemix` (`config.json`), **protegiendo siempre `output_dir`**: si `output_dir` está anidado dentro de cualquiera de esos dos directorios, borra de forma selectiva únicamente las subcarpetas/archivos gestionados (`.venv`, `models`, `logs`, `uv`, `app`, `config.json`) sin tocar `output_dir`, y elimina los directorios padre únicamente si quedan vacíos.
  * Elimina accesos directos (`$SMPROGRAMS\Alchemix\Alchemix.lnk`, `$SMPROGRAMS\Alchemix\Uninstall Alchemix.lnk`, carpeta `$SMPROGRAMS\Alchemix`, `$DESKTOP\Alchemix.lnk`).
  * Elimina las claves de registro `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix` y `HKCU\Software\Alchemix`.

#### 4. Contrato CLI macOS y Linux (`scripts/uninstall.py` — 100 % stdlib)

`scripts/uninstall.py` debe implementarse **exclusivamente con la librería estándar de Python** (sin depender de `.venv` ni de paquetes externos) e **incluirse en el archive de release** generado por `scripts/build_local.py`.

| Flag CLI | Comportamiento |
| :--- | :--- |
| `--dry-run` | Simulación sin borrado real: imprime el desglose de rutas/elementos que se eliminarían, el tamaño total a liberar y la ruta `output_dir` protegida. |
| `--yes` | Omite la confirmación interactiva en consola (`[s/N]`). |
| `--data-dir <path>` | Sobreescribe el directorio de datos gestionado objetivo (para pruebas aisladas o ubicaciones personalizadas). Si no se pasa `--config-dir`, no toca el `<config_dir>` global del sistema ni las rutas adicionales de SO (salvo `--include-os-traces`). |
| `--config-dir <path>` | Sobreescribe explícitamente el directorio de configuración (`config.json`) a eliminar junto con `<data_dir>` (protegiendo `output_dir`). |
| `--output-dir <path>` | Sobreescribe la ruta de `output_dir` protegida. |
| `--app-path <path>` | Ruta explícita del bundle `Alchemix.app` (macOS) o del ejecutable `.AppImage` (Linux) a eliminar tras validar las guardas de seguridad. En Linux, si no se pasa `--app-path`, también comprueba la variable `APPIMAGE` en ejecuciones reales del SO. |
| `--include-os-traces` | Fuerza la inclusión de las rutas explícitas adicionales de SO (macOS `~/Library/...`; Linux `$XDG_CACHE_HOME`, `$XDG_STATE_HOME`, `.desktop`/iconos) incluso cuando se pasa `--data-dir` aislado (activo por defecto en ejecuciones reales sin `--data-dir` ni en llamadas lanzadas desde `POST /api/v1/system/uninstall`). |
| `--wait-pid <pid>` | Espera a que finalice el proceso `<pid>` (sondeo stdlib multiplataforma) antes de comenzar la eliminación; obligatorio cuando se invoca desde la propia app en ejecución. |
| `--remove-self` | Opcional: programa la eliminación diferida del propio script temporal si se encuentra fuera de un checkout git tras completar la limpieza. |

* **Validación obligatoria de `--app-path` / `APPIMAGE`:**
  * Solo se acepta un objetivo si **no** reside dentro de un checkout `.git`, **no** es una ruta raíz o de sistema inesperada (`/`, `/Applications`, `/usr`, `/System`, `/bin`, `Path.home()`, etc.) y coincide con el formato esperado:
    * **macOS:** directorio terminado en `.app` cuyo nombre corresponda a `Alchemix.app` (o `alchemix*.app`).
    * **Linux:** fichero regular (no symlink) terminado en `.AppImage` cuyo nombre contenga `alchemix` (case-insensitive).
  * Si la validación falla, se ignora/rechaza esa ruta con aviso explícito y código de seguridad según corresponda, sin borrar nada fuera de lugar.
* **Desglose y cálculo de tamaño:** Antes de borrar (y en `--dry-run`), muestra el desglose por categoría (`.venv`, `models`, `uv`, `logs`, `config.json`, `app/other`) y el **total exacto/aproximado en MB/GB** a liberar.
* **Robustez ante bloqueos y enlaces:** Política de reintentos con espera incremental para manejar bloqueos transitorios (`PermissionError` / `WinError 32`) y limpieza de atributos de solo lectura antes de reintentar el borrado. Enlaces simbólicos y *junctions* NTFS se detectan antes de resolver rutas (`is_symlink()` / `is_junction()`) y solo se desenlazan sin recursión.
* **Guarda de repositorio de desarrollo:** Si cualquier directorio objetivo (o cualquiera de sus padres) contiene `.git/`, el flujo automático y la invocación CLI rechazan la eliminación (`EXIT_SAFETY_REFUSED = 2`) para evitar borrar código fuente del desarrollador.

#### 5. Contrato UI (`SettingsModal`, Vista `06` — `E16.3`, `E36.3`) y Endpoints Backend

* **Detección fiable de plataforma:** el frontend consulta `GET /api/v1/system/platform` (`{ "os_name": "windows" | "macos" | "linux", "uninstall_via_os": boolean }`) para decidir la UI de desinstalación sin depender únicamente de `navigator.userAgent`.
* **Control en UI en Windows (`uninstall_via_os: true`):**
  * Sustituye el botón de desinstalación directa por un aviso localizado (**`CAT | ES | EN`**) indicando que la desinstalación en Windows se realiza desde **Configuración → Aplicaciones** (y que conserva `output_dir`) junto a un botón que invoca `POST /api/v1/system/open-apps-settings` (`ms-settings:appsfeatures` vía `os.startfile`, con fallback seguro a `control appwiz.cpl`).
* **Control en UI en macOS y Linux (`uninstall_via_os: false`):**
  * Acción sutil de peligro con etiqueta localizada (**`CAT | ES | EN`**): *«Desinstal·lar Alchemix…»* / *«Desinstalar Alchemix…»* / *«Uninstall Alchemix…»*.
  * Al pulsarla, invoca `coordinator.stopAll()` y abre un diálogo modal de confirmación explícita (estética BG2) que enumera:
    * **Se eliminará:** aplicación (`Alchemix.app` o `.AppImage`), modelos descargados (`models/`), motores de inferencia (`.venv/`), entorno `uv` aislado (`uv/`), registros de diagnóstico (`logs/`), configuración (`config.json`) y cachés/preferencias/integraciones de escritorio.
    * **Se conservará:** archivos de audio exportados en `output_dir` (mostrando la ruta real configurada).
    * Botones: *Cancelar* y *Confirmar desinstalación*.
* **Endpoint `POST /api/v1/system/uninstall` (requiere `X-Session-Token`):**
  * Respuesta JSON: `{ "ok": boolean, "supported": boolean, "reason"?: string }`.
  * **En Windows:** devuelve `{ "ok": false, "supported": false, "reason": "managed_by_os" }` sin lanzar `uninstall.py` ni cerrar la ventana (la desinstalación oficial se ejecuta desde el SO vía `Uninstall.exe`).
  * **Guardas de ejecución (macOS/Linux):** Si `state.window is None` (`reason: "headless"`), el directorio de la app/objetivo es un checkout de desarrollo (`reason: "dev_checkout"`), falta `scripts/uninstall.py`, o no existe un intérprete Python externo fuera de `<data_dir>/.venv` (`reason: "no_external_python"`), devuelve `{ "ok": false, "supported": false, "reason": ... }` sin ejecutar ningún borrado ni destruir la ventana.
  * **Flujo en instalación gestionada (macOS/Linux):**
    1. Ejecuta `state.cancel_all_operations()` para detener descargas e inferencias activas.
    2. Resuelve `<data_dir>`, `<config_dir>` (`state.config_manager.config_path.parent`), `<output_dir>` (con fallback seguro si `config.json` está corrupto) y `<app_path>` cuando proceda (bundle `.app` contenedor en macOS o variable de entorno `APPIMAGE` en Linux).
    3. **Copia `scripts/uninstall.py` a un archivo temporal único** (`tempfile.mkstemp()`) antes de lanzarlo, evitando que el intérprete mantenga bloqueado el script dentro de la instalación.
    4. Lanza el proceso desacoplado (`start_new_session=True`) usando el intérprete externo seleccionado ejecutando `uninstall.py --wait-pid <os.getpid()> --yes --remove-self --include-os-traces --data-dir <data_dir> --config-dir <config_dir> [--output-dir <output_dir>] [--app-path <app_path>]`.
    5. Programa `window.destroy()` diferido (~80 ms, mismo patrón de cierre limpio que `POST /api/v1/system/window/close`) y devuelve `{ "ok": true, "supported": true }`.

### 4.5. Contrato de Logs de Diagnóstico Rotativos (`E17`)

Permite capturar registros detallados en texto plano durante el *beta testing* multiplataforma (especialmente macOS y Linux) sin afectar al rendimiento ni generar archivos en disco cuando la opción está desactivada.

#### 1. Activación, Log Único de Sesión y Ciclo de Vida (`config.json`, `ALCHEMIX_LOG_PATH`)

* **Archivo único de log por ejecución completa (`Proceso 0 → Proceso 1 → Proceso 2`):**
  * Cuando arranca el **Proceso 0** (`launcher/entrypoint.py`) con `enable_diagnostic_logs != false` en `config.json`, crea el único archivo `alchemix_*.log` de la sesión mediante `alchemix.platform.logging_base` (aplicando la rotación `MAX_LOG_FILES = 5`), **cierra su `FileHandler` antes de invocar al Proceso 1** para evitar bloqueos de fichero en Windows y propaga su ruta en la variable de entorno **`ALCHEMIX_LOG_PATH`**. *(Solo si necesita registrar un error o una recuperación reactiva tras finalizar Proceso 1, reabre el mismo archivo en modo `append`.)*
  * **`resolve_session_log_path(logs_dir)` y `DiagnosticLogManager` en el Proceso 1** (`src/alchemix/core/logging_utils.py`) validan `ALCHEMIX_LOG_PATH` (rechazando symlinks, rutas fuera de `logs_dir`, no-archivos y nombres inesperados) y **reutilizan ese archivo en modo `append`** (sin crear un segundo archivo ni ejecutar una segunda poda de rotación), propagando el mismo `log_path` al **Proceso 2** (subprocesos de inferencia).
  * En ejecución *standalone* (sin launcher, p. ej. desarrollo/PyCharm), el Proceso 1 crea ese único archivo de sesión y aplica la rotación `MAX_LOG_FILES = 5` una sola vez.
* **Clave persistente (opcional y retrocompatible):** `enable_diagnostic_logs: bool = True`. Si la clave falta en `config.json` o vale `null`, resuelve a `true` por defecto en la serie `0.1.x` (`E19`).
* **Comportamiento cuando está en `false` explícito:** Un `"enable_diagnostic_logs": false` explícito se respeta siempre, con **0 archivos creados y 0 operaciones I/O** de escritura en `<data_dir>/logs/` en todos los procesos (`Proceso 0`, `Proceso 1` y `Proceso 2`).
* **Activación en caliente desde `SettingsModal` (`06`):** El cambio se aplica inmediatamente sin errores ni necesidad de reiniciar:
  * Al pasar de `false` → `true` (o al arrancar *standalone* con `enable_diagnostic_logs = true`), se crea un nuevo archivo de sesión (aplicando rotación).
  * Al pasar de `true` → `false`, se detiene la escritura y se cierra limpiamente el descriptor de sesión.
* **Preservación del handler activo bajo `uvicorn` (`B01`):** El arranque del servidor HTTP embebido (`uvicorn`) no debe cerrar ni reiniciar el `FileHandler` de diagnóstico ya configurado en el logger `"alchemix"` (p. ej. usando `log_config=None` en `uvicorn.Config` y/o stream resiliente en el gestor de logs) para garantizar que `[EVENT:api]`, `[EVENT:client_error]` y los registros `alchemix.*` del proceso padre se escriban siempre en el archivo de sesión.

#### 2. Ubicación y Rotación (`MAX_LOG_FILES = 5`)

| Plataforma | Directorio gestionado (`<data_dir>/logs/`) |
| :--- | :--- |
| **Windows** | `%LOCALAPPDATA%\Alchemix\logs\` |
| **macOS** | `~/Library/Application Support/Alchemix/logs/` |
| **Linux** | `$XDG_DATA_HOME/alchemix/logs/` *(fallback `~/.local/share/alchemix/logs/`)* |

* **Separación de `models/`:** Los logs viven en `<data_dir>/logs/` para no mezclarlos con los checkpoints descargados y quedan incluidos automáticamente en la eliminación de `E16`.
* **Nombre y codificación:** Texto plano **UTF-8** con patrón **`alchemix_YYYY-MM-DD_HH-MM-SS.log`**.
* **Retención fija (`MAX_LOG_FILES = 5`):** Al crear un nuevo archivo de sesión, se ordenan los archivos `alchemix_*.log` existentes por antigüedad y se eliminan los más antiguos para conservar **como máximo 5 archivos** (al iniciarse la 6.ª sesión se borra la más antigua).

#### 3. Contenido Obligatorio y Privacidad Estricta (Redacción de Tokens)

1. **Cabecera de sesión:** versión de la app, SO y arquitectura, perfil de hardware completo (CPU, RAM, GPUs detectadas, drivers), `recommended_backend`, `active_backend`, disponibilidad efectiva de **`PyTorch`** (`cuda`, `rocm`, `xpu`, `mps`, `cpu`), `active_mode` e `installed_modes`.
2. **Llamadas API (middleware FastAPI):** timestamp ISO, método HTTP, ruta, código de estado HTTP, duración (`ms`) y `error_code` cuando exista.
   * **Redacción obligatoria de secretos:** enmascarar **siempre** el encabezado **`X-Session-Token`** y cualquier query param **`?token=...`** (sustituidos por `[REDACTED]`). Ningún token de sesión ni credencial puede aparecer en el log.
3. **Detección de hardware (`src/alchemix/platform/hardware.py`, 100 % stdlib):** resultado, fallos y *timeouts* de cada sonda del sistema (`nvidia-smi`, `Win32_VideoController`, `lspci`, `sw_vers`, RAM/SO), errores de JSON inválido, adaptadores ignorados (p. ej. *Microsoft Basic Render Driver*), GPU seleccionada y `recommended_backend`, advertencias accionables (`warnings`) y restricciones de modos.
4. **Descarga, bootstrap optimista y recuperación reactiva (`launcher/bootstrap.py`, `launcher/entrypoint.py`, sobre `alchemix.platform.logging_base`):** verificación del hash de `uv.lock` (`lock_hash` vs. hash almacenado y `needs_sync`), decisión de *fast-path* (omisión de `detect_hardware()` y *smoke test* previo cuando el hash coincide), ejecución de `uv python install` y `uv sync --frozen --extra <backend>` con códigos de salida y `stdout`/`stderr` redactados, resultado y `stderr` del *smoke test* post-sync por backend, degradación/fallback (`cuda -> cpu`, `rocm -> cpu`, etc.), traza de recuperación reactiva (máx. 1 reintento en el mismo `ALCHEMIX_LOG_PATH` en modo `append`) y `BootstrapResult` final.
5. **Descarga, verificación, reparación y borrado de modelos (`installer/downloader.py`, `installer/manager.py`, `api/routes_models.py`) e higiene de arranque (`app.py`):** plan previo de operación (`mode`, assets faltantes/omitidos, bytes totales, requeridos y libres en disco), inicio/fin/cancelación/duración/velocidad de descarga, cada intento y salto entre *mirrors* (URL redactada sin credenciales ni tokens, código HTTP o fallo de red), resultado de la verificación SHA-256 (mismatch esperado vs. real), operaciones de reparación/borrado de modo, limpieza de carpetas y parciales huérfanos (`*.tmp_*` / `*.part`) en `run_startup_hygiene` y ***traceback* completo** ante excepciones inesperadas (incluido el trabajador en segundo plano).
6. **Inferencia (incluyendo subproceso aislado de `jobs.py`):** modo activo, tarea (`acapella` / `instrumental` / `stems`), motor y dispositivo real utilizado (p. ej. en `pytorch_backend.py`), mensajes de `audio-separator`, duraciones de carga e inferencia y ***traceback* completo** ante cualquier fallo.
7. **Errores críticos de frontend (acotados):** fallos JS/WebGL recibidos vía `POST /api/v1/system/logs/client-error` (`message`, `source?`, `stack?`) truncados a un tamaño máximo seguro.

#### 4. Endpoints Autenticados `/api/v1/system/logs/*` (requieren `X-Session-Token`)

| Método y Ruta | Comportamiento | Payload / Respuesta |
| :--- | :--- | :--- |
| `POST /api/v1/system/logs/open-folder` | Crea `<data_dir>/logs/` si aún no existe y la abre en el explorador del sistema operativo. | `{ "ok": boolean, "path": string }` |
| `POST /api/v1/system/logs/client-error` | Acepta errores críticos de frontend con longitud acotada y los vuelca en el log de sesión activo cuando `enable_diagnostic_logs` está habilitado (no-op seguro si está desactivado). | Req: `{ "message": string, "source"?: string, "stack"?: string }` → `{ "ok": boolean }` |

#### 5. Integración UI (`SettingsModal`, Vista `06`)

* **Toggle trilingüe (`CAT | ES | EN`):** *«Logs de diagnòstic»* / *«Logs de diagnóstico»* / *«Diagnostic logs»*, activado por defecto en `0.1.x` (`true`) y aplicado en borrador al pulsar *Guardar cambios*.
* **Botón *«Abrir carpeta de logs»*:** disponible tanto al activar la opción como para consultar logs de sesiones anteriores sin salir de Ajustes.

---

## 5. Manejo de Errores y Estados Límite

Todas las respuestas de error HTTP devuelven el contrato JSON uniforme `{ "error_code": string, "i18n_key": string, "details": object }`:

| Escenario (`SPEC-FUNC §7.2` / ADR-004) | `error_code` | HTTP | Detección | Comportamiento y Recuperación |
| :--- | :--- | :---: | :--- | :--- |
| **Sin conexión a internet** | `ERR_NO_INTERNET` | `503` | Fallo DNS/connect en `httpx` o `huggingface_hub` antes/durante descarga. | Limpia `*.part`, muestra aviso localizado con botón *Reintentar*. |
| **Asset inaccesible por URL (404/403/5xx)** | `ERR_ASSET_UNREACHABLE` | `502` | Respuesta HTTP no 2xx tras agotar *mirrors* en `sources`. | Limpia `*.part`, indica exactamente qué modelo/URL falló y ofrece reintentar. |
| **Hash SHA-256 inválido** | `ERR_CHECKSUM_MISMATCH` | `502` | Discrepancia al verificar el archivo `.part` descargado. | Borra `.part` inmediatamente, intenta siguiente `source`; si persiste, informa error de integridad. |
| **Espacio insuficiente (descarga o inferencia)** | `ERR_INSUFFICIENT_DISK_SPACE` | `507` | `shutil.disk_usage()` `< 1.5x` en descargas o `< 2.0x` en inferencia. | Bloquea la operación antes de escribir en disco; muestra espacio requerido vs. disponible. |
| **Archivo de audio corrupto o no soportado** | `ERR_AUDIO_UNSUPPORTED_OR_CORRUPT` | `422` | Excepción `soundfile.LibsndfileError` o duración `<= 0` s. | Muestra mensaje claro indicando formatos válidos (`WAV`, `FLAC`, `MP3`) sin alterar el estado previo. |
| **Driver NVIDIA antiguo o GPU `< sm_75`** | `WARN_NVIDIA_DRIVER_OUTDATED` | `200` *(warning)* | `alchemix/platform/hardware.py` detecta driver incompatible con `cu130` o GPU `< sm_75`. | Muestra aviso accionable para actualizar drivers NVIDIA y degrada a **`cpu` (solo `light`)**. |
| **Linux AMD sin permisos `/dev/kfd`** | `WARN_LINUX_KFD_PERMISSIONS` | `200` *(warning)* | `os.access("/dev/kfd", R_OK\|W_OK) == False`. | Degrada a `cpu` (habilita solo `light`) y muestra comando `sudo usermod -aG render,video $USER`. |
| **Modo no soportado por el backend efectivo** | `ERR_MODE_UNSUPPORTED_BY_BACKEND` | `409` | `POST /api/v1/models/plan` o `POST /api/v1/models/download` con un modo fuera de `allowed_modes` (p. ej. `normal`/`studio` en `cpu`). | Rechaza la planificación/descarga y devuelve el motivo exacto de restricción (`mode_restrictions`). |
| **Sin ningún modo instalado al extraer** | `ERR_NO_MODE_INSTALLED` | `409` | `POST /api/v1/jobs` con `active_mode == null` o `installed_modes == []`. | La UI redirige/abre directamente la pantalla de Gestión/Descarga de Modos indicando que se requiere al menos un modo instalado. |
| **Modo instalado incompleto o corrupto** | `ERR_MODE_INCOMPLETE` | `409` | Falta algún checkpoint o falla SHA-256 en `<models_dir>/<mode_id>/`. | Marca el modo como `incomplete` y ofrece el botón *«Reparar / Redescargar faltantes»* (`POST /api/v1/modes/{mode_id}/repair`). |
| **OOM en GPU durante inferencia** | `ERR_INFERENCE_OOM` | `500` | `torch.OutOfMemoryError` / error de asignación en subproceso. | Reintenta automáticamente 1 vez con `chunk_size` reducido a la mitad; si persiste, limpia `.tmp_<job_id>/` y sugiere liberar apps o bajar de modo. |
| **Cierre abrupto / caída de energía** | *(Higiene de arranque)* | N/A | Rutina en `app.py` al iniciar. | Elimina automáticamente `.tmp_*` en `output_dir` y `*.part` en `models_dir`. |

---

## 6. Entorno de Desarrollo Local (DX, Ejecución en Caliente y Build Local)

### 6.1. Requisitos Mínimos del Desarrollador

* **Python:** `3.11` o `3.12` (o gestionado automáticamente por `uv`).
* **`uv`:** `>= 0.5` (Astral).
* **Node.js:** `20 LTS` + `npm` (para el frontend Vite + TypeScript).
* **Git:** `>= 2.40`.

### 6.2. Instalación del Entorno de Desarrollo

```bash
# 1. Instalar dependencias Python + backend local (sustituir <backend> por cuda|rocm|xpu|macos|cpu)
uv sync --extra <backend> --dev

# 2. Instalar dependencias del frontend
npm --prefix frontend install
```

### 6.3. Ejecución en Caliente (*Hot-Reload*) sin Reempaquetar

Para iterar código Python y TypeScript en subsegundos sin reconstruir el paquete:

```bash
# Terminal 1 — Backend FastAPI con recarga en caliente
uv run uvicorn alchemix.api.server:app --reload --host 127.0.0.1 --port 8765

# Terminal 2 — Frontend Vite con HMR (proxy automático a :8765)
npm --prefix frontend run dev

# Terminal 3 (opcional) — Abrir ventana nativa pywebview apuntando a Vite HMR con DevTools
ALCHEMIX_DEV_URL=http://127.0.0.1:5173 uv run python -m alchemix.app
```

### 6.4. Pipeline de Gráficos UI (`vector_svg_and_webgl`) y Script de Build Local (`scripts/bake_ui_assets.py` y `scripts/build_local.py`)

El pipeline de gráficos UI sigue un flujo determinista en dos tiempos (ver arquitectura detallada de carpetas en [ui_design_reference.md](../docs/developers/ui_design_reference.md) y `ADR-011`):

1. **Exportación local de iconos SVG (`scripts/bake_ui_assets.py`, 100 % Python stdlib):**
   * Solo es necesario ejecutarlo cuando se modifica algún shader o generador dentro de `ui_graphics/` (no requiere Playwright, Chromium ni Pillow).
   * Exporta los **11 iconos SVG** en `frontend/public/assets/ui/icons/` y escribe **`frontend/public/assets/ui/bake_manifest.json`** (`bake_mode: "vector_svg_and_webgl"`) con el hash determinista de `ui_graphics/`.
   * Ambos directorios (`ui_graphics/` y `frontend/public/assets/ui/`, sin Git LFS) se confirman juntos en Git.

```bash
# Ejecutar solo cuando cambie ui_graphics/ (estación de desarrollo):
uv run python scripts/bake_ui_assets.py

# Comprobación rápida (< 0.1 s, sin GPU/WebGL) de sincronización ui_graphics/ vs. bake_manifest.json:
uv run python scripts/bake_ui_assets.py --check
```

2. **Compilación y empaquetado multiplataforma (`scripts/build_local.py`):**
   * Permite compilar y desplegar localmente **sin depender de GitHub Actions**, y es el mismo script invocado por `release.yml`.
   * Valida automáticamente en Python (`< 0.1 s`, **0 GPU / 0 WebGL / 0 navegador headless**) que el hash de `ui_graphics/` coincide con `frontend/public/assets/ui/bake_manifest.json`, compila `frontend/dist/` (`npm run build`) y **excluye explícitamente `ui_graphics/` y `scripts/bake_ui_assets.py`** del paquete final de release.

```bash
# Valida hash UI + compila frontend/dist + empaqueta el Thin Bootstrapper para el SO actual en dist/
uv run python scripts/build_local.py

# Build nativo ejecutable único (.exe NSIS / .AppImage / .dmg) empaquetando el binario uv bajo scripts/packaging/
uv run --only-group packaging python scripts/build_local.py --format native --uv-binary <ruta-a-uv> --output-dir dist

# Opciones soportadas:
#   --format zip|native  Formato de salida (zip para desarrollo/paridad local; native para release ejecutable único)
#   --uv-binary <ruta>   Ruta al binario uv a empaquetar dentro del artefacto nativo (plantillas en scripts/packaging/)
#   --bake               Fuerza la ejecución previa de bake_ui_assets.py en la estación de desarrollo
#   --skip-frontend      Omite npm run build si no hubo cambios en frontend/
#   --install-local      Despliega el nuevo build en el directorio local de instalación del usuario
```

**Garantía de preservación de modelos y motores en redespliegues locales (ADR-009):**
* Tanto el modo desarrollo como `scripts/build_local.py --install-local` **preservan intactos**:
  1. Todos los **modelos descargados** en el directorio gestionado de `platformdirs` (`models/`).
  2. El archivo de preferencias del usuario (`config.json`).
  3. El entorno aislado **`.venv` y el entorno/caché aislados de `uv` (`<data_dir>/uv/`)** con el motor de inferencia (`PyTorch`: `cuda` / `rocm` / `xpu` / `macos` MPS / `cpu`).
* Cuando **`uv.lock` no ha cambiado**, el bootstrapper detecta que el hash `.venv/.alchemix_lock_hash` coincide y **omite por completo `uv sync`**: reconstruir y redesplegar una modificación de código Python o frontend tarda solo unos segundos y **nunca vuelve a descargar modelos ni motores**.

---

## 7. Estrategia de CI/CD en GitHub Actions y Licencias Open Source

### 7.1. Pipelines en `.github/workflows/`

1. **`ci.yml` (en cada `push` y `pull_request`, runners gratuitos sin GPU, sin WebGL ni navegador headless):**
   * `ruff check .` y `ruff format --check .` (linting y formato).
   * `mypy src/ launcher/` (tipado estático estricto).
   * `uv lock --check` (verifica que el lockfile multi-backend no tiene conflictos).
   * `check_versions.py` **con guarda condicional** (se ejecuta solo cuando existe `.agents/hooks/check_versions.py` en entorno local/privado, evitando fallos en el repositorio público sin `.agents/`).
   * `python scripts/bake_ui_assets.py --check` (validación rápida en Python `< 0.1 s` del hash de `ui_graphics/` contra `frontend/public/assets/ui/bake_manifest.json`, **sin ejecutar WebGL ni requerir GPU o navegador headless**).
   * `uv run pytest tests/ -v` (suite completa de tests unitarios e integración sin GPU: guardián AST 100 % stdlib de `src/alchemix/platform/` y `src/alchemix/__init__.py`, `alchemix/platform/hardware.py`, `alchemix/platform/logging_base.py`, `InferenceRouter`, `models_manifest.json`, cancelación transaccional `.tmp_*`/`*.part`, `AudioService`, `desktop/` (`window_bounds.py`, `window_lifecycle.py`, `app_icon.py`), `cpu_tuning.py`, logs y API FastAPI).
   * `npm --prefix frontend ci && npm --prefix frontend run build` (verifica compilación TypeScript y bundle Vite).

2. **`release.yml` (al publicar un tag `v*.*.*`):**
   * Instala exclusivamente el grupo de empaquetado (`uv sync --only-group packaging --frozen`; **sin grupo `dev`** ni runtimes de inferencia).
   * Ejecuta en matriz paralela sobre runners gratuitos (**0 GPU, 0 WebGL, 0 navegador headless**), generando **un único archivo ejecutable por SO** con el binario `uv` empaquetado:
     * `windows-latest` → `Alchemix-x64-windows.exe` (instalador **NSIS**, `uv.exe` empaquetado).
     * `ubuntu-latest` → `Alchemix-x86_64-linux.AppImage` (`PyInstaller --onedir` + `appimagetool`, `uv` empaquetado).
     * `macos-15` (`arm64`) → `Alchemix-arm64-macos.dmg` (`Alchemix.app` vía `PyInstaller --onedir --windowed` + `hdiutil`, `uv` empaquetado).
   * **Validación de barrera stdlib y paridad Local ↔ CI (ADR-003, ADR-009, ADR-011):** Antes de empaquetar, cada job de la matriz ejecuta **`scripts/build_local.py --check-stdlib-boundary`** para garantizar que `src/alchemix/platform/` y `src/alchemix/__init__.py` no contienen imports fuera de la librería estándar, y a continuación invoca **`uv run --no-default-groups --only-group packaging python scripts/build_local.py --format native --uv-binary <ruta-a-uv> --output-dir dist`** (con `--paths src` en PyInstaller), que revalida dicha barrera y el hash de `ui_graphics/` contra `frontend/public/assets/ui/bake_manifest.json`, empaqueta `frontend/dist/` (iconos SVG + fuentes OFL) e iconos del caldero (`src/alchemix/assets/`) y **excluye explícitamente `ui_graphics/` y `scripts/bake_ui_assets.py`** del artefacto final.
   * **Puerta de tamaño:** Verifica que cada artefacto del *Thin Bootstrapper* sea estrictamente **`< 80 MiB`** (muy por debajo del límite de 2 GiB de GitHub Releases).
   * **Integridad y publicación:** Genera **`SHA256SUMS.txt`** combinado de los 3 artefactos y publica automáticamente el release en GitHub Releases.

### 7.2. Matriz de Cumplimiento de Licencias 100 % Open Source (v0.1)

Ningún componente de v0.1 utiliza licencias comerciales, GPL copyleft fuerte ni runtimes propietarios (descartados explícitamente `TensorRT` y `wavesurfer-multitrack`):

| Componente | Rol | Licencia (OSI / OFL) |
| :--- | :--- | :--- |
| **FastAPI / Uvicorn / Pydantic / httpx** | Backend HTTP/WS y descargas | MIT / BSD-3-Clause |
| **`pywebview`** | Ventana de escritorio nativa | BSD-3-Clause |
| **Vite / TypeScript** | Build y lógica de frontend | MIT / Apache-2.0 |
| **`Uncial Antiqua` / `Almendra` (`.woff2` locales)** | Tipografías del tema oficial Alchemix (100 % offline) | SIL OFL 1.1 |
| **`wavesurfer.js` (core)** | Renderizado de forma de onda | BSD-3-Clause |
| **`soundfile` (`libsndfile`) / NumPy / SciPy** | Decodificación, picos y salida `WAV` PCM | BSD-3-Clause (`soundfile`, NumPy, SciPy) / LGPL-2.1 (`libsndfile`) |
| **`audio-separator` (`python-audio-separator`)** | Orquestación de arquitecturas MDX23C / RoFormer / Demucs | MIT |
| **`uv` + `python-build-standalone`** | Provisionamiento de entorno Python | MIT / Apache-2.0 / PSF |
| **`PyInstaller`** | Empaquetado nativo del lanzador (`[dependency-groups] packaging`) | GPLv2 con excepción de *bootloader* |
| **`NSIS`** | Instalador único de Windows (`Alchemix-x64-windows.exe`) | zlib/libpng (OSI) |
| **`AppImageKit`** (`appimagetool`) | Empaquetado único de Linux (`Alchemix-x86_64-linux.AppImage`) | MIT |
| **PyTorch / `torchaudio`** | Único motor de inferencia activo en v0.1 (`cuda` `cu130` / `rocm` / `xpu` / `macos` MPS / `cpu`) | BSD-3-Clause |
| **Modelos v0.1** (`MDX23C`, `HTDemucs`, `Mel-Band`, `BS-RoFormer`) | Pesos de separación en formato único `.ckpt` / `.th` (sin tokens) | MIT |

> **Nota sobre rutas futuras opcionales (fuera de v0.1) y licencias de terceros:** `CUDA cu126` (Maxwell/Pascal `< sm_75`), `ONNX Runtime` / `DirectML`, `OpenVINO` y `Apple MLX` nativo no se empaquetan ni instalan en v0.1 y quedan documentados como posibles optimizaciones opcionales en v0.2+. La licencia del proyecto se distribuye en **`LICENSE`** (MIT) y el inventario consolidado de licencias de terceros en **`THIRD_PARTY_LICENSES.md`** (objetivo de inclusión junto a `LICENSE` en el artefacto de release generado por `scripts/build_local.py`).
