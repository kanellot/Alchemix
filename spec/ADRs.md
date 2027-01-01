---
doc_id: SPEC-ADR
version: "0.1.4"
spec_series: "0.1"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2027-01-01"
---

# Registros de Decisión Arquitectónica (ADRs) — Alchemix (v0.1.4)

> **Propósito del documento:** Registrar de forma estructurada y auditable el *porqué* de las 11 decisiones arquitectónicas fundamentales de **Alchemix v0.1**, contrastando las alternativas evaluadas y sus consecuencias técnicas, legales y operativas como evidencia de ingeniería de software.
>
> **Fuentes de verdad de referencia:**
> * [especificacion_funcional.md](./especificacion_funcional.md) (`SPEC-FUNC v0.1.4`)
> * [models.md](../Research/models.md) (`RES-MODELS v0.1.0`)
> * [inference_engines.md](../Research/inference_engines.md) (`RES-ENGINES v0.1.0`)
> * [audio_engine.md](../Research/audio_engine.md) (`RES-AUDIO v0.1.0`)
> * [deploy_install.md](../Research/deploy_install.md) (`RES-DEPLOY v0.1.0`)

---

## Índice de Decisiones

| ID | Título | Estado | Impacto Principal |
| :--- | :--- | :---: | :--- |
| **ADR-001** | Interfaz de Usuario (UI) y Ventana Nativa | Aprobado | UI Web local + FastAPI + `pywebview` |
| **ADR-002** | Motor de Reproducción de Audio y Visualización de Forma de Onda | Aprobado | Web Audio API + `wavesurfer.js` core + `soundfile` |
| **ADR-003** | Empaquetado, Distribución e Instalador Multiplataforma | Aprobado | Thin Bootstrapper + `uv` + `python-build-standalone` |
| **ADR-004** | Motor de Inferencia Único v0.1 y Viabilidad Multi-Hardware (Sin Tokens) | Aprobado | `PyTorchBackend` único (`audio-separator`) · `.ckpt`/`.th` (`cuda`, `rocm`, `xpu`, `macos` MPS, `cpu`) |
| **ADR-005** | Catálogo de Modelos por Modo, Almacenamiento Atómico y Umbrales de VRAM / Memoria Unificada | Implementado (`v0.1`) | Matriz v0.1 (Acapella, Inst, Stems), instalación atómica por modo sin selección de tareas + Umbrales exactos |
| **ADR-006** | Formato de Salida de Audio (`WAV` PCM lineal) | Aprobado | Salida directa `WAV` PCM 44.1 kHz con `soundfile` sin codificación extra |
| **ADR-007** | Separación de Configuración de Usuario (`config.json`) y Catálogo de Modelos (`models_manifest.json`) | Aprobado | `config.json` (`platformdirs`) vs. `manifests/models_manifest.json` en repo |
| **ADR-008** | Cancelación Transaccional (0 Residuos en Disco) | Aprobado | `*.part` + SHA-256 en descargas; subproceso aislado + `.tmp_<job_id>/` en inferencia |
| **ADR-009** | Frontend Web Ligero, Modo Desarrollo Local y CI/CD en GitHub Actions | Aprobado | Vite + TypeScript + `wavesurfer.js` core + hot-reload local + CI/CD matriz `< 80 MB` |
| **ADR-010** | Carga Bajo Demanda y Política Zero-Idle de Modelos en VRAM/RAM | Aprobado | 0 modelos residentes en *idle*; carga en subproceso aislado y liberación del 100 % VRAM/RAM al terminar |
| **ADR-011** | Diseño Visual Oficial (Estilo RPG de finales de los 90) y Pipeline de Gráficos UI (`vector_svg_and_webgl`) | Implementado (`v0.1`) | `ui_graphics/` + `scripts/bake_ui_assets.py` (stdlib) → SVG nativo + WebGL 3-Pass *event-driven* (0 % GPU en reposo) + fuentes OFL locales |

---

## ADR-001 — Interfaz de Usuario (UI) y Ventana Nativa

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 3, 4, 5, 8.2; `RES-AUDIO` §7; `RES-DEPLOY` §§1, 7.1.

### Contexto
**Alchemix** es una aplicación de escritorio multiplataforma (Windows, Linux, macOS) cuyo backend de inferencia y procesamiento de audio está escrito en Python. La interfaz debe ofrecer una experiencia guiada (onboarding, gestión de assets, i18n `CAT | ES | EN`), visualización interactiva de forma de onda con *seeking* exacto y un reproductor multipista sincronizado con controles *Solo/Mute*, sin parecer una pestaña suelta del navegador ni penalizar el tamaño del instalador inicial.

### Decisión
Adoptar una arquitectura de **Frontend Web local** (HTML / CSS / TypeScript servido localmente desde un backend Python **FastAPI**, licencia MIT, escuchando exclusivamente en `127.0.0.1` en puerto efímero) envuelto en una **ventana de escritorio nativa mediante `pywebview`** (licencia BSD-3-Clause).

* En **Windows**, `pywebview` utiliza el runtime nativo **Edge WebView2** del sistema.
* En **macOS**, utiliza **WKWebView** nativo.
* En **Linux**, utiliza **WebKit2GTK** (o QtWebEngine si está disponible).

### Alternativas Descartadas
1. **PySide6 (Qt) nativo en Python:**
   * *Motivo de descarte:* Aunque inicialmente resultaba atractivo por mantener 100 % Python en la UI, obliga a construir y mantener manualmente un motor de mezcla multipista en tiempo real (lidiar con el GIL/GC de Python en *callbacks* de audio) y un lienzo de forma de onda personalizado (`pyqtgraph` / Canvas Qt), renunciando a **Web Audio API** y al ecosistema web moderno de visualización de audio. Además, añade ~150–250 MB de binarios Qt y dependencia LGPLv3.
2. **Electron:**
   * *Motivo de descarte:* Empaqueta una instancia completa de Chromium + Node.js (~150–200 MB extra en el instalador y alto consumo de RAM en reposo), contradiciendo el principio de instalación inicial ligera (`< 80 MB`).
3. **Tauri (Rust):**
   * *Motivo de descarte para v0.1:* Introduce una toolchain completa de Rust en CI/CD y puentes IPC entre Rust y Python. `pywebview` logra el mismo objetivo de ventana nativa sobre WebView del SO manteniéndose íntegramente en Python.
4. **Abrir la UI en una pestaña del navegador del usuario:**
   * *Motivo de descarte:* Experiencia inferior a una app de escritorio nativa (gestión de ciclo de vida del proceso backend al cerrar la pestaña, barras del navegador, atajos en conflicto).

### Consecuencias y Mitigaciones
* **Positivas:** Aspecto y ciclo de vida de aplicación nativa en Windows, Linux y macOS; acceso directo a **Web Audio API** (ADR-002); cero incremento de peso por motor de renderizado (usa el WebView del SO); i18n limpio mediante archivos JSON externos; desacoplamiento total entre backend Python (FastAPI) y capa visual.
* **Riesgos y mitigaciones:**
  * *Seguridad del servidor local:* FastAPI se enlaza únicamente a `127.0.0.1` en puerto efímero con token de sesión por arranque para evitar acceso desde otros procesos o sitios web locales.
  * *WebView2 en Windows antiguos / WebKit2GTK en Linux:* El bootstrapper verifica la presencia del runtime WebView del sistema y muestra instrucciones accionables si faltara en distribuciones Linux mínimas.

---

## ADR-002 — Motor de Reproducción de Audio y Visualización de Forma de Onda

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 5.1, 5.3; `RES-AUDIO` §§1–7.

### Contexto
La aplicación requiere reproducir archivos `WAV`, `FLAC` y `MP3` (obligatorios), dibujar la forma de onda interactiva con salto instantáneo (*click-to-seek*), reproducir simultáneamente hasta 6 pistas separadas (*stems*) con sincronización perfecta a nivel de muestra y controles individuales de **Solo** y **Mute**, garantizar **pausa mutua** entre el reproductor original y el de resultados, y cumplir estrictamente con licencias **100 % open source** sin añadir binarios nativos pesados al CI/CD.

### Decisión
1. **Reproducción y mezcla multipista:** Usar **Web Audio API** (estándar web nativo del WebView) mediante un controlador propio en TypeScript basado en un único `AudioContext` y un `GainNode` por pista.
   * Todas las pistas de un resultado *Stems* comparten el mismo reloj hardware (`AudioContext.currentTime`), logrando sincronización exacta a nivel de muestra (cero deriva al hacer *seek* o alternar *Solo/Mute*).
   * Un coordinador de transporte en el frontend (`AudioTransportCoordinator`) garantiza tanto la **exclusividad mutua** (iniciar *Play* en el reproductor original pausa automáticamente el reproductor de resultados y viceversa) como la **detención automática global (`stopAll()`)** ante cualquier acción o cambio de pantalla/modal fuera de los controles de reproducción de la vista principal.
