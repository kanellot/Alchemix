---
doc_id: SPEC-TECH
version: "0.1.0"
spec_series: "0.1"
implements_functional: "0.1.0"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2026-12-17"
---

# Especificación Técnica — kAudio Studio (v0.1.0)

> **Propósito del documento:** Definir la arquitectura de software, los contratos de módulos e interfaces (Python, REST/WebSocket, JSON), los umbrales exactos de hardware, el entorno de desarrollo local y la estrategia de CI/CD para implementar **kAudio Studio v0.1.x**, cumpliendo estrictamente [especificacion_funcional.md](file:///c:/Users/kanel/kAduio_Studio/spec/especificacion_funcional.md) (`SPEC-FUNC v0.1.0`), [arquitectura_software.md](file:///c:/Users/kanel/kAduio_Studio/spec/arquitectura_software.md) (`SPEC-ARCH v0.1.0`) y los 10 registros de [ADRs.md](file:///c:/Users/kanel/kAduio_Studio/spec/ADRs.md) (`SPEC-ADR v0.1.0`).

---

## 1. Visión Arquitectónica y Estructura del Repositorio

### 1.1. Arquitectura General del Sistema

**kAudio Studio** sigue una arquitectura de **aplicación de escritorio híbrida 100 % local** compuesta por cuatro planos desacoplados:

1. **Plano de Arranque y Provisionamiento (`launcher/`):** *Thin Bootstrapper* ligero (`< 80 MB`) sin dependencias pesadas que detecta el hardware del equipo, provisiona Python (`python-build-standalone`) y el entorno aislado `.venv` con `uv sync --extra <backend>` (ADR-003).
2. **Plano de Presentación (`frontend/` + `pywebview`):** Ventana nativa del SO (`pywebview`, ADR-001) que renderiza un bundle estático ligero (Vite + TypeScript + `wavesurfer.js` core + Web Audio API + `i18n/{es,en}.json`, ADR-002, ADR-009) servido localmente por FastAPI.
3. **Plano de Control y Servicios (`src/kaudio/`):** Servidor local **FastAPI** enlazado exclusivamente a `127.0.0.1` en puerto efímero con autenticación por token de sesión por arranque. Orquesta configuración (`config.json`), catálogo (`models_manifest.json`), descargas transaccionales, decodificación/picos de audio (`soundfile`) y ciclo de vida de trabajos.
4. **Plano de Cómputo Aislado (Subproceso de Inferencia — Política Zero-Idle):** Cada tarea de separación de audio (**Acapella**, **Instrumental**, **Stems**) se ejecuta en un **subproceso hijo aislado** (`spawn`) que carga el modelo bajo demanda desde caché local, invoca el `InferenceRouter` (`PyTorch`, `ONNX Runtime`, `Apple MLX`, `OpenVINO`, ADR-004), escribe en `.tmp_<job_id>/` y garantiza cancelación instantánea con 0 residuos (ADR-008) y liberación del 100 % de VRAM/RAM al terminar (ADR-010).

> **Referencia visual y stack consolidado:** Para el diagrama arquitectónico completo, el diagrama de secuencia del ciclo de vida **Zero-Idle** y el inventario consolidado end-to-end del stack open source, consultar [arquitectura_software.md](file:///c:/Users/kanel/kAduio_Studio/spec/arquitectura_software.md) (`SPEC-ARCH v0.1.0`).

```mermaid
flowchart TD
    subgraph Desktop["Ventana Nativa (pywebview: WebView2 / WKWebView / WebKit2GTK)"]
        UI["Frontend Vite + TypeScript + i18n (es/en)"]
        PLAYER["Reproductor: Web Audio API (AudioContext + GainNodes) + wavesurfer.js core"]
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
        ENG["InferenceBackend: PyTorch | ONNX Runtime | MLX | OpenVINO"]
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
kAudio_Studio/
├── .github/
│   └── workflows/
│       ├── ci.yml                     # Lint, mypy, pytest, check_versions.py, uv lock --check, vite build
│       └── release.yml                # Matriz Win/Linux/macOS invocando scripts/build_local.py + SHA256SUMS
├── docs/
│   ├── usuarios/                      # Guía de usuario final (mantenida por Specs Agent)
│   └── developers/                    # Documentación técnica de arquitectura y contribución
├── frontend/
│   ├── package.json                   # Dependencias mínimas: vite, typescript, wavesurfer.js (core)
│   ├── tsconfig.json                  # Tipado estricto TypeScript
│   ├── vite.config.ts                 # Proxy dev hacia 127.0.0.1:8765 y build estático a frontend/dist/
│   ├── index.html
│   └── src/
│       ├── main.ts                    # Punto de entrada y gestor de vistas (Wizard / Main / Modos)
│       ├── api/                       # Cliente tipado REST + WebSocket (con X-Session-Token)
│       ├── audio/                     # AudioTransportCoordinator, MultiTrackPlayer, WaveformView
│       ├── i18n/
│       │   ├── es.json                # Traducciones en español (idioma por defecto)
│       │   └── en.json                # Traducciones en inglés
│       └── ui/                        # Componentes: OnboardingWizard, TaskDialog, ModeManager, DropZone
├── launcher/
│   ├── __init__.py
│   ├── detect_hardware.py             # Sondeo OS/GPU/VRAM/RAM/drivers (100 % stdlib + ctypes, sin PyTorch)
│   └── bootstrap.py                   # Provisiona Python + .venv vía uv sync --extra <backend> + smoke test
├── manifests/
│   └── models_manifest.json           # Catálogo versionado de modelos v0.1 (URLs, SHA-256, licencias, VRAM)
├── scripts/
│   └── build_local.py                 # Script único multiplataforma de build/despliegue local y CI (release.yml)
├── spec/
│   ├── especificacion_funcional.md    # SPEC-FUNC v0.1.0
│   ├── especificacion_tecnica.md      # SPEC-TECH v0.1.0 (este documento)
│   ├── arquitectura_software.md       # SPEC-ARCH v0.1.0 (arquitectura visual, Zero-Idle y stack completo)
│   ├── ADRs.md                        # SPEC-ADR v0.1.0 (ADR-001 a ADR-010)
│   ├── FASES_DEL_PROYECTO.md          # SPEC-PHASES v0.1.0 (Fase 0 doc, Fase 1 impl v0.1, Fase 2 QA/release)
│   └── VERSIONS.md                    # Registro central de versiones
├── src/
│   └── kaudio/
│       ├── __init__.py                # __version__ = "0.1.0"
│       ├── app.py                     # Lanzador de FastAPI + ventana nativa pywebview (prod y dev)
│       ├── core/
│       │   ├── config.py              # ConfigManager (platformdirs + escritura atómica config.json)
│       │   ├── jobs.py                # JobManager (subproceso spawn, .tmp_<job_id>/, cancelación, numeración)
│       │   └── errors.py              # Jerarquía tipada de errores, warnings WARN_* y claves i18n
│       ├── audio_io/
│       │   └── audio.py               # AudioService (soundfile: validación, metadatos, picos y WAV PCM_24; NO reproduce)
│       ├── installer/
│       │   ├── manifest.py            # Carga y validación de manifests/models_manifest.json
│       │   ├── downloader.py          # Descarga resiliente (*.part, >=1.5x espacio, SHA-256, Range fallback)
│       │   └── manager.py             # Cálculo de espacio por asset/modo/total, conservación y borrado limpio
│       ├── engines/
│       │   ├── base.py                # Protocol InferenceBackend y dataclasses de entrada/salida
│       │   ├── router.py              # InferenceRouter (hardware + modelo → backend óptimo)
│       │   ├── pytorch_backend.py     # PyTorch (CUDA / ROCm / XPU / CPU)
│       │   ├── ort_backend.py         # ONNX Runtime (DirectML / CUDA / OpenVINO / CoreML / CPU)
│       │   ├── mlx_backend.py         # Apple MLX (macOS arm64 >= 14)
│       │   └── openvino_backend.py    # OpenVINO (CPU x86_64 / Intel GPU)
│       ├── tasks/
│       │   ├── base.py                # Contrato común SeparationTask
│       │   ├── acapella.py            # Pipeline Acapella (light / normal / studio)
│       │   ├── instrumental.py        # Pipeline Instrumental (incluye Ensemble secuencial en studio)
│       │   └── stems.py               # Pipeline Stems (HTDemucs 4s / HTDemucs 6s / BS-RoFormer-SW 6s)
│       └── api/
│           ├── server.py              # App FastAPI, middleware de token, estáticos y CORS dev
│           ├── routes_system.py       # /api/v1/system/* (hardware, config, i18n, carpetas)
│           ├── routes_models.py       # /api/v1/models/* (catálogo, descargas, modos, espacio, borrado)
│           ├── routes_audio.py        # /api/v1/audio/* (carga, metadatos, picos, streaming)
│           ├── routes_jobs.py         # /api/v1/jobs/* (lanzar tarea, cancelar, estado, resultados)
│           └── ws.py                  # WebSocket /ws/events (progreso descargas y tareas en tiempo real)
├── tests/
│   ├── unit/                          # Tests unitarios sin GPU (mocks HW, contratos, manifest, cancelación)
│   └── integration/                   # Tests API FastAPI + AudioService + JobManager con backend simulado
├── pyproject.toml                     # Dependencias base, extras mutuamente excluyentes e índices explícitos uv
└── uv.lock                            # Lockfile reproducible multiplataforma
```

### 1.3. Contrato de Dependencias Multi-Backend (`pyproject.toml`)

* **Versión de Python soportada:** `requires-python = ">=3.11,<3.13"`.
* **Dependencias base (`dependencies`):** `fastapi`, `uvicorn[standard]`, `pywebview`, `pydantic>=2.9`, `numpy>=1.26`, `scipy>=1.13`, `soundfile>=0.12`, `audio-separator>=0.24` (MIT — `python-audio-separator`, orquestación de arquitecturas MDX23C/RoFormer/Demucs en `engines/`), `huggingface-hub>=0.27`, `platformdirs>=4.3`, `httpx>=0.27`.
* **Extras mutuamente excluyentes (`[tool.uv] conflicts`):** exactamente uno por entorno `.venv`:
  * `cuda`: `torch`, `torchaudio` (índice explícito `pytorch-cu126`), `onnxruntime-gpu`.
  * `rocm`: `torch`, `torchaudio` (índice explícito `pytorch-rocm`).
  * `xpu`: `torch`, `torchaudio` (índice explícito `pytorch-xpu`), `openvino`, `onnxruntime-openvino`.
  * `directml`: `torch`, `torchaudio` (índice explícito `pytorch-cpu`), `onnxruntime-directml`.
  * `macos`: `torch`, `torchaudio`, `mlx`, `mlx-audio-separator`, `demucs-mlx` (condicionados a `sys_platform == 'darwin' and platform_machine == 'arm64'`), `onnxruntime`.
  * `cpu`: `torch`, `torchaudio` (índice explícito `pytorch-cpu`), `onnxruntime`, `openvino`.
* **Grupo de desarrollo (`[dependency-groups] dev`):** `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy`, `pyinstaller` (para empaquetado local del bootstrapper).

---

## 2. Definición Técnica y Contratos de los 4 Módulos

### 2.1. Módulo 1: Gestión de Motores de Inferencia y Ejecución de Tareas

**Responsabilidad:** Abstraer los 4 motores de inferencia open source (ADR-004), ejecutar los pipelines de **Acapella**, **Instrumental** y **Stems** en subproceso aislado bajo política **Zero-Idle** (ADR-010, [arquitectura_software.md](file:///c:/Users/kanel/kAduio_Studio/spec/arquitectura_software.md)), garantizar salida `WAV` PCM lineal (ADR-006) y cancelación transaccional con 0 residuos (ADR-008).

#### Interfaz `InferenceBackend` (`src/kaudio/engines/base.py`)

```python
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Protocol
import numpy as np

BackendName = Literal["pytorch", "onnxruntime", "mlx", "openvino"]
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
    def device(self) -> str: ...  # "cuda:0", "rocm:0", "xpu:0", "dml:0", "mps", "mlx", "cpu"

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

#### Reglas de Enrutamiento (`InferenceRouter`) y Pipelines

1. **Selección de motor por hardware y modelo:**
   * **Windows / Linux NVIDIA (`cuda`):** `PyTorchBackend(cuda)` (FP16 `autocast`) como principal; `ORTBackend(CUDAExecutionProvider)` opcional para modelos ONNX ligeros.
   * **Windows AMD / DX12 (`directml`):** `ORTBackend(DirectMLExecutionProvider)` para modelos ONNX (`light` y `normal`). Regla estricta de audio: **STFT / iSTFT se ejecutan siempre fuera del grafo ONNX** (NumPy/SciPy o PyTorch CPU) para evitar fallos en DirectML, OpenVINO y CoreML.
   * **Linux AMD (`rocm`):** `PyTorchBackend(rocm)` (con verificación previa de `/dev/kfd`).
   * **Windows / Linux Intel Arc / Core Ultra (`xpu`):** `PyTorchBackend(xpu)` + `OpenVINOBackend` / `ORTBackend(OpenVINOExecutionProvider)`.
   * **macOS Apple Silicon (`arm64`, macOS ≥ 14):** `MLXBackend` (`mlx-audio-separator` / `demucs-mlx`) como motor prioritario para toda separación.
   * **CPU universal (`cpu` — Windows, Linux, macOS Intel):** `ORTBackend(OpenVINOExecutionProvider | CPUExecutionProvider)` y `PyTorchBackend(cpu)` con `torch.set_num_threads(physical_cores)`.
2. **Pipelines por tarea (`src/kaudio/tasks/`):**
   * **`AcapellaTask`:** Carga el modelo asignado al modo activo (`MDX23C` / `Mel-Band RoFormer Vocals` / `BS-RoFormer Viperx 1297`) y devuelve `{"vocals": ndarray}`.
   * **`InstrumentalTask`:**
     * En `light`: usa `MDX23C InstVoc HQ` y extrae directamente la salida instrumental.
     * En `normal`: usa `Mel-Band RoFormer Inst`.
     * En `studio` (**Ensemble secuencial obligatorio**): carga `BS-RoFormer Viperx 1297` → infiere rama 1 (0–45 % progreso) → `backend.unload()` + limpieza de VRAM → carga `Mel-Band RoFormer Inst` → infiere rama 2 (45–90 % progreso) → `backend.unload()` → promedio ponderado (`0.5 * out_bs + 0.5 * out_mel`, 90–100 %). Nunca coexisten ambos modelos en VRAM.
   * **`StemsTask`:** Carga `HTDemucs v4` (4 pistas: `vocals`, `drums`, `bass`, `other`), `HTDemucs 6s` (6 pistas: añade `guitar`, `piano`) o `BS-RoFormer-SW` (6 pistas) con *chunking* adaptativo si la VRAM libre es `< 12 GB`.

#### Ejecución Aislada, Salida `WAV` PCM y Cancelación Transaccional (`src/kaudio/core/jobs.py`)

* **Validación previa:** Antes de lanzar el subproceso, `JobManager` verifica que: (1) los modelos requeridos existen y tienen SHA-256 válido, (2) no hay otro trabajo de inferencia activo (v0.1 ejecuta 1 trabajo a la vez), y (3) el espacio libre en el volumen de `output_dir` es `>= 2.0 × estimated_output_bytes` (calculado según duración × pistas × 44.1 kHz × 2 canales × 3 bytes `PCM_24`).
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
* **Higiene al arrancar:** Al iniciar `kaudio`, se eliminan automáticamente posibles carpetas huérfanas `.tmp_*` en `output_dir` y archivos `*.part` en el directorio de modelos derivados de cierres abruptos del SO.

---

### 2.2. Módulo 2: Instalador y Gestor de Motores y Modelos

**Responsabilidad:** Detectar el hardware sin PyTorch, provisionar el entorno aislado con `uv`, gestionar descargas resilientes/transaccionales y administrar el espacio en disco por asset y modo.

#### Detección de Hardware Sin Dependencias Pesadas (`launcher/detect_hardware.py`)

Devuelve un objeto `HardwareProfile` serializable a JSON usando únicamente la librería estándar de Python (`platform`, `subprocess`, `ctypes`, `os`, `pathlib`):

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
    recommended_backend: Literal["cuda", "rocm", "xpu", "directml", "macos", "cpu"]
    allowed_modes: tuple[ModeId, ...]
    recommended_mode: ModeId
    warnings: tuple[dict[str, str], ...]  # code, i18n_key, actionable_cmd (opcional)
```

* **Sondeo y mitigaciones obligatorias por plataforma (ADR-003, ADR-004):**
  * **Windows NVIDIA:** Consulta `nvml.dll` vía `ctypes` (fallback `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader`). Verifica **driver ≥ 550** para `cuda` (`torch+cu126`). Si es `< 550`, añade advertencia accionable (`WARN_NVIDIA_DRIVER_OUTDATED`) y propone degradación a `directml` o `cpu`.
  * **Windows AMD / Intel / DX12:** Enumera **todos** los adaptadores vía DXGI (`dxgi.dll` o `Get-CimInstance Win32_VideoController`), descartando *Microsoft Basic Render Driver* y puntuando para elegir siempre la GPU discreta en portátiles híbridos (Optimus / Switchable Graphics).
    * **Intel Arc / Core Ultra** → `xpu`.
    * **AMD Radeon (todas las DX12)** → **`directml` como opción prioritaria por defecto** (ADR-004); `rocm` solo como opción avanzada opcional en Win 11 RDNA 3/4 con fallback automático a `directml` si falla el *smoke test*.
  * **Linux:** Comprueba `/dev/nvidia0` + `nvidia-smi` (`cuda`, driver ≥ 550); `/dev/kfd` + `lspci -nn` (`1002:`) verificando acceso real `os.access("/dev/kfd", os.R_OK | os.W_OK)`. Si falta permiso, añade advertencia `WARN_LINUX_KFD_PERMISSIONS` con comando accionable `sudo usermod -aG render,video $USER` y degrada automáticamente a `cpu`. Para Intel Arc (`8086:`) usa `xpu`.
  * **macOS:** Comprueba `platform.machine()`, `sysctl -n hw.memsize` y `sw_vers -productVersion`. Si `arm64` y macOS `>= 14.0` → `macos` (Apple MLX); si `x86_64` o macOS `< 14.0` → `cpu`.

#### Bootstrapper `uv` (`launcher/bootstrap.py`)

1. Ubica el directorio de datos gestionado (`platformdirs.user_data_dir("kAudioStudio", appauthor=False)`).
2. Verifica si ya existe `.venv` y compara el hash SHA-256 de `uv.lock` empaquetado contra `.venv/.kaudio_lock_hash`:
   * **Si coincide:** omite la sincronización de motores y arranca inmediatamente (crucial para actualizaciones rápidas y redespliegues locales).
   * **Si no existe o cambió `uv.lock`:** ejecuta `uv python install 3.12` (si hace falta) y `uv sync --frozen --extra <backend>` en el `.venv` aislado.
3. Ejecuta un *smoke test* mínimo de tensor en el backend elegido; si falla por driver/entorno, registra aviso y degrada de forma segura (`directml` en Windows o `cpu`).

#### Descargador Resiliente y Gestor de Espacio (`src/kaudio/installer/`)

* **Descarga transaccional (`downloader.py`, ADR-008):**
  1. Calcula el total de bytes pendientes deduplicando modelos ya presentes y válidos.
  2. Comprueba espacio libre en disco: exige **`free_bytes >= 1.5 * total_pending_bytes`**; si no alcanza, aborta antes de abrir sockets devolviendo `ERR_INSUFFICIENT_DISK_SPACE`.
  3. Descarga secuencial o con concurrencia máxima de `2` descargas a `<models_dir>/<model_id>/<filename>.part` usando `huggingface_hub` (público, sin token, `gated: false`) con fallback automático a `httpx` streaming + cabecera `Range` ante bloqueos de red.
  4. Emite eventos de progreso (`bytes_downloaded`, `total_bytes`, `speed_bps`, `eta_sec`) por WebSocket cada 200 ms.
  5. Al finalizar, calcula **SHA-256 en streaming**; si coincide con `models_manifest.json`, ejecuta `os.replace(part_path, final_path)`. Si falla el hash, borra `.part` y prueba el siguiente `source` del manifiesto.
  6. **Cancelación:** cierra la conexión inmediatamente y elimina todos los `*.part` de la operación cancelada (0 residuos).
* **Gestor de Modos y Almacenamiento (`manager.py`, `SPEC-FUNC §4`):**
  * `get_storage_summary()` devuelve:
    * Espacio real en disco por cada **asset individual** instalado (y qué tareas/modos lo referencian).
    * Espacio agregado por **modo** (`light`, `normal`, `studio`), señalando explícitamente qué assets son compartidos (ej. `MDX23C` entre Acapella e Instrumental Ligero; `BS-RoFormer 1297` y `Mel-Band Inst` en Ensemble Estudio).
    * **Espacio total real** ocupado por la app en disco (sin doble conteo de assets compartidos).
  * `switch_mode(target_mode, tasks, keep_previous_modes: bool)`:
    * Descarga incremental: solo baja los assets faltantes para `(target_mode, tasks)`.
    * Si `keep_previous_modes=False`, tras completar con éxito la descarga nueva, elimina únicamente los assets del modo anterior que **no** sean referenciados por `target_mode` (ni por otros modos conservados), informando exactamente cuántos bytes se liberaron.
    * Si `keep_previous_modes=True`, conserva ambos modos en `config.json -> installed_modes` permitiendo alternar sin descargas.
  * `delete_asset(model_id)`: elimina el archivo del disco y actualiza la disponibilidad de tareas en la UI.

---

### 2.3. Módulo 3: Interfaz de Usuario (UI) e Internacionalización (i18n)

**Responsabilidad:** Ofrecer una experiencia de escritorio nativa, guiada y bilingüe (`es` por defecto / `en`), conectada de forma segura al backend local FastAPI.

#### Seguridad y Ciclo de Vida de Ventana (`src/kaudio/app.py`, `src/kaudio/api/server.py`)

* FastAPI se inicia en `127.0.0.1` con puerto efímero (`port=0`) asignado por el SO.
* En cada arranque se genera un token aleatorio criptográfico (`secrets.token_urlsafe(32)`) inyectado en el `pywebview` y requerido en toda petición `/api/v1/*` (`Header: X-Session-Token`) y `/ws/events?token=...`.
* Al cerrar la ventana de `pywebview`, el proceso principal cancela limpiamente cualquier descarga o tarea activa (ejecutando la limpieza transaccional ADR-008) y detiene `uvicorn`.

#### Flujos de UI Obligatorios (`SPEC-FUNC §§3, 4, 5, 8`)

1. **Asistente de Primer Arranque (`OnboardingWizard`):**
   * **Barra superior persistente:** Selector de idioma (`ES` / `EN`, español por defecto) disponible desde la primera pantalla.
   * **Paso 1 — Diagnóstico de Hardware:** Muestra SO, GPU detectada, VRAM / Memoria unificada, backend asignado y avisos accionables si existen (ej. driver NVIDIA antiguo o `/dev/kfd`).
   * **Paso 2 — Selección de Modo:** Tarjetas para **Ligero**, **Normal** y **Estudio**. Los modos fuera de capacidad del hardware aparecen **deshabilitados** con explicación contextual exacta de la memoria requerida vs. detectada.
   * **Paso 3 — Selección de Tareas:** Checkboxes para **Acapella**, **Instrumental** y **Stems** (permite marcar 1, 2 o las 3). Calcula en vivo los assets a descargar (deduplicados) y el espacio exacto requerido.
   * **Paso 4 — Confirmación y Descarga:** Muestra lista de componentes, tamaño exacto y espacio libre en disco; botón *Confirmar e Instalar*, barra de progreso en tiempo real y botón *Cancelar* (0 residuos).
2. **Vista Principal de Trabajo (`MainWorkspace`):**
   * **Cabecera:** Indicador visible del **Modo Activo** (ej. `Modo Normal`), acceso directo al **Gestor de Modos y Almacenamiento**, selector de **Carpeta de Resultados** y selector de **Idioma (`ES`/`EN`)**.
   * **Zona de Carga y Reproductor Original:** Área *Drag & Drop* + botón selector de archivos nativo (`pywebview` dialog, filtro `WAV`/`FLAC`/`MP3`). Al cargar, muestra la forma de onda y controles completos.
   * **Botón Principal de Acción (*"Extraer"* / *"Extract"*):** Abre el diálogo modal `TaskDialog` con las 3 tareas; **solo están habilitadas las tareas cuyos modelos estén instalados para el modo activo**. Las no instaladas muestran ayuda contextual y enlace directo al gestor de modelos.
   * **Progreso y Cancelación:** Durante la inferencia muestra porcentaje, etapa actual y botón *Cancelar* inmediato.
   * **Reproductor de Resultados:** Muestra exclusivamente el resultado de la **última tarea ejecutada** (1 pista para Acapella/Instrumental; 4 o 6 pistas sincronizadas con Solo/Mute para Stems) y enlace para abrir la carpeta destino en el explorador del SO. Al cargar un nuevo audio original o lanzar una nueva tarea, el resultado anterior desaparece de la UI.
3. **Menú de Gestión de Modos y Assets (`ModeManagerModal`):**
   * Muestra modo activo, tabla de assets instalados con tamaño individual, espacio total por modo y **espacio total usado por la app**.
   * Permite añadir tareas faltantes, cambiar de modo con opción explícita **Conservar modo anterior** vs. **Eliminar modo anterior para liberar espacio**, y borrar assets individuales mostrando el espacio a liberar.

#### Contrato de API REST y WebSocket (`/api/v1/*`)

| Método y Ruta | Descripción | Payload / Respuesta Clave |
| :--- | :--- | :--- |
| `GET /api/v1/system/hardware` | Devuelve `HardwareProfile` detectado + modos habilitados/deshabilitados con razón i18n. | `{ os_name, selected_gpu, recommended_backend, allowed_modes, mode_restrictions, warnings }` |
| `GET /api/v1/system/config` | Lee `config.json` actual. | `{ language, onboarding_completed, active_mode, installed_modes, output_dir, ... }` |
| `PATCH /api/v1/system/config` | Actualiza idioma (`es`/`en`), `output_dir` o preferencias (escritura atómica). | `{ language?, output_dir? }` → `200 OK` |
| `POST /api/v1/system/select-folder` | Abre diálogo nativo del SO vía `pywebview` para elegir `output_dir`. | `{ path: string \| null }` |
| `POST /api/v1/system/open-folder` | Abre en el explorador del SO la carpeta de resultados indicada. | `{ path: string }` → `204 No Content` |
| `GET /api/v1/models/catalog` | Catálogo completo por modo × tarea con estado (`installed` / `missing`), tamaños y memoria. | `{ manifest_version, modes, models, storage_summary }` |
| `POST /api/v1/models/plan` | Calcula descarga incremental y espacio necesario para `(mode, tasks)` antes de confirmar. | Req: `{ mode, tasks }` → `{ assets_to_download, total_bytes, disk_free_bytes, sufficient_space }` |
| `POST /api/v1/models/download` | Inicia descarga transaccional de los assets seleccionados. | Req: `{ mode, tasks, keep_previous_modes }` → `{ download_id }` |
| `POST /api/v1/models/download/{id}/cancel` | Cancela descarga en curso y borra todos los `*.part`. | `200 OK` `{ status: "cancelled" }` |
| `DELETE /api/v1/models/{model_id}` | Elimina un asset descargado del disco. | `200 OK` `{ freed_bytes, storage_summary }` |
| `POST /api/v1/audio/load` | Valida y carga un archivo original (`WAV`/`FLAC`/`MP3`), extrae metadatos y calcula picos. | Req: `{ file_path }` → `{ audio_id, filename, duration_sec, sample_rate, channels, peaks }` |
| `GET /api/v1/audio/{audio_id}/stream` | Sirve el archivo de audio original o de resultado con soporte `Range` (HTTP 206). | Stream binario `audio/wav`, `audio/flac`, `audio/mpeg` |
| `GET /api/v1/audio/{audio_id}/peaks` | Devuelve el vector compacto de picos `(min, max)` precalculado en `soundfile`. | `{ sample_rate, duration_sec, points: number[] }` |
| `POST /api/v1/jobs` | Lanza tarea (`acapella` \| `instrumental` \| `stems`) sobre `audio_id` en el modo activo. | Req: `{ audio_id, task }` → `{ job_id, status: "running" }` |
| `GET /api/v1/jobs/{job_id}` | Consulta estado actual o resultado final del trabajo. | `{ job_id, status, progress, stage, output_dir?, tracks?: [{ stem, audio_id, file_path, peaks }] }` |
| `POST /api/v1/jobs/{job_id}/cancel` | Termina el subproceso hijo y elimina `.tmp_<job_id>/` (0 residuos). | `200 OK` `{ status: "cancelled" }` |
| `WS /ws/events?token=...` | Canal unidireccional de eventos en tiempo real al frontend. | Eventos: `download.progress`, `download.completed`, `download.cancelled`, `download.error`, `job.progress`, `job.completed`, `job.cancelled`, `job.error` |

#### Internacionalización (`frontend/src/i18n/`)

* Archivos externos JSON planos/jerárquicos: `es.json` (por defecto) y `en.json`.
* Convención de claves por dominio: `common.*`, `onboarding.*`, `workspace.*`, `tasks.*`, `player.*`, `modes.*`, `errors.*`.
* El cambio de idioma actualiza el DOM inmediatamente sin recargar la app y persiste vía `PATCH /api/v1/system/config`.

---

### 2.4. Módulo 4: Reproductor de Audio

**Responsabilidad:** Decodificar y validar `WAV`, `FLAC` y `MP3`, renderizar formas de onda instantáneas y reproducir tanto pista única como hasta 6 pistas *Stems* perfectamente sincronizadas con controles *Solo/Mute* y pausa mutua (ADR-002, `SPEC-FUNC §5`).

#### Backend de Audio (`src/kaudio/audio_io/audio.py`)

* **Decodificación y validación:** Usa **`soundfile` / `libsndfile`** (BSD-3-Clause (`soundfile`) / LGPL-2.1 (`libsndfile`)) para abrir `WAV`, `FLAC` y `MP3` (y formatos adicionales soportados nativamente por `libsndfile` como `OGG`/`AIFF`). Rechaza archivos corruptos, truncados o no soportados con `ERR_AUDIO_UNSUPPORTED_OR_CORRUPT`.
* **Pre-cálculo de picos (*Waveform Peaks*):** Lee bloques con `soundfile`, mezcla a mono para visualización y calcula un vector compacto de `2.000` a `4.000` pares `(min, max)` normalizados en `[-1.0, 1.0]` (~16–32 KB en JSON), evitando decodificar el archivo completo en el frontend solo para pintar la onda.
* **Normalización interna para inferencia:** Convierte bajo demanda el archivo cargado a `float32` estéreo a `44.1 kHz` (remuestreando con `scipy.signal.resample_poly` si la entrada tiene otra frecuencia, ej. 48 kHz o 96 kHz).

#### Frontend de Audio (`frontend/src/audio/`)

* **Visualización (`WaveformView`):** Usa exclusivamente **`wavesurfer.js` core (BSD-3-Clause)** inicializado con los `peaks` precalculados por el backend (prohibido usar `wavesurfer-multitrack` comercial). Soporta clic en cualquier punto de la onda para *seek* exacto y cursor sincronizado a 60 fps (`requestAnimationFrame`).
* **Motor multipista (`MultiTrackPlayer`):**
  * Un único `AudioContext` compartido y un `GainNode` dedicado por cada pista (`stem`) + un `GainNode` maestro de volumen.
  * Al pulsar *Play* o hacer *click-to-seek(offset)*, crea los `AudioBufferSourceNode` de todas las pistas y los arranca simultáneamente en `ctx.currentTime + 0.02` con el mismo `offset`, logrando sincronización exacta a nivel de muestra (cero deriva).
  * **Lógica determinista de `Solo` y `Mute`:**
    * Si una o más pistas tienen `Solo = true`, suenan únicamente las pistas con `Solo = true` (salvo que también estén explícitamente en `Mute`).
    * Si ninguna pista tiene `Solo = true`, suenan todas las pistas con `Mute = false`.
    * Los cambios de `Solo`/`Mute` aplican rampa suave de `5 ms` (`gain.setTargetAtTime`) para evitar clics audibles.
* **Exclusividad mutua (`AudioTransportCoordinator`):**
  * Coordina las dos instancias independientes (`originalPlayer` y `resultPlayer`).
  * Invocar `play()` en `originalPlayer` pausa inmediatamente `resultPlayer`, y viceversa. Nunca suenan ambos a la vez (`SPEC-FUNC §5.3`).
* **Sustitución y gestión de memoria:**
  * Al cargar una nueva canción original o al iniciarse/completarse una nueva tarea, el coordinador detiene la reproducción, destruye los `AudioBufferSourceNode` previos, libera las referencias a los `AudioBuffer` anteriores (evitando retener ~300 MB de 6 stems en RAM) y limpia la vista de resultados.

---

## 3. Matriz Completa de Modos, Modelos y Límites Exactos de VRAM / Memoria Unificada

Referencia normativa: **ADR-005** (`SPEC-ADR v0.1.0`). Todos los modelos de v0.1 son **100 % licencia MIT** y **sin tokens (`gated: false`)**.

### 3.1. Catálogo Cerrado por Tarea × Modo (v0.1)

| Tarea | Modo Ligero (`light`) | Modo Normal (`normal`) | Modo Estudio (`studio`) |
| :--- | :--- | :--- | :--- |
| **Acapella** *(1 pista)* | `MDX23C InstVoc HQ` (~300 MB) | `Mel-Band RoFormer Vocals` (~450 MB) | `BS-RoFormer Viperx 1297` (~375 MB) |
| **Instrumental** *(1 pista)* | `MDX23C InstVoc HQ` *(compartido, 0 MB extra)* | `Mel-Band RoFormer Inst` (~450 MB) | `Ensemble BS-RoFormer + Mel-Band Inst` *(secuencial, ~825 MB máx., reutiliza checkpoints)* |
| **Stems** *(multipista)* | `HTDemucs v4` *(4 pistas: Vocals, Drums, Bass, Other; ~300 MB)* | `HTDemucs 6s` *(6 pistas: Vocals, Drums, Bass, Guitar, Piano, Other; ~300 MB)* | `BS-RoFormer-SW` *(6 pistas: Vocals, Drums, Bass, Guitar, Piano, Other; ~450 MB)* |

### 3.2. Umbrales Exactos por Modo

| Modo (`id`) | Win/Linux VRAM Mín. | Win/Linux VRAM Rec. | Win/Linux RAM Sistema (Mín. / Rec.) | macOS Apple Silicon Mem. Unificada Mín. | macOS Apple Silicon Mem. Unificada Rec. | Espacio Total (3 tareas) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`light`** | **0 GB** *(CPU/iGPU)* | **≥ 4 GB** | 8 GB / 16 GB | **8 GB** | **16 GB** | ~600 MB |
| **`normal`** | **6 GB** *(GPU dedicada)* | **8 – 10 GB** | 8 GB / 16 GB | **16 GB** | **16 – 24 GB** | ~1.200 MB |
| **`studio`** | **8 GB** *(chunking en 6s)* | **≥ 12 GB** | 16 GB / 32 GB | **24 GB** | **≥ 32 GB** | ~1.275 MB |

### 3.3. Umbrales Exactos por Modelo Individual

| `model_id` | Tamaño aprox. | Formato / Motor Principal | Win/Linux VRAM Mín. / Rec. | Win/Linux RAM Mín. | macOS Mem. Unif. Mín. / Rec. |
| :--- | :---: | :--- | :---: | :---: | :---: |
| `mdx23c_instvoc_hq` | ~300 MB | ONNX / PyTorch / MLX | 0 GB (CPU) · 2 GB (GPU) / 4–8 GB | 8 GB | 8 GB / 16 GB |
| `htdemucs_v4` | ~300 MB | PyTorch / ONNX / `demucs-mlx` | 0 GB (CPU) · 3 GB (GPU) / 4–6 GB | 8 GB | 8 GB / 16 GB |
| `htdemucs_6s` | ~300 MB | PyTorch / ONNX / `demucs-mlx` | 4 GB (CPU ok) / 6 GB | 8 GB | 8 GB (16 GB en Normal) / 16 GB |
| `mel_band_roformer_vocals` | ~450 MB | PyTorch (FP16) / ONNX / MLX | 6 GB / 8–10 GB | 8 GB | 16 GB / 16–24 GB |
| `mel_band_roformer_inst` | ~450 MB | PyTorch (FP16) / ONNX / MLX | 6 GB / 8–10 GB | 8 GB | 16 GB / 16–24 GB |
| `bs_roformer_viperx_1297` | ~375 MB | PyTorch (FP16) / MLX | 6 GB (8 GB Studio) / 10–12 GB | 16 GB | 16 GB (24 GB Studio) / 24–32 GB |
| `bs_roformer_sw_6s` | ~450 MB | PyTorch (FP16) / MLX | 8 GB (chunking) / ≥ 12 GB | 16 GB | 24 GB / 32 GB |

### 3.4. Reglas Deterministas de Habilitación / Restricción en UI

1. **Windows (`cuda`, `xpu`, `rocm`, `directml`, `cpu`) y Linux (`cuda`, `rocm`, `xpu`, `cpu`):**
   * `cpu` o VRAM `< 6 GB`: solo `light` habilitado (`normal` y `studio` bloqueados con explicación).
   * VRAM `6.0 – 7.9 GB`: `light` + `normal` (`normal` recomendado); `studio` bloqueado.
   * VRAM `8.0 – 11.9 GB` (`cuda`/`xpu`/`rocm`): todos habilitados (`normal` recomendado; `studio` con nota de *chunking* automático).
   * VRAM `≥ 12.0 GB` (`cuda`/`xpu`/`rocm`): todos habilitados (`studio` recomendado).
   * **`directml` (Windows AMD/DX12):** `light` siempre habilitado; `normal` habilitado si VRAM ≥ 6 GB; **`studio` siempre deshabilitado en DirectML** (explicación contextual: requiere CUDA/XPU/ROCm nativo ≥ 8 GB).
   * **Linux AMD sin acceso a `/dev/kfd`:** degrada a `cpu` → solo `light` habilitado + comando `sudo usermod -aG render,video $USER`.
2. **macOS:**
   * **Apple Silicon (`arm64`, macOS ≥ 14, backend `macos` / MLX):** 8 GB → solo `light`; 16 GB → `light` + `normal` (`normal` rec.); 24 GB → todos (`studio` con *chunking*); ≥ 32 GB → todos (`studio` rec.).
   * **Intel (`x86_64`) o macOS `< 14`:** backend `cpu` → solo `light` habilitado.

---

## 4. Esquemas de Configuración y Catálogo (ADR-007)

### 4.1. Rutas Estándar por Sistema Operativo (`platformdirs`)

| Recurso | Windows | Linux | macOS |
| :--- | :--- | :--- | :--- |
| **Configuración (`config.json`)** | `%APPDATA%\kAudioStudio\config.json` | `~/.config/kaudio-studio/config.json` | `~/Library/Application Support/kAudioStudio/config.json` |
| **Datos gestionados (`.venv` + `models/`)** | `%LOCALAPPDATA%\kAudioStudio\` | `~/.local/share/kaudio-studio/` | `~/Library/Application Support/kAudioStudio/` |
| **Carpeta de resultados por defecto (`output_dir`)** | `%USERPROFILE%\Music\kAudio Studio` | `~/Music/kAudio Studio` | `~/Music/kAudio Studio` |

### 4.2. Esquema Completo de `config.json`

```json
{
  "schema_version": "0.1.0",
  "language": "es",
  "onboarding_completed": true,
  "active_backend": "cuda",
  "active_mode": "normal",
  "installed_modes": ["light", "normal"],
  "output_dir": "C:\\Users\\usuario\\Music\\kAudio Studio",
  "ui_preferences": {
    "volume": 0.9,
    "window_width": 1280,
    "window_height": 820
  }
}
```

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
      "format": "onnx_or_ckpt",
      "sample_rate": 44100,
      "stems": ["vocals", "instrumental"],
      "engines": ["onnxruntime", "pytorch", "mlx", "openvino"],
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
          "repo_id": "public-mirror/kaudio-mdx23c",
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
      "engines": ["pytorch", "mlx", "onnxruntime", "openvino"],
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
          "repo_id": "public-mirror/kaudio-demucs",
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
      "engines": ["pytorch", "mlx", "onnxruntime", "openvino"],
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
          "repo_id": "public-mirror/kaudio-demucs",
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
      "engines": ["pytorch", "mlx", "onnxruntime"],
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
          "repo_id": "public-mirror/kaudio-roformer",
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
      "engines": ["pytorch", "mlx", "onnxruntime"],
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
          "repo_id": "public-mirror/kaudio-roformer",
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
      "engines": ["pytorch", "mlx"],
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
          "repo_id": "public-mirror/kaudio-roformer",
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
      "engines": ["pytorch", "mlx"],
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
          "repo_id": "public-mirror/kaudio-roformer",
          "filename": "bs_roformer_sw_6s.ckpt"
        }
      ]
    }
  ]
}
```

> **Nota para Fase 1 (F1.1/F1.2):** Durante la implementación de Fase 1 (antes de liberar v0.1.0 en Fase 2), cada entrada de `models_manifest.json` fijará los `repo_id`, `filename`, `size_bytes` y `sha256` exactos verificados contra los repositorios públicos oficiales sin token.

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
| **Driver NVIDIA antiguo (< 550)** | `WARN_NVIDIA_DRIVER_OUTDATED` | `200` *(warning)* | `detect_hardware.py` detecta driver `< 550`. | Muestra enlace/instrucción de actualización NVIDIA y ofrece degradar a `directml` (Win) o `cpu`. |
| **Linux AMD sin permisos `/dev/kfd`** | `WARN_LINUX_KFD_PERMISSIONS` | `200` *(warning)* | `os.access("/dev/kfd", R_OK\|W_OK) == False`. | Degrada a `cpu` (habilita `light`) y muestra comando `sudo usermod -aG render,video $USER`. |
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
# 1. Instalar dependencias Python + backend local (sustituir <backend> por cuda|rocm|xpu|directml|macos|cpu)
uv sync --extra <backend> --dev

# 2. Instalar dependencias del frontend
npm --prefix frontend install
```

### 6.3. Ejecución en Caliente (*Hot-Reload*) sin Reempaquetar

Para iterar código Python y TypeScript en subsegundos sin reconstruir el paquete:

```bash
# Terminal 1 — Backend FastAPI con recarga en caliente
uv run uvicorn kaudio.api.server:app --reload --host 127.0.0.1 --port 8765

# Terminal 2 — Frontend Vite con HMR (proxy automático a :8765)
npm --prefix frontend run dev

# Terminal 3 (opcional) — Abrir ventana nativa pywebview apuntando a Vite HMR con DevTools
KAUDIO_DEV_URL=http://127.0.0.1:5173 uv run python -m kaudio.app
```

### 6.4. Script de Build y Despliegue Local (`scripts/build_local.py`)

Para compilar y desplegar una versión empaquetada localmente tras cualquier modificación **sin tener que ejecutar la pipeline de GitHub Actions**, el repositorio incluye un único script multiplataforma:

```bash
# Compila frontend/dist + empaqueta el Thin Bootstrapper para el SO actual en dist/
uv run python scripts/build_local.py

# Opciones soportadas:
#   --skip-frontend   Omite npm run build si no hubo cambios en frontend/
#   --install-local   Despliega el nuevo build en el directorio local de instalación del usuario
```

**Garantía de preservación de modelos y motores en redespliegues locales (ADR-009):**
* Tanto el modo desarrollo como `scripts/build_local.py --install-local` **preservan intactos**:
  1. Todos los **modelos descargados** en el directorio gestionado de `platformdirs` (`models/`).
  2. El archivo de preferencias del usuario (`config.json`).
  3. El entorno aislado **`.venv` y la caché global de `uv`** con los motores de inferencia (`PyTorch`, `ONNX Runtime`, `MLX`, `OpenVINO`).
* Cuando **`uv.lock` no ha cambiado**, el bootstrapper detecta que el hash `.venv/.kaudio_lock_hash` coincide y **omite por completo `uv sync`**: reconstruir y redesplegar una modificación de código Python o frontend tarda solo unos segundos y **nunca vuelve a descargar modelos ni motores**.

---

## 7. Estrategia de CI/CD en GitHub Actions y Licencias Open Source

### 7.1. Pipelines en `.github/workflows/`

1. **`ci.yml` (en cada `push` y `pull_request`, runners gratuitos sin GPU):**
   * `ruff check .` y `ruff format --check .` (linting y formato).
   * `mypy src/ launcher/` (tipado estático estricto).
   * `uv lock --check` (verifica que el lockfile multi-backend no tiene conflictos).
   * `python .agents/hooks/check_versions.py` (verifica trazabilidad y frontmatter YAML).
   * `pytest tests/` (tests unitarios de `detect_hardware.py`, `InferenceRouter`, validación de esquema `models_manifest.json`, cancelación transaccional `.tmp_*`/`*.part`, `AudioService` y API FastAPI).
   * `npm --prefix frontend ci && npm --prefix frontend run build` (verifica compilación TypeScript y bundle Vite).

2. **`release.yml` (al publicar un tag `v*.*.*`):**
   * Ejecuta en matriz paralela sobre runners gratuitos:
     * `windows-latest` → `kAudioStudio-x64-windows.zip` / instalador ligero.
     * `ubuntu-latest` → `kAudioStudio-x86_64-linux.AppImage` + `.tar.gz`.
     * `macos-15` (`arm64`) → `kAudioStudio-arm64-macos.dmg`.
   * **Paridad Local ↔ CI (ADR-009):** Cada job de la matriz invoca exactamente **`uv run python scripts/build_local.py`** (mismo script usado en desarrollo local), eliminando divergencias entre lo que prueba el desarrollador y lo que se publica en producción.
   * **Puerta de tamaño:** Verifica que cada artefacto del *Thin Bootstrapper* sea estrictamente **`< 80 MB`** (muy por debajo del límite de 2 GiB de GitHub Releases).
   * **Integridad y publicación:** Genera **`SHA256SUMS.txt`** de todos los artefactos y publica automáticamente el release en GitHub Releases.

### 7.2. Matriz de Cumplimiento de Licencias 100 % Open Source (v0.1)

Ningún componente de v0.1 utiliza licencias comerciales, GPL copyleft fuerte ni runtimes propietarios (descartados explícitamente `TensorRT` y `wavesurfer-multitrack`):

| Componente | Rol | Licencia (OSI) |
| :--- | :--- | :--- |
| **FastAPI / Uvicorn / Pydantic / httpx** | Backend HTTP/WS y descargas | MIT / BSD-3-Clause |
| **`pywebview`** | Ventana de escritorio nativa | BSD-3-Clause |
| **Vite / TypeScript** | Build y lógica de frontend | MIT / Apache-2.0 |
| **`wavesurfer.js` (core)** | Renderizado de forma de onda | BSD-3-Clause |
| **`soundfile` (`libsndfile`) / NumPy / SciPy** | Decodificación, picos y salida `WAV` PCM | BSD-3-Clause (`soundfile`, NumPy, SciPy) / LGPL-2.1 (`libsndfile`) |
| **`audio-separator` (`python-audio-separator`)** | Orquestación de arquitecturas MDX23C / RoFormer / Demucs | MIT |
| **`uv` + `python-build-standalone`** | Provisionamiento de entorno Python | MIT / Apache-2.0 / PSF |
| **PyTorch / `torchaudio`** | Motor de inferencia GPU/CPU | BSD-3-Clause |
| **ONNX Runtime** (`gpu`/`directml`/`openvino`/`cpu`) | Motor de inferencia portable | MIT |
| **Apple MLX** (`mlx`, `mlx-audio-separator`, `demucs-mlx`) | Motor de inferencia macOS Apple Silicon | MIT |
| **OpenVINO** | Acelerador CPU / Intel GPU | Apache-2.0 |
| **Modelos v0.1** (`MDX23C`, `HTDemucs`, `Mel-Band`, `BS-RoFormer`) | Pesos de separación (sin tokens) | MIT |
