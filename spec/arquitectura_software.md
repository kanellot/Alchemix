---
doc_id: SPEC-ARCH
version: "0.1.4"
spec_series: "0.1"
implements_functional: "0.1.2"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2027-01-02"
---

# Arquitectura de Software y Stack Tecnológico — Alchemix (v0.1.4)

> **Propósito del documento:** Ofrecer una vista arquitectónica consolidada, visual y de extremo a extremo de **Alchemix v0.1.x**: capas del sistema, responsabilidad única de cada paquete del backend Python (`src/alchemix/`), pipeline de gráficos UI (`ui_graphics/` + `scripts/bake_ui_assets.py` en modo `vector_svg_and_webgl`), ciclo de vida de memoria **Zero-Idle** en VRAM/RAM e inventario completo del stack tecnológico open source.
>
> **Documentos normativos relacionados:**
> * [especificacion_funcional.md](./especificacion_funcional.md) (`SPEC-FUNC v0.1.2`)
> * [especificacion_tecnica.md](./especificacion_tecnica.md) (`SPEC-TECH v0.1.11`)
> * [ADRs.md](./ADRs.md) (`SPEC-ADR v0.1.4`, ADR-001 a ADR-011)
> * [FASES_DEL_PROYECTO.md](./FASES_DEL_PROYECTO.md) (`SPEC-PHASES v0.1.3`)
> * [ui_design_reference.md](../docs/developers/ui_design_reference.md) (`DOC-DEV-UI v0.1.7`)

---

## 1. Visión Arquitectónica General

**Alchemix** se estructura como una **aplicación de escritorio híbrida 100 % local** dividida en cuatro capas desacopladas (más un plano de *build-time* para exportación de iconos SVG y verificación de integridad de gráficos UI) que separan estrictamente presentación/reproducción, control/servicios y cómputo de IA aislado:

1. **Capa de Presentación y Reproducción (Ventana Nativa + Frontend Vectorial / WebGL *Event-Driven*):** Ventana nativa *frameless* del sistema operativo (`pywebview` sobre WebView2 / WKWebView / WebKit2GTK, con el subpaquete `desktop/`: `window_bounds.py`, `window_lifecycle.py` y `app_icon.py`) que ejecuta un bundle estático ligero (**Vite + TypeScript**) con el tema visual oficial estilo RPG de finales de los 90 renderizado mediante **SVG vectorial nativo + piedra tallada WebGL 3-Pass *event-driven*** (sin bucle `requestAnimationFrame`, **0 % GPU en reposo**, **0 *tiling*** y fallback automático a CSS, `ADR-011`), 11 iconos SVG exportados en `frontend/public/assets/ui/icons/`, fuentes locales OFL (`Uncial Antiqua` y `Almendra`), el motor de reproducción multipista sincronizado (**Web Audio API** + **`wavesurfer.js` core** con detención automática global `stopAll()` ante cambios de pantalla o acciones) y localización trilingüe (**`CAT | ES | EN`**, Español por defecto).
2. **Capa de Transporte Local (FastAPI REST + WebSocket):** Servidor local enlazado exclusivamente a `127.0.0.1` en puerto efímero y protegido con token de sesión criptográfico por arranque (`X-Session-Token`).
3. **Capa de Dominio y Servicios Python (`src/alchemix/`):** Paquetes modulares con responsabilidad única para configuración, gestión de trabajos, logs de diagnóstico rotativos, tuning de CPU, catálogo/descarga de modelos por modo atómico, E/S de audio (`soundfile`) y enrutamiento de motores.
4. **Capa de Inferencia Efímera (Subproceso Aislado — Política Zero-Idle VRAM):** Cada ejecución de separación (**Acapella**, **Instrumental** o **Stems**) arranca un subproceso hijo independiente (`multiprocessing` con contexto `spawn`) que carga el modelo desde caché local, procesa el audio en `.tmp_<job_id>/` y termina al concluir o cancelar, devolviendo el **100 % de la VRAM y RAM** al sistema operativo.