2. **Visualización de forma de onda:** Usar **`wavesurfer.js` (núcleo core, licencia BSD-3-Clause)** alimentado con **picos de onda precalculados en el backend Python**.
3. **Decodificación, validación y pre-cálculo de picos en backend:** Usar **`soundfile` / `libsndfile`** (licencia BSD-3-Clause (`soundfile`) / LGPL-2.1 (`libsndfile`)) en Python para validar archivos de entrada (`WAV`, `FLAC`, `MP3`), extraer metadatos (duración, frecuencia de muestreo, canales) y calcular un vector compacto de picos `(min, max)` (~2.000–4.000 puntos, ~16–32 KB) servido al frontend para renderizado instantáneo.

### Alternativas Descartadas
1. **`wavesurfer-multitrack` (plugin oficial de wavesurfer):**
   * *Motivo de descarte:* Posee **licencia comercial**, lo cual viola el principio estricto de proyecto **100 % Open Source** (`SPEC-FUNC §1.1`). Se sustituye por un sincronizador propio ligero (~80–120 líneas) sobre `AudioContext` + `GainNode` + `wavesurfer.js` core (BSD-3-Clause).
2. **`sounddevice` (PortAudio) + `soundfile` (mezcla en Python):**
   * *Motivo de descarte:* Adecuado solo para UI nativa Python; al haber elegido UI Web (`pywebview`, ADR-001), duplicaría la arquitectura de audio, expondría la mezcla multipista a posibles *glitches* por el GIL/GC bajo carga de inferencia y requeriría sincronizar el *playhead* entre Python y WebView.
3. **`python-mpv` (`libmpv`):**
   * *Motivo de descarte:* Penaliza gravemente CI/CD e instalación (no incluye `libmpv` en el wheel; obliga a empaquetar `mpv-2.dll`, `libmpv.dylib` y `.so` por plataforma), complica la sincronización multipista exacta y arrastra licencias LGPL/GPL.
4. **`QtMultimedia` (PySide6):**
   * *Motivo de descarte:* Presenta deriva audible entre pistas al reproducir múltiples stems simultáneos y al realizar *seeking* rápido, además de quedar descartado junto con PySide6 (ADR-001).
5. **Motor nativo propio en Rust (`cpal` + `symphonia` + `PyO3`):**
   * *Motivo de descarte para v0.1:* Sobredimensionado para el alcance actual; añade complejidad de compilación multiplataforma (`maturin`) en CI cuando Web Audio API cubre todos los requisitos de v0.1 con 0 MB extra.

### Consecuencias y Mitigaciones
* **Positivas:** 0 MB añadidos al instalador; cero fricción en CI/CD; 100 % open source (BSD-3-Clause / LGPL-2.1 + estándar web); sincronización multipista de precisión de muestra; renderizado de onda inmediato gracias a los picos precalculados en `soundfile`.
* **Riesgos y mitigaciones:**
  * *Consumo de RAM en `decodeAudioData()` del WebView:* Una canción estéreo de 5 min a 44.1 kHz ocupa ~50 MB descomprimida en memoria (~300 MB para 6 stems). Dado que v0.1 trabaja con **un único archivo original a la vez** y sustituye el resultado anterior en pantalla (`SPEC-FUNC §§2.1, 5.3`), el backend y el frontend liberan explícitamente los `AudioBuffer` previos al cargar una nueva canción o ejecutar una nueva tarea.

---

## ADR-003 — Empaquetado, Distribución e Instalador Multiplataforma

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 3, 7.1, 8.1; `RES-DEPLOY` §§1–4, 6.

### Contexto
Los *wheels* de inferencia acelerada por GPU (ej. PyTorch + CUDA + cuDNN) superan los **2.5 GB** por variante, los pesos de modelos suman entre 300 MB y varios GB según las tareas elegidas, y **GitHub Releases impone un límite estricto de 2 GiB por archivo adjunto**. Además, el proyecto debe poder compilarse en **GitHub Actions gratuitos** (runners sin GPU) y ofrecer una instalación inicial muy ligera que se adapte automáticamente al hardware del usuario en Windows, Linux y macOS.

### Decisión
Adoptar el patrón **Thin Bootstrapper + `uv` + `python-build-standalone`**:

1. **Artefacto ejecutable único por SO (`< 80 MiB`):** Cada release de GitHub entrega un único archivo instalable/ejecutable por plataforma (Thin Bootstrapper con el binario **`uv`** empaquetado + `launcher/entrypoint.py` congelado + payload de `alchemix`, `pyproject.toml`, `uv.lock`, `manifests/models_manifest.json`, `frontend/dist/` e iconos del caldero en `src/alchemix/assets/`):
   * **Windows (`x64`):** `Alchemix-x64-windows.exe` — instalador **NSIS** (licencia zlib/libpng, aprobada por OSI; instala en `$LOCALAPPDATA\Alchemix\app`, registra `Publisher`, `InstallLocation` y `EstimatedSize`, y preserva `models/`, `config.json`, `.venv/` y `uv/` en **actualizaciones**). En Windows la desinstalación oficial se realiza desde el sistema operativo (**Configuración → Aplicaciones** / **Panel de Control** → `Uninstall.exe`), donde `Section "Uninstall"` elimina por completo `%LOCALAPPDATA%\Alchemix` (`.venv/`, `models/`, `logs/`, `uv/`, `app/`), `%APPDATA%\Alchemix` (`config.json`), accesos directos y entradas del registro, **protegiendo siempre `output_dir`** (incluyendo borrado selectivo si está anidado).
   * **Linux (`x86_64`):** `Alchemix-x86_64-linux.AppImage` (`PyInstaller --onedir` + `appimagetool`, licencia MIT).
   * **macOS (`arm64`):** `Alchemix-arm64-macos.dmg` (`PyInstaller --onedir --windowed` `Alchemix.app` + `hdiutil`, `CFBundleIconFile=alchemix.icns`).
2. **Módulo compartido `src/alchemix/platform/` (barrera 100 % stdlib con triple protección):** La detección de hardware (`hardware.py`, con serialización JSON de `HardwareProfile`) y la base de logging (`logging_base.py`: redacción de secretos, rotación `MAX_LOG_FILES = 5` y handlers de archivo) residen en `src/alchemix/platform/` usando únicamente la librería estándar de Python y llamadas nativas del SO (`nvml.dll`/`nvidia-smi`, DXGI/CIM en Windows; `/dev/nvidia0`, `/dev/kfd`, `lspci` en Linux; `platform.machine()`, `sysctl`, `sw_vers` en macOS).
   * La dirección de dependencia es estrictamente **`launcher → alchemix.platform`**: `src/alchemix/` nunca importa de `launcher/`, permitiendo ejecutar la aplicación de forma autocontenida en desarrollo o como *wheel*.
   * Para garantizar que nunca se introduzcan imports pesados ni se rompa el límite de **`< 80 MiB`**, la barrera 100 % stdlib de `src/alchemix/platform/` y `src/alchemix/__init__.py` se valida de forma triple: (a) test guardián AST en `tests/`, (b) `scripts/build_local.py --check-stdlib-boundary`, y (c) paso explícito previo al empaquetado en `.github/workflows/release.yml`.
   * En portátiles con doble GPU (Optimus / Switchable Graphics), se enumeran **todos** los adaptadores y se puntúa para seleccionar la GPU discreta de mayor capacidad (`NVIDIA > AMD dedicada > Intel Arc > iGPU`).
3. **Instalación aislada del extra exacto:** El binario empaquetado de `uv` provisiona un intérprete Python embebido (`python-build-standalone`, Python `>=3.11,<3.13`) y crea un `.venv` aislado dentro del directorio de datos de usuario (`platformdirs`) configurando **`UV_PROJECT_ENVIRONMENT=<data_dir>/.venv`**, **`UV_PYTHON_INSTALL_DIR=<data_dir>/uv/python`** y **`UV_CACHE_DIR=<data_dir>/uv/cache`**, ejecutando **`uv sync --frozen --no-default-groups --extra <backend>`** con exactamente uno de los **5 extras mutuamente excluyentes** (`cuda`, `rocm`, `xpu`, `macos`, `cpu`) declarados mediante `[tool.uv] conflicts` e índices explícitos (`explicit = true`). Nunca se instalan los grupos `dev` ni `packaging` en máquinas de usuario ni se contamina un `uv` global del usuario.
4. **Arranque optimista (*fast-path*) y recuperación reactiva (máx. 1 reintento):**
   * En cada arranque, el launcher comprueba si existe `.venv` y si el hash SHA-256 del `uv.lock` empaquetado coincide con `.venv/.alchemix_lock_hash`.
   * Si coincide (`needs_sync == False`), omite `detect_hardware()` y omite el *smoke test* previo, lanzando directamente `python -m alchemix.app`.
   * Si no coincide (`needs_sync == True`), sondea hardware desde `alchemix.platform.hardware`, sincroniza `.venv` con `uv`, ejecuta el *smoke test* mínimo de tensor post-sync (con degradación segura a **`cpu` solo `light`** si el acelerador falla) y pasa **`ALCHEMIX_HARDWARE_PROFILE`** (JSON) al Proceso 1 para evitar trabajo duplicado.
   * Si `alchemix.app` falla al arrancar (`returncode != 0` en arranque temprano / entorno dañado), el launcher regenera `.venv` **una única vez** (sondeo + `uv sync` + *smoke test* post-sync) y relanza la aplicación. Si el segundo intento falla, no reintenta más y expone/eleva el error fatal al usuario.
5. **Archivo único de log por sesión (`Proceso 0 → Proceso 1 → Proceso 2`):** Con `enable_diagnostic_logs != false`, el Proceso 0 crea el único `alchemix_*.log` aplicando la rotación `MAX_LOG_FILES = 5`, cierra su `FileHandler` antes de lanzar el Proceso 1 (evitando bloqueos en Windows) y pasa **`ALCHEMIX_LOG_PATH`** por variable de entorno. El Proceso 1 reutiliza ese mismo archivo en modo `append` (sin crear un segundo log ni podar dos veces) y propaga su ruta al Proceso 2. En reapertura por error o recuperación reactiva, Proceso 0 vuelve a abrirlo en `append`. Con `enable_diagnostic_logs: false`, se crean 0 archivos y se realizan 0 operaciones I/O en todos los procesos.
6. **Complemento para desarrolladores:** Publicación opcional como wheel Python estándar (`alchemix`) instalable con `uv`/`pip` en entornos de desarrollo.
7. **Licenciamiento de empaquetado:** `PyInstaller` (GPLv2 con excepción de *bootloader* para binarios distribuidos), `NSIS` (zlib/libpng), `AppImageKit` (MIT) y `uv` (MIT / Apache-2.0).

### Alternativas Descartadas
1. **Fat Portable Bundles (PyInstaller / Nuitka con PyTorch y runtimes preempaquetados):**
   * *Motivo de descarte:* Generan paquetes de **2.5 a 4+ GB por backend**, superan el límite de **2 GiB de GitHub Releases**, saturan almacenamiento y ancho de banda de CI gratuito, y obligan al usuario final a adivinar qué variante descargar (`win-cuda`, `win-dml`, `win-xpu`, `win-cpu`…).
2. **Distribución exclusiva vía `pip` / CLI:**
   * *Motivo de descarte:* Hostil para usuarios finales no técnicos (requiere instalar Python manualmente, gestionar entornos virtuales y resolver conflictos entre wheels de GPU).

### Consecuencias y Mitigaciones
* **Positivas:** Instalador inicial `< 80 MB` (cumple holgadamente el límite de 2 GiB de GitHub Releases); CI/CD 100 % ejecutable en runners gratuitos de GitHub Actions; nunca contamina el Python global, el `uv` global ni el `PATH` del sistema; desinstalación limpia sin rastros (vía `Uninstall.exe` en Windows y botón en Ajustes / `scripts/uninstall.py` en macOS y Linux); actualizaciones desacopladas en 3 capas (código app, entorno `uv`, manifiesto de modelos).
* **Riesgos y mitigaciones:**
  * *Requiere conexión a internet en el primer arranque:* Mitigado con validación previa de conectividad, mensajes claros (`SPEC-FUNC §7.2`) y descarga transaccional/limpia si se cancela (`SPEC-FUNC §7.1`).
  * *Firma de código (SmartScreen en Windows / Gatekeeper en macOS):* Mitigable con firma open source (ej. SignPath.io en Windows) y documentación clara de instalación mientras no se disponga de notarización Apple.

---

## ADR-004 — Motor de Inferencia Único v0.1 (`PyTorchBackend`) y Viabilidad Multi-Hardware (Sin Tokens)

* **Estado:** Aprobado (consolidado a backend único en v0.1)
* **Fecha:** 2026-12-17 *(consolidado 2026-12-27)*
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 3.2, 7.2; `RES-ENGINES` §§1–7; `RES-DEPLOY` §§4.2, 5.

### Contexto
Los modelos SOTA de separación de audio (RoFormer, MDX23C, HTDemucs) deben ejecutarse localmente en Windows, Linux y macOS cumpliendo simultáneamente dos restricciones estrictas: **100 % licencias Open Source aprobadas por la OSI** y **descarga 100 % anónima sin tokens ni cuentas de usuario** en v0.1. En v0.1 se prioriza estabilidad, reproducibilidad y mantenibilidad reduciendo la matriz activa a un único motor y un único formato de pesos.

### Decisión
Adoptar en **v0.1** un **único backend activo**: **`PyTorchBackend`** (BSD-3-Clause, orquestado mediante **`audio-separator`** MIT), utilizando **`.ckpt` / `.th`** como el **único formato de modelo** para los 7 modelos del catálogo en Windows, Linux y macOS.

#### 1. Las 5 configuraciones de hardware en v0.1
1. **`cuda`** — NVIDIA Turing+ (`compute capability >= 7.5`, `sm_75`: GTX 16xx / RTX 20–50) en Windows y Linux con índice PyTorch **`cu130`**.
2. **`rocm`** — AMD RDNA 3/4 (RX 7000, RX 9000, Ryzen AI) en Linux (`rocm6.2`) y Windows 11 (*pendiente de integración de wheels oficiales AMD ROCm para Windows 11*; hasta entonces o si falla el *smoke test* → degradación a `cpu` solo `light`).
3. **`xpu`** — Intel Arc / Core Ultra en Windows y Linux.
4. **`macos`** — Apple Silicon (`arm64`, macOS 14.0+) mediante **`PyTorch MPS`** *(Apple MLX queda diferido como optimización futura v0.2+)*.
5. **`cpu`** — Fallback universal (`PyTorch CPU`), **limitado estrictamente al modo `light`**.

#### 2. Tabla maestra — Hardware × SO → GPU vs CPU y modos permitidos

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

#### 3. Gating de modos y descargas según backend efectivo
* `GET /api/v1/system/hardware` calcula `allowed_modes` y `mode_restrictions` frente al **backend efectivo** (`override > config > detected > fallback`).
* `POST /api/v1/models/plan` y `POST /api/v1/models/download` rechazan con **HTTP `409` (`ERR_MODE_UNSUPPORTED_BY_BACKEND`)** cualquier modo que no pertenezca a `allowed_modes`.
* En UI (`OnboardingWizard` y `ModeManagerView`), los modos no permitidos aparecen deshabilitados para descarga y selección mostrando el motivo exacto de la restricción.

**Política Sin Tokens (v0.1):** Todos los motores y modelos de v0.1 se descargan desde repositorios públicos sin autenticación (PyPI, índices oficiales de PyTorch, Hugging Face público / espejos HTTP), con verificación criptográfica **SHA-256** y escritura atómica (`*.part` → destino). Ningún componente de v0.1 requiere cuenta ni token (`gated: false`).

### Mitigaciones Explícitas por Plataforma
| Plataforma / Hardware | Riesgo Operativo | Mitigación Obligatoria en Alchemix v0.1 |
| :--- | :--- | :--- |
| **Windows / Linux — NVIDIA** | GPU anterior a Turing (`< sm_75`) o driver incompatible con `cu130`. | Verificar `compute capability >= 7.5` y driver compatible antes de instalar/usar `cuda` (`cu130`). Si es `< sm_75` o el driver es antiguo, mostrar aviso accionable y degradar de forma segura a **`cpu` (solo `light`)**. |
| **Windows 11 — AMD RDNA 3/4** | Disponibilidad de wheels oficiales AMD ROCm en Windows 11. | Hasta que se integren y validen los wheels oficiales AMD ROCm para Windows 11 —o si falla el *smoke test*— degradar automáticamente a **`cpu` (solo `light`)**. En Windows 10 o AMD RX 6000 / anteriores, usar directamente **`cpu` (solo `light`)**. |
| **Linux — AMD Radeon** | El usuario no pertenece a los grupos `render`/`video` y carece de acceso R/W a `/dev/kfd` y `/dev/dri/renderD*`. | Comprobar permisos reales sobre `/dev/kfd` durante la detección. Si faltan permisos, mostrar aviso accionable (`sudo usermod -aG render,video $USER` + reiniciar sesión) y aplicar **fallback automático a `cpu` (solo `light`)**. |
| **macOS — Apple Silicon vs. Intel** | Equipos Intel (`x86_64`) o macOS `< 14` carecen de soporte adecuado de `PyTorch MPS`. | En `arm64` (macOS ≥ 14) usar **`macos` (`PyTorch MPS`)**; en `x86_64` o macOS `< 14` usar **`cpu` (solo `light`)**. |

### Rutas Retiradas de v0.1 / Opcionales Futuras (v0.2+)
Quedan **fuera del alcance activo de v0.1** (conservadas aquí únicamente para trazabilidad arquitectónica y posibles optimizaciones futuras en v0.2+):
* **CUDA `cu126`** para GPUs NVIDIA Maxwell/Pascal (`< sm_75`).
* **ONNX Runtime (`ORTBackend`) / DirectML** (Windows AMD DX12 / GPUs genéricas).
* **OpenVINO (`OpenVINOBackend`)** (CPU `x86_64` / GPUs y NPUs Intel).
* **Apple MLX (`MLXBackend`)** (aceleración nativa dedicada en Apple Silicon).