```mermaid
flowchart LR
    subgraph BuildTime["0. Build-Time Pipeline (vector_svg_and_webgl · ADR-011)"]
        direction TB
        UIGFX["ui_graphics/<br/>Shaders WebGL 3-Pass + SVG generators"]
        BAKE["scripts/bake_ui_assets.py (100 % stdlib)<br/>Exporta 11 iconos SVG + bake_manifest.json (--check < 0.1 s)"]
    end

    subgraph Launcher["0b. Proceso 0 — Thin Bootstrapper (launcher/ · fast-path + log único)"]
        direction TB
        LCH["entrypoint.py + bootstrap.py<br/>Hash uv.lock · máx. 1 reintento reactivo · ALCHEMIX_LOG_PATH"]
    end

    subgraph Desktop["1. Ventana Nativa Frameless (pywebview · desktop/: window_bounds · window_lifecycle · app_icon)"]
        direction TB
        UI["Frontend Web (Vite + TS + i18n CAT/ES/EN)<br/>SVG nativo + WebGL 3-Pass event-driven · 0 % GPU en reposo"]
        AUDIO_FE["Motor de Reproducción Web<br/>(Web Audio API + wavesurfer.js core)<br/>Solo / Mute · Pausa Mutua · stopAll() global"]
    end

    subgraph Backend["2. Backend Local Python (FastAPI · 127.0.0.1:<efímero>)"]
        direction TB
        API["api/<br/>REST /api/v1/* + WS /ws/events<br/>+ Auth X-Session-Token"]
        subgraph Modules["3. Módulos Python (src/alchemix/)"]
            direction TB
            PLAT["platform/ (100 % stdlib)<br/>HardwareProfile + logging_base"]
            CORE["core/<br/>Config · Jobs · Errors · Claves i18n"]
            AUDIO_IO["audio_io/<br/>Validación · Picos · WAV PCM_24<br/>(NO reproduce audio)"]
            INST["installer/<br/>Manifest · Descargas · Modos atómicos"]
            ENG["engines/<br/>InferenceRouter + PyTorchBackend único v0.1"]
            TASKS["tasks/<br/>Acapella · Instrumental · Stems"]
        end
    end

    subgraph Ephemeral["4. Subproceso Efímero de Inferencia (spawn · Zero-Idle VRAM)"]
        direction TB
        LOAD["Carga bajo demanda desde caché SSD<br/>(0 modelos en VRAM en estado idle)"]
        RUN["Ejecución PyTorchBackend (audio-separator):<br/>cuda | rocm | xpu | macos (MPS) | cpu · .ckpt/.th"]
        TMP["Escritura transaccional .tmp_<job_id>/ → WAV PCM_24"]
        EXIT["Fin / Cancelación → Exit proceso<br/>100 % VRAM y RAM liberadas por el SO"]
    end

    UIGFX --> BAKE
    BAKE -.->|"frontend/public/assets/ui/"| UI
    LCH -->|"launcher → alchemix.platform (stdlib)"| PLAT
    LCH -->|"ALCHEMIX_LOG_PATH / ALCHEMIX_HARDWARE_PROFILE"| API
    UI <-->|"HTTP REST + WS + Token"| API
    AUDIO_FE <-->|"Streaming HTTP 206 + Peaks JSON"| API
    API --> CORE
    API --> AUDIO_IO
    API --> INST
    CORE -->|"spawn / terminate / IPC"| Ephemeral
    TASKS -.->|"Pipelines invocados en el hijo"| RUN
    ENG -.->|"Backends invocados en el hijo"| RUN
    LOAD --> RUN --> TMP --> EXIT
    TMP -->|"os.replace atómico"| DISK["Carpeta Destino Usuario<br/>(<cancion>_<tarea>[_N]/)"]
```

---

## 2. Arquitectura Modular del Backend Python (`src/alchemix/`)