### Alternativas Descartadas
1. **Mantener 4 runtimes activos (`PyTorch` + `ONNX Runtime`/`DirectML` + `OpenVINO` + `MLX`) en v0.1:**
   * *Motivo de descarte:* Multiplica la superficie de fallos, la matriz de pruebas y la duplicación de formatos de modelos (`.onnx` vs `.ckpt`/`.th`) antes de estabilizar v0.1. Un único `PyTorchBackend` con `.ckpt`/`.th` garantiza paridad funcional y de calidad entre Windows, Linux y macOS.
2. **NVIDIA TensorRT:**
   * *Motivo de descarte:* Su runtime está sujeto a **licencia propietaria (EULA cerrado de NVIDIA)**, incumpliendo el requisito estricto 100 % open source (`SPEC-FUNC §1.1`).
3. **`torch-directml`:**
   * *Motivo de descarte:* Proyecto rezagado respecto a versiones modernas de PyTorch 2.x, inestable e incompatible con operadores modernos de RoFormer/Transformers.
4. **GGML / GGUF (`llama.cpp`):**
   * *Motivo de descarte:* Inadecuado para operaciones espectrales complejas (STFT/máscaras complejas) de separación musical.
5. **CoreML puro (`.mlpackage`):**
   * *Motivo de descarte:* El SDK nativo es propietario de Apple.

### Consecuencias y Mitigaciones
* **Positivas:** Arquitectura radicalmente más simple y predecible (1 backend, 1 formato `.ckpt`/`.th` para los 7 modelos); 100 % licencias OSI (`PyTorch` BSD-3-Clause, `audio-separator` MIT); cero fricción de cuentas o tokens en v0.1; gating coherente entre backend, API (`409 ERR_MODE_UNSUPPORTED_BY_BACKEND`) y UI.
* **Riesgos y mitigaciones:**
  * *Hardware legado en `cpu` solo `light`:* Trade-off explícito en v0.1 para evitar tiempos extremos y OOMs; rutas futuras opcionales (`cu126`, ONNX/DirectML, OpenVINO, MLX) documentadas para v0.2+.
  * *Aclaración legal de drivers:* Delegar en los drivers del SO del usuario (CUDA, ROCm, Intel XPU, Metal) sin redistribuir binarios propietarios mantiene intacta la licencia open source del proyecto.

---

## ADR-005 — Catálogo de Modelos por Modo, Almacenamiento Atómico y Umbrales Exactos de VRAM / Memoria Unificada

* **Estado:** Implementado (`v0.1`) / Aprobado
* **Fecha:** 2026-12-17 *(actualizado 2026-12-18)*
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 2.1, 2.2, 3.3, 4, 5.2, 8.1; `RES-MODELS` §§1–4, 7; `RES-ENGINES` §§4–5; `RES-DEPLOY` §§4.3, 5.

### Contexto
`SPEC-FUNC v0.1.1` limita el alcance inicial a **3 tareas** (**Acapella**, **Instrumental** y **Stems** — excluyendo explícitamente extracción por texto/SAM Audio y transcripción Audio→MIDI), priorizando la **calidad de audio por encima de la velocidad** y ofreciendo **3 niveles de capacidad** (**Ligero**, **Normal**, **Estudio**) con restricción automática cuando el hardware del usuario no alcanza los requisitos mínimos. En `v0.1.1` se simplifica además la UX y la lógica funcional eliminando la descarga granular por tareas: cada modo se descarga, almacena y elimina de forma **atómica e independiente** conteniendo los assets de las 3 tareas. Es imprescindible definir el catálogo cerrado de modelos para v0.1, la política de almacenamiento aislado por modo y los **umbrales numéricos exactos** de VRAM (Windows/Linux) y memoria unificada (macOS Apple Silicon) que gobernarán tanto el detector de hardware como el bloqueo contextual en la UI.

### Decisión

#### 1. Matriz de Modelos por Tarea × Modo (v0.1 — 100 % MIT, Sin Tokens)

| Tarea (`SPEC-FUNC §2.1`) | Modo Ligero (`light`) | Modo Normal (`normal`) | Modo Estudio (`studio`) |
| :--- | :--- | :--- | :--- |
| **Acapella** *(1 pista vocal)* | **`MDX23C InstVoc HQ`**<br>~300 MB · MIT | **`Mel-Band RoFormer Vocals`**<br>~450 MB · MIT | **`BS-RoFormer Viperx 1297`**<br>~375 MB · MIT |
| **Instrumental** *(1 pista instrumental)* | **`MDX23C InstVoc HQ`** *(compartido con Acapella)*<br>~300 MB (0 MB extra si ya existe) · MIT | **`Mel-Band RoFormer Inst`**<br>~450 MB · MIT | **`Ensemble BS-RoFormer + Mel-Band Inst`** *(carga secuencial)*<br>~825 MB (~375 + ~450 MB) · MIT |
| **Stems** *(multipista)* | **`HTDemucs v4`** *(4 pistas: Vocals, Drums, Bass, Other)*<br>~300 MB · MIT | **`HTDemucs 6s`** *(6 pistas: Vocals, Drums, Bass, Guitar, Piano, Other)*<br>~300 MB · MIT | **`BS-RoFormer-SW`** *(6 pistas: Vocals, Drums, Bass, Guitar, Piano, Other)*<br>~450 MB · MIT |

> **Almacenamiento atómico y aislado por modo (deduplicación solo intramodo — `v0.1.1`):**
> * **Sin selección de tareas al instalar:** Al elegir un modo (`light`, `normal` o `studio`), se descargan automáticamente todos los assets necesarios para ejecutar las **3 tareas** (**Acapella**, **Instrumental** y **Stems**).
> * **Aislamiento en disco por modo (`<models_dir>/<mode_id>/<model_id>/<filename>`):** Cada modo guarda sus propios checkpoints en un directorio independiente. **No se comparten archivos entre modos distintos**: si un modelo se usa en dos modos (ej. `mel_band_roformer_inst` en `normal` y `studio`), se almacena por separado en ambos modos. Esta duplicación intencionada sacrifica ~450 MB únicamente si el usuario conserva ambos modos simultáneamente, a cambio de eliminar el conteo de referencias cruzadas, garantizar el borrado atómico de `<models_dir>/<mode_id>/` sin efectos colaterales y simplificar al máximo la lógica funcional.
> * **Deduplicación únicamente dentro del mismo modo:** En **Modo Ligero**, `MDX23C InstVoc HQ` se guarda una sola vez dentro de `<models_dir>/light/` (~600 MB total). En **Modo Estudio**, `BS-RoFormer Viperx 1297` se guarda una sola vez dentro de `<models_dir>/studio/` (reutilizado por Acapella e Instrumental Ensemble; ~1.275 MB total en `studio`).
> * **Carga secuencial del Ensemble:** Durante la ejecución del *Ensemble* en Instrumental Estudio, se carga primero `BS-RoFormer`, se infiere y libera memoria VRAM (`empty_cache`), y a continuación se carga `Mel-Band RoFormer Inst` (desde `<models_dir>/studio/`) para promediar resultados. De este modo, **nunca se duplica el pico de VRAM**.

---

#### 2. Umbrales Exactos de VRAM y Memoria Unificada por Modo (`light`, `normal`, `studio`)

Estos umbrales constituyen el **contrato determinista** del detector de hardware y del asistente de onboarding/gestión de modos (`SPEC-FUNC §§3.3, 4`):

| Modo (`id`) | Windows / Linux — VRAM Mínima | Windows / Linux — VRAM Recomendada | Windows / Linux — RAM Sistema (Mín. / Rec.) | macOS Apple Silicon — Memoria Unificada Mínima | macOS Apple Silicon — Memoria Unificada Recomendada | Perfil de Uso |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Ligero (`light`)** | **0 GB** *(Solo CPU / iGPU)* | **≥ 4 GB** | 8 GB / 16 GB | **8 GB** | **16 GB** | Equipos sin GPU dedicada, portátiles básicos o mínimo consumo de disco (~600 MB total). |
| **Normal (`normal`)** | **6 GB** *(GPU dedicada)* | **8 – 10 GB** | 8 GB / 16 GB | **16 GB** | **16 – 24 GB** | GPUs gama media (RTX 3060/4060, RX 6600+, Intel Arc) y Mac Apple Silicon 16 GB. Calidad SOTA equilibrada. |
| **Estudio (`studio`)** | **8 GB** *(con chunking en 6-stem)* | **≥ 12 GB** | 16 GB / 32 GB | **24 GB** | **≥ 32 GB** | Máxima calidad absoluta (BS-RoFormer 1297, Ensemble secuencial, BS-RoFormer-SW 6s). |

---

#### 3. Umbrales Exactos de VRAM y Memoria Unificada por Modelo Individual

| Modelo | Tarea(s) × Modo | Tamaño en Disco (aprox.) | Formato / Motor v0.1 | Win/Linux VRAM Mín. | Win/Linux VRAM Rec. | Win/Linux RAM Mín. (CPU/Sistema) | macOS Silicon Mem. Unif. Mín. | macOS Silicon Mem. Unif. Rec. | Notas Técnicas de Memoria |
| :--- | :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`MDX23C InstVoc HQ`** | Acapella (`light`), Instrumental (`light`) | ~300 MB | `.ckpt` / PyTorch | **0 GB** *(CPU ok)* / **2 GB** *(GPU)* | **4 – 8 GB** | 8 GB | **8 GB** | **16 GB** | Único formato `.ckpt` vía `audio-separator`; ideal para hardware modesto y CPU `light`. |
| **`HTDemucs v4`** *(4 pistas)* | Stems (`light`) | ~300 MB | `.th` / PyTorch | **0 GB** *(CPU ok)* / **3 GB** *(GPU)* | **4 – 6 GB** | 8 GB | **8 GB** | **16 GB** | Ejecución rápida y estable en `PyTorchBackend` (GPU o CPU `light`). |
| **`HTDemucs 6s`** *(6 pistas)* | Stems (`normal`) | ~300 MB | `.th` / PyTorch | **4 GB** *(6 GB en perfil Normal)* | **6 GB** | 8 GB | **8 GB** *(16 GB en modo Normal)* | **16 GB** | 6 salidas simultáneas en una sola pasada; bajo consumo relativo frente a RoFormer. |
| **`Mel-Band RoFormer Vocals`** | Acapella (`normal`) | ~450 MB | `.ckpt` / PyTorch | **6 GB** | **8 – 10 GB** | 8 GB (rec. 16 GB) | **16 GB** | **16 – 24 GB** | Atención en escala Mel; requiere FP16 + *chunking* en GPUs de 6 GB. |
| **`Mel-Band RoFormer Inst`** | Instrumental (`normal`), parte de Inst (`studio`) | ~450 MB | `.ckpt` / PyTorch | **6 GB** | **8 – 10 GB** | 8 GB (rec. 16 GB) | **16 GB** | **16 – 24 GB** | Idéntica huella de memoria que la variante vocal; dedicado a transitorios instrumentales. |
| **`BS-RoFormer Viperx 1297`** | Acapella (`studio`), parte de Inst (`studio`) | ~375 MB | `.ckpt` / PyTorch | **6 GB** *(8 GB en perfil Studio)* | **10 – 12 GB** | 16 GB | **16 GB** *(24 GB en perfil Studio)* | **24 – 32 GB** | SOTA vocal (>12.9 dB SDR); en modo Studio usa ventanas amplias para máxima transparencia. |
| **`Ensemble BS-RoFormer + Mel-Band Inst`** | Instrumental (`studio`) | ~825 MB *(375 + 450 MB)* | `.ckpt` / PyTorch | **6 – 8 GB** *(carga secuencial)* | **12 GB** | 16 GB | **24 GB** | **32 GB** | Carga secuencial estricta (descarga modelo 1 antes de cargar modelo 2); pico VRAM = máx. de ambos, no suma. |
| **`BS-RoFormer-SW`** *(6 pistas)* | Stems (`studio`) | ~450 MB | `.ckpt` / PyTorch | **8 GB** *(con chunking)* | **≥ 12 GB** | 16 GB | **24 GB** | **32 GB** | Modelo más exigente de v0.1 (6 máscaras complejas); fija el umbral mínimo del modo `studio`. |

---

#### 4. Reglas de Restricción y Habilitación por Plataforma (Windows, Linux, macOS)

En cumplimiento de `SPEC-FUNC §3.3` (*"Las opciones que superen la capacidad real del equipo detectado estarán restringidas o deshabilitadas, mostrando una explicación contextual clara del motivo"*) y alineado con la tabla maestra **Hardware × SO** de **ADR-004**:

1. **Windows (`cuda`, `rocm`, `xpu`, `cpu`):**
   * **Backend `cpu` (incluye NVIDIA `< sm_75`, AMD Windows 10, AMD RX 6000 / anteriores, iGPUs antiguas, ARM/Snapdragon o sin GPU) o GPU soportada con VRAM `< 6 GB`:**
     * `light`: **Habilitado** (seleccionado por defecto).
     * `normal` y `studio`: **Deshabilitados** (`POST /api/v1/models/plan` y `/download` rechazan con HTTP `409 ERR_MODE_UNSUPPORTED_BY_BACKEND`) con explicación contextual clara.
   * **GPU acelerada (`cuda` `>= sm_75` con `cu130`, `xpu`, o `rocm` Win 11 cuando esté integrado) con VRAM `6 GB – 7.9 GB`:**
     * `light` y `normal`: **Habilitados** (`normal` recomendado por defecto).
     * `studio`: **Deshabilitado** con explicación contextual (requiere ≥ 8 GB VRAM para `BS-RoFormer-SW` 6-stem).
   * **GPU acelerada con VRAM `8 GB – 11.9 GB`:**
     * `light`, `normal` y `studio`: **Habilitados** (`normal` recomendado por defecto; `studio` seleccionable con nota informativa de *chunking* automático `< 12 GB`).
   * **GPU acelerada con VRAM `≥ 12 GB`:**
     * `light`, `normal` y `studio`: **Habilitados sin restricciones** (`studio` recomendado por defecto).
   * **AMD RDNA 3/4 en Windows 11 (`rocm`):** pendiente de integración de wheels oficiales AMD ROCm para Windows 11; hasta entonces (o si falla el *smoke test*) se degrada a **`cpu` (solo `light`)**.

2. **Linux (`cuda`, `rocm`, `xpu`, `cpu`):**
   * Aplica la misma escala de VRAM dedicada que Windows para `cuda` (`>= sm_75`, `cu130`), `rocm` (`rocm6.2`) y `xpu` (`< 6 GB` → solo `light`; `6–7.9 GB` → `light` + `normal`; `8–11.9 GB` → todos con *chunking* en `studio`; `≥ 12 GB` → todos con `studio` recomendado).
   * **NVIDIA `< sm_75`, iGPUs antiguas o sin GPU:** Backend `cpu` → **solo `light` habilitado**.
   * **Regla específica AMD Linux sin permisos `/dev/kfd`:** Si se detecta GPU AMD pero el usuario no tiene acceso a `/dev/kfd` (`render`/`video`), el sistema degrada a `cpu` → **solo `light` habilitado**, mostrando el comando accionable (`sudo usermod -aG render,video $USER`) para desbloquear `rocm` y los modos superiores tras reiniciar sesión.

3. **macOS (`macos` Apple Silicon vs. `cpu` Intel):**
   * **Apple Silicon (`arm64`, macOS ≥ 14.0, backend `macos` con `PyTorch MPS`):**
     * **8 GB – `< 16 GB` memoria unificada:** `light` **Habilitado** (por defecto); `normal` y `studio` **Deshabilitados**.
     * **16 GB – `< 24 GB` memoria unificada:** `light` y `normal` **Habilitados** (`normal` recomendado por defecto); `studio` **Deshabilitado** (requiere ≥ 24 GB de memoria unificada).
     * **`>= 24 GB` memoria unificada:** `light`, `normal` y `studio` **Habilitados** (`studio` con *chunking* en 24 GB; sin restricciones en `>= 32 GB`, donde `studio` es recomendado).
   * **macOS Intel (`x86_64`) o macOS `< 14.0`:**
     * Backend `cpu` → **solo `light` habilitado**; `normal` y `studio` **Deshabilitados** con explicación contextual de ausencia de aceleración Apple Silicon (`PyTorch MPS`). *(Apple MLX nativo queda diferido como optimización futura v0.2+.)*

### Alternativas Descartadas
1. **Incluir Meta SAM Audio y transcripción MIDI (`YourMT3+` / `Basic Pitch`) en v0.1:**
   * *Motivo de descarte:* Fuera de alcance en `SPEC-FUNC §2.2`; además, SAM Audio requiere licencia *gated* con token de Hugging Face y ≥ 14 GB VRAM, rompiendo el principio de v0.1 sin tokens.
2. **Usar resta de fase (`Original - Acapella`) para la tarea Instrumental:**
   * *Motivo de descarte:* Introduce huecos espectrales y artefactos de fase (`RES-MODELS §3`); se emplean modelos dedicados (`Mel-Band RoFormer Inst` y `Ensemble`) conforme al principio de calidad por encima de velocidad (`SPEC-FUNC §1.1`).
3. **Permitir desbloquear `studio` en equipos CPU / 8 GB Mac sin restricción:**
   * *Motivo de descarte:* Provocaría errores *Out-Of-Memory (OOM)*, congelamiento del sistema por *swap* o tiempos de espera inaceptables, incumpliendo `SPEC-FUNC §3.3`.