El backend está organizado por responsabilidad única para mantener un acoplamiento mínimo, facilitar pruebas unitarias sin GPU y permitir auditoría clara por módulo.

> **Principio arquitectónico clave — Python NO reproduce audio:**
> El backend Python **no** abre dispositivos de salida de audio ni mezcla pistas en tiempo real. Toda la reproducción (pista original, pista resultado o hasta 6 *stems* sincronizados a nivel de muestra con controles **Solo/Mute**, **pausa mutua** y **detención automática global `stopAll()`** ante cualquier cambio de pantalla o acción) y el renderizado de la forma de onda residen exclusivamente en el **Frontend Web** mediante **Web Audio API** (`AudioContext` + `GainNode` por pista) y **`wavesurfer.js` core** (ADR-002).

| Paquete / Dominio (`src/alchemix/`) | Responsabilidad Única | Componentes Clave y Correspondencia |
| :--- | :--- | :--- |
| **`platform/`** | **Base compartida estrictamente 100 % stdlib** (sin imports de terceros ni del resto de `alchemix`), importada en dirección única por `launcher/` y `src/alchemix/core/`. Protegida triplemente (`build_local.py --check-stdlib-boundary`, `.github/workflows/release.yml` y test guardián AST) para preservar `< 80 MB` en el *Thin Bootstrapper*. | `hardware.py` (sondeo OS/GPU/VRAM/RAM/drivers y serialización JSON de `HardwareProfile`) y `logging_base.py` (redacción de secretos, rotación `MAX_LOG_FILES = 5` y handlers stdlib de archivo único de log de sesión). `src/alchemix/` nunca importa de `launcher/`. |
| **`core/`** | Orquestación central de la aplicación, ciclo de vida de trabajos, persistencia de configuración, tuning de CPU, logs de diagnóstico, resolución del backend efectivo y errores de dominio. | `config.py` (`ConfigManager` en `platformdirs` con escritura atómica), `jobs.py` (`JobManager`: subproceso `spawn`, `.tmp_<job_id>/`, cancelación en ≤ 2 s, nomenclatura anti-colisión `_1`, `_2`…), `cpu_tuning.py` (EcoQoS / afinidad P-core e hilos dinámicos), `logging_utils.py` (`DiagnosticLogManager` y `resolve_session_log_path` sobre `platform.logging_base`; valida y reutiliza `ALCHEMIX_LOG_PATH` en modo `append` para un único archivo de sesión `Proceso 0 → 1 → 2` sin podar dos veces), `runtime_backend.py` (backend efectivo `override > config > detected > fallback`; lee `ALCHEMIX_HARDWARE_PROFILE` o invoca `alchemix.platform.hardware`), limpieza de huérfanos al arrancar y `errors.py` (jerarquía tipada de errores, warnings `WARN_*` y claves `i18n_key`). |
| **`desktop/`** | Integración de ventana nativa *frameless*, iconos del sistema operativo y ciclo de vida de escritorio (`pywebview`). | `window_bounds.py` (límites *frameless* exactos, arrastre/resize Win32 y reconciliación `WindowSystemEventsWatcher`), `window_lifecycle.py` (`WindowLifecycleController`: eventos nativos, reconciliación con *debounce*/*settle* y cierre limpio con `timer_factory` y `on_close` inyectables) y `app_icon.py` (resolución de `assets/alchemix.{ico,icns,png}`, `AppUserModelID`, `HICON` en Windows, Dock en macOS y `build_webview_start_kwargs`). |
| **`audio_io/`** | **Únicamente E/S de archivos de audio en disco** (sin reproducción). | `audio.py` (`AudioService` sobre `soundfile` / `libsndfile` + `numpy` + `scipy`): valida y decodifica archivos de entrada (`WAV`, `FLAC`, `MP3`), extrae metadatos, normaliza a `float32` 44.1 kHz estéreo para inferencia, precalcula el vector compacto de picos `(min, max)` (~2.000–4.000 puntos en JSON) para `wavesurfer.js`, y escribe los resultados finales en formato **`WAV` PCM_24** (ADR-006). |
| **`installer/`** | Gestión del catálogo de modelos, descargas transaccionales y administración atómica de modos en disco (coordinado con `launcher/`). | `manifest.py` (validación de `manifests/models_manifest.json`), `downloader.py` (descargador resiliente `*.part`, `>= 1.5×` espacio libre, SHA-256 en streaming, `Range` fallback) y `manager.py` (instalación directa `install_mode(mode_id)`, activación, reparación de modos incompletos y borrado atómico por modo). Complementa el bootstrapper optimista y lanzador congelado de `launcher/` (`bootstrap.py`, `entrypoint.py`), que consumen `alchemix.platform`, ejecutan *fast-path* por hash de `uv.lock` (omitiendo *smoke test* en arranques normales), propagan `ALCHEMIX_LOG_PATH` y `ALCHEMIX_HARDWARE_PROFILE`, y aplican recuperación reactiva de **máx. 1 reintento** ante fallo temprano de arranque. |
| **`engines/`** | Abstracción de inferencia y único backend activo de v0.1 (**`PyTorchBackend`** con formato **`.ckpt`/`.th`**). | `base.py` (Protocolo `InferenceBackend`), `router.py` (`InferenceRouter`: selección por backend efectivo `override > config > detected > fallback`) y `pytorch_backend.py` (`cuda` `cu130`, `rocm` Linux / Win11 pendiente de wheels oficiales, `xpu`, `macos` `PyTorch MPS`, `cpu` solo `light`), apoyado en `python-audio-separator`. *(ONNX/DirectML, OpenVINO y Apple MLX quedan fuera de v0.1 como rutas futuras v0.2+.)* |
| **`tasks/`** | Pipelines de separación musical por tarea y modo activo. | `base.py` (`SeparationTask`), `acapella.py` (`MDX23C` / `Mel-Band Vocals` / `BS-RoFormer 1297`), `instrumental.py` (incluye **Ensemble secuencial** en Modo Estudio sin duplicar pico de VRAM) y `stems.py` (`HTDemucs v4` 4s / `HTDemucs 6s` / `BS-RoFormer-SW` 6s). |
| **`api/`** | Exposición HTTP/WebSocket local, seguridad de sesión y servicio del bundle estático. | `server.py` (FastAPI + `uvicorn`, middleware `X-Session-Token`), `routes_system.py`, `routes_models.py`, `routes_audio.py` (streaming HTTP 206 `Range`), `routes_jobs.py`, `ws.py` (`WS /ws/events`) y *thin entrypoint* de escritorio (`src/alchemix/app.py`, que conecta `FastAPI`, `core/logging_utils.py` y `desktop/`). |

> **Internacionalización (`i18n`):** Los catálogos de cadenas (`cat.json`, `es.json` por defecto y `en.json`) residen exclusivamente en **`frontend/src/i18n/`**. El backend emite únicamente códigos estandarizados (`error_code`, `i18n_key`, `stage`) definidos en `src/alchemix/core/errors.py`.

---

## 3. Ciclo de Vida de Memoria y Política Zero-Idle (ADR-010)

**Alchemix** aplica una política estricta **Zero-Idle** para la gestión de modelos de IA en GPU (VRAM / memoria unificada) y CPU (RAM):

* **Estado *idle* (reposo):** **0 modelos** permanecen cargados en VRAM ni en RAM. El usuario puede tener la aplicación abierta reproduciendo audio o gestionando archivos con impacto nulo sobre su GPU (**0 % GPU en reposo** gracias al renderizado WebGL 3-Pass *event-driven* sin `requestAnimationFrame`, ADR-011).
* **Carga bajo demanda:** Al iniciar una tarea de separación, `JobManager` lanza un **subproceso hijo aislado** (`spawn`). Solo dentro de ese subproceso se carga el checkpoint correspondiente desde la caché local en disco (operación de pocos segundos desde SSD).
* **Ensemble secuencial (Modo Estudio — Instrumental):** El subproceso carga primero `BS-RoFormer Viperx 1297`, infiere, ejecuta `unload()` + liberación de caché de GPU, y solo entonces carga `Mel-Band RoFormer Inst`, evitando duplicar el pico de VRAM.
* **Liberación garantizada al 100 %:** Tanto al completar con éxito como al cancelar (o ante un fallo), el subproceso hijo finaliza (`exit` / `terminate` / `kill`) y el **sistema operativo reclama el 100 % de la VRAM y RAM de forma instantánea**, eliminando cualquier fuga o fragmentación acumulada de PyTorch (CUDA/ROCm/XPU/MPS) al cambiar de tarea o modo.

```mermaid
sequenceDiagram
    autonumber
    actor User as Usuario
    participant FE as Frontend Web<br/>(pywebview + Web Audio API)
    participant API as Backend FastAPI<br/>(JobManager · Proceso Padre)
    participant Sub as Subproceso Efímero<br/>(multiprocessing spawn)
    participant GPU as VRAM / RAM + SSD Caché

    Note over API,GPU: Estado IDLE: 0 modelos en VRAM / 0 modelos en RAM

    User->>FE: Pulsa "✦ DALE VA" / "✦ FOT-LI" / "✦ JUST DO IT" (stopAll() detiene audio) y elige tarea
    FE->>API: POST /api/v1/jobs { audio_id, task }
    API->>API: Valida modelos (SHA-256), ausencia de otro job y espacio libre (>= 2x)
    API->>Sub: spawn() subproceso aislado + crea .tmp_<job_id>/
    Sub->>GPU: Carga modelo desde caché local SSD (unos segundos)
    Note over Sub,GPU: Modelo activo exclusivamente en el subproceso hijo

    loop Inferencia por chunks (o Ensemble secuencial en Estudio)
        Sub->>GPU: Ejecuta inferencia (PyTorchBackend: cuda/rocm/xpu/mps/cpu)
        Sub-->>API: Progreso IPC (0..100 %, stage)
        API-->>FE: WS job.progress (barra mármol rojo)
    end

    alt Tarea completada con éxito
        Sub->>Sub: Escribe WAV PCM_24 en .tmp_<job_id>/
        Sub->>GPU: unload() + limpieza de caché
        Sub-->>API: Señal de éxito y exit(0)
        Note over Sub,GPU: Subproceso terminado → SO libera 100 % VRAM y RAM al instante
        API->>API: os.replace(.tmp_<job_id>/ → <cancion>_<tarea>[_N]/)
        API-->>FE: WS job.completed + rutas y picos JSON
        FE->>User: Habilita reproductor de resultados (Web Audio API) y actualiza Carpeta de guardado
    else Usuario pulsa "Cancelar tarea"
        User->>FE: Pulsa "Cancelar tarea"
        FE->>API: POST /api/v1/jobs/{job_id}/cancel
        API->>Sub: terminate() (y kill() tras 2 s si persiste)
        Note over Sub,GPU: Subproceso destruido → SO libera 100 % VRAM y RAM al instante
        API->>API: Elimina recursivamente .tmp_<job_id>/ (0 residuos)
        API-->>FE: WS job.cancelled
    end

    Note over API,GPU: Retorno a estado IDLE: 0 modelos en VRAM / 0 modelos en RAM
```

---

## 4. Stack de Software Completo (Inventario Consolidado End-to-End)

Todos los componentes de **Alchemix v0.1** son **100 % Open Source** (licencias aprobadas por la OSI / SIL OFL para tipografías) y **sin tokens ni cuentas obligatorias** (`gated: false`).

| Componente | Capa / Rol | Plataforma | Licencia Open Source |
| :--- | :--- | :--- | :--- |
| **Runtime y Gestión de Paquetes** | | | |
| `Python 3.11–3.12` | Intérprete base del backend y del bootstrapper (`requires-python = ">=3.11,<3.13"`) | Windows, Linux, macOS | PSF-2.0 |
| `uv` (Astral) | Gestor de paquetes, lockfile (`uv.lock`) y provisión aislada de `.venv` con extras mutuamente excluyentes | Windows, Linux, macOS | MIT / Apache-2.0 |
| `python-build-standalone` | Distribución embebida de Python gestionada por `uv` sin contaminar el Python del sistema | Windows, Linux, macOS | PSF-2.0 / MIT |
| `platformdirs` | Resolución estándar de rutas de `config.json`, caché de modelos y `.venv` por SO | Windows, Linux, macOS | MIT |
| `httpx` | Cliente HTTP/2 asíncrono y streaming con soporte `Range` para descargas resilientes | Windows, Linux, macOS | BSD-3-Clause |
| `huggingface-hub` | Descarga pública de checkpoints (`gated: false`, sin tokens) desde repositorios abiertos | Windows, Linux, macOS | Apache-2.0 |
| **Backend API y Ventana Nativa** | | | |
| `FastAPI` | Servidor REST (`/api/v1/*`) y WebSocket (`/ws/events`) local en `127.0.0.1` | Windows, Linux, macOS | MIT |
| `uvicorn` | Servidor ASGI embebido para FastAPI (con `--reload` en modo desarrollo) | Windows, Linux, macOS | BSD-3-Clause |
| `pydantic` | Validación estricta de esquemas API, `config.json` y `models_manifest.json` | Windows, Linux, macOS | MIT |
| `pywebview` | Ventana nativa de escritorio sobre WebView del SO (WebView2 / WKWebView / WebKit2GTK) y diálogos nativos | Windows, Linux, macOS | BSD-3-Clause |
| **Frontend Web, Gráficos UI Precocinados y Motor de Audio** | | | |
| `Vite` | Bundler estático ligero y servidor HMR para desarrollo local | Windows, Linux, macOS | MIT |
| `TypeScript` | Lenguaje tipado estricto para UI, cliente API/WS, i18n (`cat`/`es`/`en`) y coordinador de audio | Windows, Linux, macOS | Apache-2.0 |
| `ui_graphics/` + `scripts/bake_ui_assets.py` | Pipeline `vector_svg_and_webgl` (100 % stdlib): exporta 11 iconos SVG y valida hash de `ui_graphics/` frente a `bake_manifest.json` (`< 0.1 s`, 0 GPU/navegador en CI); en runtime, SVG nativo + WebGL 3-Pass *event-driven* (**0 % GPU en reposo**, ADR-011) | Build-time (Dev + CI) | Licencia del proyecto (MIT) |
| `Uncial Antiqua` & `Almendra` (`.woff2` locales) | Tipografías del tema oficial Alchemix empaquetadas localmente (100 % offline) | Windows, Linux, macOS | SIL OFL 1.1 |
| `Web Audio API` | Motor nativo de reproducción multipista sincronizada (`AudioContext` + `GainNode` Solo/Mute + pausa mutua + `stopAll()` global) | Estándar Web (WebView2 / WKWebView / WebKit2GTK) | W3C (Estándar abierto) |
| `wavesurfer.js` (core) | Visualización interactiva de forma de onda sobre picos precalculados (sin plugin comercial `multitrack`) | Estándar Web (WebView del SO) | BSD-3-Clause |
| **Procesamiento de Audio E/S en Backend** | | | |
| `soundfile` (`libsndfile`) | Validación/decodificación de entrada (`WAV`/`FLAC`/`MP3`), cálculo de picos y escritura `WAV` PCM_24 | Windows, Linux, macOS | BSD-3-Clause (`soundfile`) / LGPL-2.1 (`libsndfile`) |
| `numpy` | Manipulación de buffers PCM `float32`, mezcla a mono para picos y promediado de Ensemble | Windows, Linux, macOS | BSD-3-Clause |
| `scipy` | Remuestreo polifásico (`resample_poly`) a 44.1 kHz y procesamiento espectral auxiliar (STFT/iSTFT) | Windows, Linux, macOS | BSD-3-Clause |
| **Motor de Inferencia Único (v0.1)** | | | |
| `PyTorch` (`cuda` `cu130` / `rocm` / `xpu` / `macos` MPS / `cpu`) | **Único** motor de inferencia activo en v0.1 para las 5 configuraciones de hardware (con gating `409 ERR_MODE_UNSUPPORTED_BY_BACKEND` y `cpu` limitado solo a `light`) | Windows (`cuda`/`rocm` Win11 pendiente de wheels oficiales/`xpu`/`cpu`), Linux (`cuda`/`rocm6.2`/`xpu`/`cpu`), macOS (`macos` MPS / `cpu`) | BSD-3-Clause |
| `python-audio-separator` | Biblioteca de integración/orquestación de arquitecturas MDX23C, RoFormer y Demucs (`.ckpt` / `.th`) | Windows, Linux, macOS | MIT |
| **Modelos de IA v0.1 por Tarea × Modo** | | | |
| `MDX23C InstVoc HQ` | Acapella (`light`) e Instrumental (`light`, compartido intramodo · ~300 MB · `.ckpt`) | Multiplataforma (`PyTorchBackend`) | MIT |
| `HTDemucs v4` | Stems 4 pistas (`light`: Vocals, Drums, Bass, Other · ~300 MB · `.th`) | Multiplataforma (`PyTorchBackend`) | MIT |
| `HTDemucs 6s` | Stems 6 pistas (`normal`: añade Guitar y Piano · ~300 MB · `.th`) | GPU ≥ 6 GB VRAM / macOS Silicon ≥ 16 GB (`PyTorchBackend`) | MIT |
| `Mel-Band RoFormer Vocals` | Acapella (`normal` · ~450 MB · `.ckpt`) | GPU ≥ 6 GB VRAM / macOS Silicon ≥ 16 GB (`PyTorchBackend`) | MIT |
| `Mel-Band RoFormer Inst` | Instrumental (`normal` y rama 2 del Ensemble `studio` · ~450 MB · `.ckpt`) | GPU ≥ 6 GB VRAM / macOS Silicon ≥ 16 GB (`PyTorchBackend`) | MIT |
| `BS-RoFormer Viperx 1297` | Acapella (`studio`) y rama 1 del Ensemble Instrumental (`studio` · ~375 MB · `.ckpt`) | GPU ≥ 8 GB VRAM / macOS Silicon ≥ 24 GB (`PyTorchBackend`) | MIT |
| `BS-RoFormer-SW` | Stems 6 pistas (`studio` · ~450 MB · `.ckpt`, con *chunking* en 8–11.9 GB) | GPU ≥ 8 GB VRAM / macOS Silicon ≥ 24 GB (`PyTorchBackend`) | MIT |
| **Calidad, Testing y CI/CD** | | | |
| `ruff` | Linter y formateador rápido de código Python | Windows, Linux, macOS (Dev + CI) | MIT |
| `mypy` | Verificación estática de tipos en Python (`src/alchemix/`, `launcher/`) | Windows, Linux, macOS (Dev + CI) | MIT |
| `pytest` | Framework de pruebas unitarias, contratos de backends e integración FastAPI sin GPU | Windows, Linux, macOS (Dev + CI) | MIT |
| `GitHub Actions` | Pipeline CI (`ci.yml`) y Release matriz multiplataforma (`release.yml`, `< 80 MB`) | Runners `windows-latest`, `ubuntu-latest`, `macos-15` | Servicio CI/CD (workflows abiertos en repo) |
| `scripts/build_local.py` + `scripts/packaging/` | Empaquetado multiplataforma de archivo único (`< 80 MiB`: NSIS `.exe`, `.AppImage`, `.dmg`) con `uv` empaquetado e icono oficial del caldero (`src/alchemix/assets/`) | Windows, Linux, macOS | Licencia del proyecto (MIT) |