4. **Descarga granular por tareas individuales y caché compartida entre modos:**
   * *Motivo de descarte (`v0.1.1`):* Obligaba al usuario a gestionar checkboxes por tarea en el onboarding, generaba estados parciales con tareas deshabilitadas en el diálogo de tareas y exigía conteo de referencias entre modos al borrar archivos. El almacenamiento atómico y aislado por modo ofrece una UX mucho más sencilla y borrados limpios O(1) por carpeta.

### Consecuencias y Mitigaciones
* **Positivas:** Matriz cerrada, determinista y 100 % MIT sin tokens; evita errores OOM mediante reglas claras por SO y memoria; UX simplificada (elegir modo → las 3 tareas siempre listas); borrado atómico e independiente de cualquier modo (`DELETE /api/v1/modes/{mode_id}`), incluido dejar 0 modos instalados con redirección guiada al pulsar el botón principal (`✦ DALE VA` / `✦ FOT-LI` / `✦ JUST DO IT`).
* **Riesgos y mitigaciones:**
  * *Duplicación controlada de `mel_band_roformer_inst` (~450 MB) si coexisten `normal` y `studio`:* Trade-off aceptado explícitamente en `v0.1.1` en favor de la simplicidad funcional y el aislamiento total por modo.
  * *Variaciones reales de VRAM disponible (apps abiertas en segundo plano):* Además de comprobar VRAM total del adaptador en onboarding, en tiempo de ejecución se valida memoria libre y se aplica *chunking* adaptativo antes de fallar por OOM.
  * *Evolución de checkpoints SOTA:* Al externalizar URLs y SHA-256 en `manifests/models_manifest.json`, actualizar a un checkpoint superior en futuras versiones no requiere modificar la arquitectura base.

---

## ADR-006 — Formato de Salida de Audio (`WAV` PCM lineal)

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 6; `RES-AUDIO` §§1, 3, 5.

### Contexto
Todos los modelos de separación de v0.1 (`MDX23C`, `HTDemucs`, `Mel-Band RoFormer`, `BS-RoFormer`) producen internamente buffers de audio PCM en punto flotante (`float32`) a **44.1 kHz estéreo**. `SPEC-FUNC §6` requiere guardar automáticamente los resultados en disco en un formato sin pérdida (`WAV` o `FLAC`), priorizando la calidad de audio y la disponibilidad inmediata para producción musical y escucha en la UI.

### Decisión
Establecer **`WAV` (PCM lineal sin compresión, 44.1 kHz estéreo, 24 bits `PCM_24`)** como formato único y predeterminado de salida en v0.1, escribiendo directamente los buffers PCM resultantes mediante **`soundfile` / `libsndfile`** (BSD-3-Clause (`soundfile`) / LGPL-2.1 (`libsndfile`)) sin paso adicional de codificación ni dependencia de `FFmpeg`.

### Alternativas Descartadas
1. **`FLAC` como formato predeterminado en v0.1:**
   * *Motivo de descarte:* Aunque reduce el tamaño de salida (~30–50 %), añade una etapa extra de codificación CPU al finalizar cada pista (especialmente notable en separaciones de 6 stems) y presenta menor compatibilidad directa con ciertos DAWs clásicos o flujos de *sampling* en comparación con `WAV` PCM lineal. Podrá añadirse como opción configurable en versiones posteriores.
2. **`MP3` / `AAC` (formatos con pérdida):**
   * *Motivo de descarte:* Contradicen el principio de máxima calidad de audio (`SPEC-FUNC §1.1`) y degradan los transitorios separados.

### Consecuencias y Mitigaciones
* **Positivas:** Exportación casi instantánea al finalizar la inferencia; fidelidad sin pérdida acorde al principio de calidad de v0.1; compatibilidad del 100 % con DAWs, editores de audio y Web Audio API (`decodeAudioData`); cero dependencias externas de codificación.
* **Riesgos y mitigaciones:**
  * *Mayor tamaño de archivo en disco (~15 MB/min en estéreo 44.1 kHz 24-bit; ~90 MB/min en 6 stems):* Se valida el espacio libre disponible antes de lanzar cualquier tarea de inferencia (`SPEC-FUNC §7.2`, ADR-008).

---

## ADR-007 — Separación de Configuración de Usuario (`config.json`) y Catálogo de Modelos (`manifests/models_manifest.json`)

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§3, 4, 8.1, 8.2; `RES-DEPLOY` §§2.1, 5.1, 5.5, 6.

### Contexto
La aplicación maneja dos tipos de metadatos con ciclos de vida distintos: (1) preferencias mutables específicas de cada usuario/equipo (idioma, modo activo, modos conservados, carpeta de resultados) y (2) la definición técnica inmutable del catálogo de modelos (URLs públicas, hashes SHA-256, tamaños, licencias y requisitos de VRAM/RAM por tarea × modo). Mezclar ambos en un único archivo dificulta las actualizaciones y expone las preferencias del usuario a sobrescrituras.

### Decisión
Separar estrictamente ambos dominios en dos archivos JSON con esquemas versionados:
1. **`config.json` (Configuración de usuario):** Almacenado en el directorio de configuración del usuario gestionado por **`platformdirs`** (`user_config_dir`), nunca dentro del repositorio ni del directorio de instalación. Guarda `schema_version`, `language` (`"es"` por defecto | `"cat"` | `"en"`), `onboarding_completed`, `active_backend`, `active_mode` (`"light"` | `"normal"` | `"studio"` | `null` cuando no hay modos instalados), `installed_modes` (modos instalados; puede ser `[]`), `output_dir` (carpeta de resultados personalizable) y `ui_preferences`.
2. **`manifests/models_manifest.json` (Catálogo de modelos):** Versionado dentro del repositorio y empaquetado con la aplicación (actualizable de forma independiente en el futuro). Declara la matriz cerrada de tareas × modos, los assets individuales con sus URLs públicas (`gated: false`), `sha256`, `size_bytes`, `license`, motores compatibles, pistas de salida y umbrales mínimos/recomendados de VRAM y memoria unificada.

### Alternativas Descartadas
1. **Un único archivo `settings.json` con preferencias y URLs de modelos:**
   * *Motivo de descarte:* Al actualizar la app o un checkpoint SOTA habría que migrar/fusionar el archivo del usuario, con riesgo de corrupción o pérdida de preferencias.
2. **Base de datos SQLite para configuración y catálogo:**
   * *Motivo de descarte:* Sobredimensionada para v0.1; los archivos JSON legibles facilitan el versionado en Git, la validación por esquema en CI y el diagnóstico por soporte.

### Consecuencias y Mitigaciones
* **Positivas:** Actualizaciones limpias en 3 capas independientes (`RES-DEPLOY §6`); desinstalación sin residuos fuera de `platformdirs`; validación determinista del catálogo en CI (`ci.yml`).
* **Riesgos y mitigaciones:**
  * *Corrupción de `config.json` por cierre abrupto:* Todas las escrituras de `config.json` se realizan mediante escritura a archivo temporal (`config.json.tmp`) + `os.replace()` atómico.

---

## ADR-008 — Cancelación Transaccional (0 Residuos en Disco)

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§6, 7.1, 7.2; `RES-DEPLOY` §5.3.

### Contexto
Tanto la descarga de modelos (300–825 MB) como la inferencia de audio (especialmente en CPU o en modo Estudio) son operaciones de larga duración que el usuario puede cancelar en cualquier instante. `SPEC-FUNC §7.1` exige comportamiento transaccional estricto: ante una cancelación o fallo, **no debe quedar ningún archivo parcial, temporal ni residual en el disco duro**, y las salidas exitosas jamás deben sobrescribir resultados previos (`SPEC-FUNC §6`).

### Decisión
Implementar garantías transaccionales diferenciadas para ambos flujos:

1. **Descargas de modelos y assets (por modo):**
   * Comprobación previa de espacio libre en disco: exigir al menos **`>= 1.5 × size_bytes`** del total de assets pendientes del modo a descargar.
   * Escritura exclusiva en archivo temporal **`<models_dir>/<mode_id>/<model_id>/<archivo>.part`** dentro del directorio aislado del modo.
   * Al completar la descarga, cálculo en *streaming* de **SHA-256**; solo si coincide exactamente con `manifests/models_manifest.json` se realiza el **renombrado atómico (`os.replace`)** al nombre definitivo.
   * Ante cancelación del usuario, corte de red o fallo de hash, se cierra el descriptor y se elimina inmediatamente el archivo `*.part` (y, si se trataba de un modo nuevo cancelado a mitad, se limpia también la carpeta parcial `<models_dir>/<mode_id>/`).
2. **Tareas de inferencia de audio:**
   * Cada tarea se ejecuta en un **subproceso hijo aislado** (`multiprocessing` con contexto `spawn` o `subprocess` dedicado), evitando que la inferencia bloquee el bucle de eventos de FastAPI y permitiendo liberación inmediata de RAM/VRAM al terminar.
   * Todas las salidas intermedias y archivos `WAV` generados durante la tarea se escriben exclusivamente dentro de un directorio temporal de trabajo **`.tmp_<job_id>/`** en el mismo volumen que la carpeta de destino (para garantizar movimiento atómico O(1) sin copias entre particiones).
   * **Al cancelar:** el backend termina inmediatamente el subproceso hijo (`terminate()` + `kill()` tras *timeout* corto de gracia de 2 s) y ejecuta la eliminación recursiva completa de `.tmp_<job_id>/` (`shutil.rmtree(..., ignore_errors=False)` con reintento breve en Windows por liberación de *file handles*).
   * **Al finalizar con éxito:** se resuelve el nombre final único en la carpeta destino aplicando numeración automática incremental si ya existe (`<cancion>_<tarea>/`, `<cancion>_<tarea>_1/`, `<cancion>_<tarea>_2/`…) y se mueve atómicamente `.tmp_<job_id>/` al destino definitivo.

### Alternativas Descartadas
1. **Ejecutar inferencia en un hilo (`threading`) dentro del proceso de FastAPI:**
   * *Motivo de descarte:* En Python no es posible interrumpir de forma segura e inmediata un hilo bloqueado en código nativo C++/CUDA/MLX, lo que impediría garantizar la cancelación instantánea y la liberación de VRAM.
2. **Escribir directamente los stems en la carpeta final del usuario durante la inferencia:**
   * *Motivo de descarte:* Si el usuario cancela a mitad de una separación de 6 stems, quedarían archivos incompletos o carpetas a medio llenar en el destino.

### Consecuencias y Mitigaciones
* **Positivas:** Cero archivos huérfanos tras cancelaciones; liberación garantizada de memoria GPU/CPU por el SO al morir el subproceso; imposibilidad de sobrescribir resultados anteriores.
* **Riesgos y mitigaciones:**
  * *Caída abrupta de la aplicación (corte eléctrico / `SIGKILL`):* Al arrancar la app, una rutina de higiene limpia automáticamente cualquier directorio huérfano `.tmp_*` en la carpeta de salida configurada y cualquier archivo `*.part` en el directorio de modelos.

---

## ADR-009 — Frontend Web Ligero, Modo Desarrollo Local y CI/CD en GitHub Actions

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 8.2; `ADR-001`; `ADR-002`; `ADR-003`; `RES-DEPLOY` §3.

### Contexto
Tras adoptar una interfaz Web local envuelta en `pywebview` (ADR-001) y distribución ligera `< 80 MB` (ADR-003), es necesario fijar el stack exacto del frontend, un flujo de desarrollo local ágil que permita probar cambios sin reempaquetar instaladores y el pipeline de CI/CD ejecutable en runners gratuitos de GitHub Actions.

### Decisión
1. **Stack del Frontend Web (`frontend/`):**
   * **Vite + TypeScript** (sin frameworks pesados innecesarios o con arquitectura modular ligera en TS + CSS moderno), **`wavesurfer.js` core (BSD-3-Clause)** para renderizado de forma de onda sobre picos precalculados, assets visuales precocinados en `frontend/public/assets/ui/` (ADR-011) y archivos de traducción externos **`i18n/cat.json`**, **`i18n/es.json`** (por defecto) y **`i18n/en.json`**.
   * En producción, `npm run build` genera artefactos estáticos optimizados (`frontend/dist/`) servidos directamente por FastAPI dentro de `pywebview`.
2. **Modo Desarrollo Local (DX con recarga en caliente) y Script de Build Local (`scripts/build_local.py`):**
   * Backend en caliente: `uv run uvicorn alchemix.api.server:app --reload --host 127.0.0.1 --port 8765`.
   * Frontend en caliente: `npm run dev` (Vite HMR en `http://127.0.0.1:5173` con proxy a la API FastAPI).
   * Ventana de escritorio en modo dev: `ALCHEMIX_DEV_URL=http://127.0.0.1:5173 uv run python -m alchemix.app` apunta `pywebview` al servidor Vite con DevTools habilitados, permitiendo iterar UI y backend en tiempo real sin reconstruir ningún paquete.
   * **Build y despliegue local (`scripts/build_local.py`):** Script multiplataforma en Python que valida el hash de `ui_graphics/` frente a `frontend/public/assets/ui/bake_manifest.json` (sin requerir GPU/WebGL en CI), compila `frontend/` (`npm run build`), excluye `ui_graphics/` y `scripts/bake_ui_assets.py` del artefacto final y empaqueta el *Thin Bootstrapper* para el SO actual directamente en el equipo del desarrollador sin depender de GitHub Actions. Al desplegar/reconstruir localmente, preserva intactos tanto los modelos descargados (`platformdirs`) como el entorno `.venv` / caché `uv` de motores: si `uv.lock` no cambia, la actualización reemplaza únicamente el código de la app y el frontend en segundos sin volver a descargar modelos ni motores.
3. **CI/CD en GitHub Actions (`.github/workflows/`):**
   * **`ci.yml` (en cada Push/PR):** Ejecuta en runners gratuitos `ruff` (lint + formato), `mypy` (tipado estático), `pytest` (unitarios + contratos sin GPU), `python .agents/hooks/check_versions.py` (trazabilidad), `uv lock --check` (coherencia de extras mutuamente excluyentes) y `npm run build` (verificación de compilación TypeScript/Vite).
   * **`release.yml` (al publicar tag `v*.*.*`):** Invoca en matriz paralela (`windows-latest`, `ubuntu-latest`, `macos-15`) el **mismo script `scripts/build_local.py`** (garantizando paridad total entre build local y CI) para generar los artefactos del *Thin Bootstrapper* **`< 80 MB`**, produce `SHA256SUMS.txt` y publica automáticamente el release en GitHub Releases.

### Alternativas Descartadas
1. **Servir plantillas HTML/Jinja2 con JavaScript sin tipar:**
   * *Motivo de descarte:* Aumenta el riesgo de errores en el sincronizador multipista de Web Audio API y dificulta el mantenimiento de estados complejos (onboarding, progreso WebSocket, cancelación, gestión de modos).
2. **Reempaquetar el instalador para probar cambios en desarrollo:**
   * *Motivo de descarte:* Destruye la productividad del ciclo de desarrollo; el modo dual Vite HMR + Uvicorn `--reload` permite iteraciones en subsegundos.

### Consecuencias y Mitigaciones
* **Positivas:** Bundle estático diminuto (`< 2 MB`), tipado estricto de extremo a extremo (Python `mypy` + TypeScript), experiencia de desarrollo rápida y pipeline CI/CD 100 % compatible con la capa gratuita de GitHub Actions.
* **Riesgos y mitigaciones:**
  * *Desincronización entre frontend y backend:* Mitigado mediante contratos OpenAPI/JSON tipados y validación conjunta en `ci.yml`.

---

## ADR-010 — Carga Bajo Demanda y Política Zero-Idle de Modelos en VRAM/RAM

* **Estado:** Aprobado
* **Fecha:** 2026-12-17
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 7.1, 8.1; `ADR-005`; `ADR-008`; `SPEC-ARCH` §3.

### Contexto
Los modelos SOTA de separación musical (`BS-RoFormer`, `Mel-Band RoFormer`, `HTDemucs`, `MDX23C`) ocupan entre cientos de MB y varios GB de VRAM/memoria unificada al instanciarse junto con sus grafos de inferencia y *caches* de CUDA/ROCm/XPU/MPS/PyTorch. Además, los usuarios de escritorio suelen alternar entre distintas tareas (**Acapella**, **Instrumental**, **Stems**), cambiar de modo o mantener la aplicación abierta en segundo plano mientras trabajan en su DAW o reproducen resultados. Mantener pesos cargados de forma residente en memoria compromete la estabilidad del sistema y expone a la aplicación a fugas o fragmentación progresiva de VRAM.

### Decisión
Adoptar una política estricta de **Carga Bajo Demanda y Zero-Idle** para todos los modelos de IA:

1. **0 modelos residentes en estado *idle*:** Mientras no haya una tarea de separación en ejecución, el proceso principal de **Alchemix** mantiene **0 modelos cargados en VRAM y 0 modelos cargados en RAM**.
2. **Carga exclusiva dentro del subproceso hijo aislado (`spawn`):** Al iniciarse una tarea, el subproceso efímero de inferencia (ADR-008) carga únicamente el modelo requerido desde la caché local en disco (operación de pocos segundos en SSD) y ejecuta la separación. En el *Ensemble* de Modo Estudio, carga y descarga cada rama de forma secuencial (`unload()` entre ramas).
3. **Liberación total garantizada por el SO:** Al finalizar con éxito, fallar o ser cancelada la tarea, el subproceso hijo termina por completo (`exit` / `terminate` / `kill`) y el sistema operativo reclama de inmediato el **100 % de la VRAM y la RAM** asignadas al contexto de inferencia, eliminando fugas de memoria o fragmentación residual de PyTorch (CUDA/ROCm/XPU/MPS) al cambiar de tarea o modo.

### Alternativas Descartadas
1. **Precargar los modelos al arrancar la aplicación o mantener una caché LRU residente en GPU:**
   * *Motivo de descarte:* Ocupa varios GB de VRAM/RAM incluso cuando el usuario solo está escuchando pistas o con la app en reposo; provoca errores *Out-Of-Memory (OOM)* al convivir con DAWs, juegos o navegadores; y sufre fragmentación acumulada de memoria en CUDA/PyTorch tras múltiples cambios de modelo en un proceso de larga duración.
2. **Mantener un proceso *worker* persistente que llame a `torch.cuda.empty_cache()` entre tareas:**
   * *Motivo de descarte:* `empty_cache()` libera bloques sin asignar del *allocator*, pero no destruye el contexto CUDA (~300–600 MB residentes) ni garantiza la recuperación ante fugas en extensiones nativas C++/GPU. La terminación del subproceso efímero es la única garantía determinista de 0 VRAM en *idle*.

### Consecuencias y Mitigaciones
* **Positivas:** 0 MB de VRAM y RAM de modelos ocupados en estado *idle*; inmunidad total frente a fugas de memoria acumuladas entre ejecuciones; convivencia limpia con DAWs y otras aplicaciones GPU; coherencia directa con la cancelación instantánea de ADR-008.
* **Riesgos y mitigaciones:**
  * *Latencia de carga por tarea (unos segundos al iniciar desde SSD):* Asumible y alineada con el principio de calidad y estabilidad por encima de velocidad (`SPEC-FUNC §1.1`). Se comunica claramente al usuario mediante la etapa inicial de progreso (`stage: "loading_model"`) vía WebSocket.

---

## ADR-011 — Diseño Visual Oficial (Estilo RPG de finales de los 90) y Pipeline de Gráficos UI (`vector_svg_and_webgl`)

* **Estado:** Implementado (`v0.1`) / Aprobado
* **Fecha:** 2026-12-18
* **Requisitos relacionados:** `SPEC-FUNC` §§1.1, 3.4, 5.2, 5.3, 6; `DOC-DEV-UI`; `ADR-001`; `ADR-003`; `ADR-009`.

### Contexto
La identidad visual aprobada para **Alchemix** adopta una estética artesanal estilo **RPG de finales de los 90** (piedra caliza/pizarra fracturada en relieve 3D, piedra hundida en sombra, pergamino envejecido con bordes rasgados y tinta rojiza/sepia, sellos de lacre, iconos a pluma, jerarquía metálica Oro Luminoso / Plata Bruñida, barras de progreso en mármol rojo y azul con vetas blancas, y tipografías `Uncial Antiqua` + `Almendra`). El prototipo visual (`pruebas de diseño UI/`) genera estas superficies de forma procedural mediante **shaders WebGL de 3 pases (GLSL)** + **SVG procedural** + **CSS**. Para lograr paridad visual 720p–4K sin mosaicos (*tiling*) y **0 % GPU en reposo** (sin navegadores *headless* en CI ni Playwright/Pillow), se separa el código procedural fuente (`ui_graphics/`) del renderizado vectorial/WebGL *event-driven* en runtime.

### Decisión
Adoptar el pipeline determinista **`vector_svg_and_webgl`** (sin Playwright, Chromium ni Pillow):

1. **Código fuente procedural en `ui_graphics/` (solo desarrollo):** El repositorio mantiene en la carpeta raíz `ui_graphics/` el código procedural fuente (`shaders/` WebGL 3-Pass y `svg_generators/` de pergamino/mármoles/iconos, adaptados de `pruebas de diseño UI/`), garantizando editabilidad y reproducibilidad 100 % open source. **Se excluye explícitamente del instalador/release final.**
2. **Exportación de iconos SVG y manifiesto (`scripts/bake_ui_assets.py` → `frontend/public/assets/ui/`):**
   * El script `scripts/bake_ui_assets.py` (**100 % Python stdlib**, sin Playwright, Chromium ni Pillow; también excluido del release final) se ejecuta cuando se modifica `ui_graphics/`.
   * Exporta los **11 iconos SVG** grabados a pluma y tinta hacia **`frontend/public/assets/ui/icons/*.svg`** y escribe **`frontend/public/assets/ui/bake_manifest.json`** (`bake_mode: "vector_svg_and_webgl"`) con el hash determinista de `ui_graphics/`, versionados directamente en Git **sin Git LFS**.
   * Las **tipografías locales `.woff2` (`Uncial Antiqua` y `Almendra`, SIL OFL 1.1)** se mantienen en `frontend/public/fonts/` para funcionamiento **100 % offline**.
3. **Validación rápida por hash en CI sin GPU/WebGL y exclusión en release:**
   * En GitHub Actions (`ci.yml` y `release.yml`), **0 GPU, 0 WebGL y 0 navegador headless**: solo se ejecuta un chequeo instantáneo en Python (`< 0.1 s`, `scripts/bake_ui_assets.py --check`) que compara el hash actual de `ui_graphics/` frente a `frontend/public/assets/ui/bake_manifest.json`.
   * Al generar los artefactos de distribución, `scripts/build_local.py` empaqueta `frontend/dist/` (compilado por Vite a partir de `frontend/public/`) y **excluye explícitamente `ui_graphics/` y `scripts/bake_ui_assets.py`** del release final.
4. **Runtime ligero (`vector_svg_and_webgl`, 0 % GPU en reposo):** El frontend de producción (`frontend/dist/`) servido por FastAPI en `pywebview` renderiza **SVG vectorial nativo** junto con piedra tallada **WebGL 3-Pass *event-driven*** (sin bucle `requestAnimationFrame`, **0 % GPU en reposo**, **0 *tiling***) y fallback automático a CSS si WebGL no está disponible.

### Alternativas Descartadas
1. **Ejecutar el motor WebGL 3-Pass en bucle continuo (`requestAnimationFrame`) en el PC del usuario:**
   * *Motivo de descarte:* Consumo constante de GPU en reposo contrario a la filosofía *Zero-Idle* (ADR-010); se sustituye por renderizado *event-driven* bajo demanda con fallback automático a CSS.
2. **Crear imágenes estáticas manuales sin fuente procedural en el repositorio:**
   * *Motivo de descarte:* Dificulta ajustar colores, biseles, resoluciones o añadir nuevos controles manteniendo coherencia exacta de iluminación y grano mineral.
3. **Cargar las tipografías `Uncial Antiqua` y `Almendra` desde Google Fonts en runtime:**
   * *Motivo de descarte:* Rompe el principio de aplicación **100 % local y offline** (`SPEC-FUNC §1`).

### Consecuencias y Mitigaciones
* **Positivas:** Paridad visual 720p–4K sin mosaicos (*tiling*); **0 % GPU en reposo** gracias al renderizado WebGL *event-driven*; fallback automático a CSS en entornos sin WebGL; 100 % offline; `scripts/bake_ui_assets.py` en **100 % stdlib** (sin Playwright, Chromium ni Pillow).
* **Riesgos y mitigaciones:**
  * *Tamaño del bundle UI en el instalador:* Iconos SVG vectoriales y tipografías `.woff2` locales ocupan una fracción mínima del presupuesto del instalador `< 80 MB` (ADR-003).
  * *Desincronización entre `ui_graphics/` y `frontend/public/assets/ui/`:* Mitigada mediante el chequeo determinista por hash en `bake_manifest.json` (`scripts/bake_ui_assets.py --check`, `< 0.1 s` en Python) ejecutado automáticamente en `ci.yml` y `scripts/build_local.py` sin requerir GPU, WebGL ni navegador *headless* en CI.

> **Adenda Fase 3 (`F3.1` — Evolución desde 15 losetas raster a SVG Vectorial Nativo + WebGL 3-Pass *Event-Driven*):**
> Para garantizar **paridad visual del 100 % con los mockups del catálogo en cualquier resolución (720p–4K) sin mosaicos (*tiling*)**, Fase 3 sustituye los antiguos mapas de bits raster por una arquitectura híbrida ligera (Opción A confirmada en [borrador_fase3.md](./borrador_fase3.md)):
> * **SVG vectorial nativo (`frontend/src/graphics/svgRenderer.ts`):** pergaminos rasgados (`idx 0/1/2`), filtro de tinta `#bg2-ink-bleed`, barras de mármol rojo (`04`) y azul (`08`), sellos de lacre e iconos grabados a pluma (`icons/*.svg`).
> * **WebGL 3-Pass *event-driven* (`frontend/src/graphics/stoneWebGL.ts`):** piedra tallada 3D continua renderizada a `devicePixelRatio` nativo **solo bajo demanda** (montaje, cambio de vista/modal, pulsación de botón o redimensionamiento con *debounce*; sin bucle `requestAnimationFrame`, **0 % GPU en reposo** y **0 *tiling***), con **fallback automático a CSS** si WebGL no está disponible.
> * **`scripts/bake_ui_assets.py`:** opera en modo `vector_svg_and_webgl` (**100 % Python stdlib**: exporta 11 iconos SVG + `bake_manifest.json` y mantiene `--check` `< 0.1 s` sin Playwright, Chromium ni Pillow).
