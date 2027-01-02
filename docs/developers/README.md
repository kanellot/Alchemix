---
doc_id: DOC-DEV-INDEX
version: "0.1.4"
status: "draft"
applies_to_app: "0.1.x"
last_updated: "2027-01-02"
---

# Documentación Técnica para Desarrolladores — Alchemix (v0.1)

Guía de contribución, arquitectura, entorno local en caliente, pipeline de gráficos UI, compilación y pruebas automatizadas de **Alchemix v0.1.x**.

## Documentos de referencia

* [Proceso 0: Launcher, Thin Bootstrapper y `alchemix.platform`](./proceso0_launcher_y_bootstrap.md) (`DOC-DEV-PROC0`, `draft`) — Arquitectura del arranque ligero `< 80 MB`, regla estricta 100 % stdlib de `src/alchemix/platform/` y su triple protección determinista, *fast-path* por hash de `uv.lock`, recuperación reactiva (máx. 1 reintento) y archivo único de log por sesión (`Proceso 0 → Proceso 1 → Proceso 2`).
* [Referencia Oficial de Diseño UI (v0.1.7)](./ui_design_reference.md) (`DOC-DEV-UI`, `approved`) — Catálogo visual BG2 con los mockups oficiales de las 10 vistas y diálogos de **Alchemix**, reglas normativas de UI y arquitectura del pipeline `vector_svg_and_webgl` (`ui_graphics/` → `scripts/bake_ui_assets.py` → `frontend/public/assets/ui/`).
* [Especificación Funcional](../../spec/especificacion_funcional.md) (`SPEC-FUNC`, `approved`) — Comportamiento funcional y requisitos UX de v0.1.2.
* [Especificación Técnica](../../spec/especificacion_tecnica.md) (`SPEC-TECH`, `approved`) — Contratos de módulos, API REST/WebSocket, matriz VRAM y CI/CD.
* [Arquitectura de Software](../../spec/arquitectura_software.md) (`SPEC-ARCH`, `approved`) — Diagramas de capas, política **Zero-Idle** e inventario completo de licencias open source.
* [Registros de Decisiones de Arquitectura](../../spec/ADRs.md) (`SPEC-ADR`, `approved`) — `ADR-001` a `ADR-011`.

---

## 1. Estructura del repositorio

```text
Alchemix/
├── .github/workflows/
│   ├── ci.yml                 # uv lock --check, check_versions, bake --check, ruff, mypy, tests, vite build
│   └── release.yml            # Matriz Win/Linux/macOS ejecutando scripts/build_local.py (< 80 MB) + SHA256SUMS
├── docs/
│   ├── usuarios/              # Guía de usuario final (DOC-USER-INDEX)
│   └── developers/            # Documentación técnica y ui_design_reference.md
├── frontend/
│   ├── package.json           # Dependencias mínimas: vite, typescript, wavesurfer.js (core)
│   ├── tsconfig.json          # Tipado estricto TypeScript
│   ├── vite.config.ts         # HMR en 127.0.0.1:5173 con proxy /api y /ws → 127.0.0.1:8765
│   ├── public/
│   │   ├── fonts/             # Fuentes locales offline SIL OFL 1.1 (*.woff2)
│   │   └── assets/ui/         # 11 iconos SVG exportados + bake_manifest.json (vector_svg_and_webgl)
│   ├── dist/                  # Salida de Vite (ignorada en Git; servida por FastAPI)
│   └── src/
│       ├── main.ts            # Entrada principal, rutas (workspace / modes / onboarding) y modales
│       ├── graphics/          # Renderizado runtime: svgRenderer.ts y stoneWebGL.ts (event-driven)
│       ├── styles/            # fonts.css (@font-face local) y theme-bg2.css
│       ├── api/               # client.ts (REST + X-Session-Token) y events.ts (WS /ws/events)
│       ├── audio/             # coordinator.ts (stopAll()), multitrack.ts (GainNodes), waveform.ts
│       ├── i18n/              # cat.json, es.json (defecto), en.json (orden selector: CAT | ES | EN)
│       └── ui/                # TopBar, MainWorkspace, OnboardingWizard, ExtractTaskModal,
│                              # TaskProgressModal, ModeManagerView, SettingsModal,
│                              # ErrorModal, DownloadProgressModal, WindowResizeHandles
├── launcher/
│   ├── bootstrap.py           # Fast-path por hash de uv.lock, provisión .venv con uv y smoke test post-sync
│   ├── entrypoint.py          # Lanzador congelado Thin Bootstrapper (log único, recuperación reactiva)
│   └── progress_window.py     # Ventana nativa Win32 de estado (ctypes, diferida 0.35 s, no-op POSIX)
├── manifests/
│   └── models_manifest.json   # Catálogo de modelos v0.1 (MIT, gated: false, requisitos, SHA-256)
├── scripts/
│   ├── bake_ui_assets.py      # Exportación SVG (100 % stdlib, sin Playwright/Chromium/Pillow) + validador --check
│   ├── build_local.py         # Empaquetado multiplataforma (< 80 MB), --check-stdlib-boundary y --install-local
│   ├── dev_engines.py         # Helper manual multi-venv en Windows (stdlib, excluido de CI/release)
│   ├── packaging/             # Plantillas PyInstaller, NSIS (.exe) y Linux AppRun/.desktop (.AppImage)
│   └── uninstall.py           # Desinstalación limpia completa 100 % stdlib (incluido en release)
├── src/alchemix/
│   ├── app.py                 # Thin entrypoint: higiene de arranque, FastAPI en 127.0.0.1:0 y enlace con desktop/
│   ├── assets/                # Icono oficial del caldero dorado (alchemix.{ico,icns,png})
│   ├── desktop/               # Integración de ventana nativa, iconos y ciclo de vida (pywebview)
│   │   ├── __init__.py        # Re-exportación pública del subpaquete desktop
│   │   ├── app_icon.py        # Icono nativo (assets/, Win HICON/AppUserModelID, macOS Dock, pywebview)
│   │   ├── window_bounds.py   # Límites frameless, arrastre/resize Win32 y reconciliación sleep/wake
│   │   └── window_lifecycle.py # WindowLifecycleController (eventos nativos, timers debounced y cierre limpio)
│   ├── platform/              # Primitivas 100 % stdlib compartidas con launcher/ (protegido por AST)
│   │   ├── __init__.py        # Docstring normativo stdlib y re-exportación pública
│   │   ├── hardware.py        # Sondeo OS/GPU/VRAM/RAM/drivers, elegibilidad y serialización JSON
│   │   └── logging_base.py    # Rutas SO, redacción, rotación, handlers y flags de subproceso Windows
│   ├── core/                  # config.py, cpu_tuning.py, logging_utils.py (incl. resolve_session_log_path), runtime_backend.py,
│   │                          # jobs.py (spawn + .tmp_*), errors.py (códigos e i18n_key)
│   ├── audio_io/              # audio.py (soundfile: validación, picos, WAV PCM_24; NO reproduce)
│   ├── installer/             # manifest.py, downloader.py (*.part + SHA-256), manager.py (modos atómicos)
│   ├── engines/               # base.py, router.py y pytorch_backend.py (único backend activo v0.1, .ckpt/.th)
│   ├── tasks/                 # base.py, acapella.py, instrumental.py, stems.py
│   └── api/                   # server.py (factory create_app), routes_*.py, ws.py
├── tests/                     # Suite espejo unit/ e integration/ sin GPU (pytest)
├── ui_graphics/               # Solo desarrollo (excluido del release): shaders GLSL 3-Pass y SVG generators
├── LICENSE                    # Licencia MIT del proyecto
├── THIRD_PARTY_LICENSES.md    # Atribuciones y licencias de terceros (objetivo de inclusión en release)
├── pyproject.toml             # Dependencias base, extras mutuamente excluyentes y config ruff/mypy/pytest
└── uv.lock                    # Lockfile reproducible multiplataforma
```

---

## 2. Requisitos y configuración del entorno local

### Requisitos mínimos

* **Python:** `3.11` o `3.12` (`requires-python = ">=3.11,<3.13"`).
* **`uv`:** `>= 0.5` (Astral).
* **Node.js:** `20 LTS` con `npm`.
* **Git:** `>= 2.40`.

### Instalación

Sustituye `<backend>` por **exactamente uno** de los **5 extras mutuamente excluyentes** definidos en `pyproject.toml`: `cuda` (`cu130`), `rocm` (`rocm6.2` Linux; *pendiente de integración de wheels oficiales AMD ROCm para Windows 11*), `xpu`, `macos` (`PyTorch MPS`) o `cpu` (limitado solo a modo `light`).

```bash
# 1. Entorno Python + motor de inferencia + dependencias de desarrollo
uv sync --extra <backend> --dev

# 2. Dependencias del frontend
npm --prefix frontend install
```

> **Nota sobre conflictos `uv` y rutas retiradas:** los 5 extras de inferencia están declarados en `[tool.uv] conflicts`, por lo que nunca deben combinarse dos extras en el mismo `.venv`. En v0.1 se usa un **único backend (`PyTorchBackend` / `audio-separator`)** con modelos **`.ckpt` / `.th`**; `DirectML`, `ONNX Runtime`, `OpenVINO` y `Apple MLX` quedan fuera del alcance activo de v0.1 (rutas opcionales futuras v0.2+).

### Entornos multi-motor en paralelo en Windows (`scripts/dev_engines.py`)

Para probar `cuda`, `cpu` (y opcionalmente `xpu` o `rocm`) lado a lado en Windows sin sobrescribir el `.venv` principal (`cuda`), el repositorio incluye el helper `scripts/dev_engines.py` (100 % biblioteca estándar de Python). Usa `UV_PROJECT_ENVIRONMENT` junto con `uv sync --frozen` para mantener un entorno aislado por configuración PyTorch:

| Config PyTorch | Virtualenv | Notas |
| :--- | :--- | :--- |
| `cuda` (`cu130`) | `.venv` | Entorno principal (incluido por defecto; NVIDIA `>= sm_75`) |
| `cpu` | `.venv-cpu` | Incluido por defecto (fallback universal, solo modo `light`) |
| `xpu` | `.venv-xpu` | Opcional (`--include-xpu` / Intel Arc y Core Ultra) |
| `rocm` | `.venv-rocm` | Opcional (*pendiente de integración de wheels oficiales AMD ROCm para Windows 11*) |

> **Nota:** El antiguo entorno `.venv-directml` queda **retirado en v0.1** al consolidarse la arquitectura en un único `PyTorchBackend` (`.ckpt`/`.th`).

```powershell
# Crear o sincronizar cuda y cpu (añade --include-xpu para .venv-xpu o --engines cuda,cpu,rocm)
python scripts/dev_engines.py setup
python scripts/dev_engines.py setup --include-xpu
python scripts/dev_engines.py setup --engines cpu --no-dev
python scripts/dev_engines.py setup --dry-run

# Inspeccionar el estado y dispositivos PyTorch en los virtualenvs
python scripts/dev_engines.py status

# Lanzar Alchemix con el venv elegido y ALCHEMIX_BACKEND_OVERRIDE=<config>
python scripts/dev_engines.py run cpu
python scripts/dev_engines.py run cpu -- <argumentos-extra>
```

* **Flags de `setup`:**
  * `--engines <lista>`: configuraciones separadas por comas a sincronizar (por defecto: `cuda,cpu`).
  * `--include-xpu`: añade el virtualenv opcional Intel XPU (`.venv-xpu`).
  * `--no-dev`: usa `--no-default-groups` en lugar de `--dev` al ejecutar `uv sync --frozen`.
  * `--dry-run`: muestra los comandos `uv sync` y `UV_PROJECT_ENVIRONMENT` sin ejecutarlos.
* **`run <config>`:** ejecuta `<venv>/Scripts/python.exe -m alchemix.app` (con argumentos opcionales tras `--`) exportando `ALCHEMIX_BACKEND_OVERRIDE=<config>`. Ten en cuenta que `GET /api/v1/system/hardware` calcula `allowed_modes` y `mode_restrictions` contra el backend **efectivo** (`override > config > detected > fallback`).
* **Alcance e higiene:** `.venv-*/` está ignorado en `.gitignore`. `scripts/dev_engines.py` es estrictamente manual (no se ejecuta en CI) y se excluye de los artefactos de release mediante `scripts/build_local.py`.

---

## 3. Flujo de desarrollo en caliente (*Hot-Reload*)

El backend expone una **función factoría** (`create_app`) en `src/alchemix/api/server.py` (no una variable global `app`), por lo que `uvicorn` se lanza con `--factory`:

```bash
# Terminal 1 — Backend FastAPI con recarga en caliente en 127.0.0.1:8765
uv run uvicorn alchemix.api.server:create_app --factory --reload --host 127.0.0.1 --port 8765

# Terminal 2 — Frontend Vite con HMR en 127.0.0.1:5173 (proxy automático /api y /ws → :8765)
npm --prefix frontend run dev
```

### Abrir la ventana nativa `pywebview` apuntando a Vite HMR

En Linux / macOS:

```bash
ALCHEMIX_DEV_URL=http://127.0.0.1:5173 uv run python -m alchemix.app
```

En Windows PowerShell:

```powershell
$env:ALCHEMIX_DEV_URL = "http://127.0.0.1:5173"
uv run python -m alchemix.app
```

**Notas de implementación:**

* Al definir `ALCHEMIX_DEV_URL`, `src/alchemix/app.py` abre `pywebview` con DevTools activados (`debug=True`) apuntando a `http://127.0.0.1:5173?token=<session_token>`.
* Ten en cuenta que `python -m alchemix.app` arranca su propia instancia interna de FastAPI en un puerto efímero (`127.0.0.1:0`) y genera su propio `X-Session-Token` (verificado en tiempo constante con `hmac.compare_digest` en todas las rutas `/api/v1/*` y en `/ws/events?token=...`). Cuando iteres solo con `uvicorn` + `vite`, el proxy de `frontend/vite.config.ts` reenvía `/api` y `/ws` a `127.0.0.1:8765`.
* Para comprobar tipos del frontend antes de hacer build:

```bash
npm --prefix frontend run typecheck
```

---

## 4. Pipeline de gráficos UI (`vector_svg_and_webgl`) y fuentes offline (`ADR-011`)

La interfaz de **Alchemix** combina **SVG vectorial nativo** (pergaminos rasgados, mármol rojo/azul, sellos de lacre e iconos a pluma) y un motor de piedra tallada **WebGL 3-Pass *event-driven*** (renderizado bajo demanda a `devicePixelRatio` nativo, **0 % GPU en reposo** y fallback automático a CSS). Todo el código fuente procedural del tema BG2 (shaders GLSL 3-Pass y generadores SVG de iconos/mármoles/pergaminos) vive exclusivamente en `ui_graphics/` (excluido del release).

### Modos de `scripts/bake_ui_assets.py` (100 % Python stdlib)

No requiere Playwright, Chromium headless ni Pillow:

1. **Exportación de iconos SVG y manifiesto (`bake_mode: "vector_svg_and_webgl"`):**

   Exporta los **11 iconos SVG** desde `ui_graphics/svg_generators/icons.js` hacia `frontend/public/assets/ui/icons/*.svg` y regenera `frontend/public/assets/ui/bake_manifest.json`:

   ```bash
   uv run python scripts/bake_ui_assets.py
   ```

2. **Verificación determinista en CI y build (`< 0.1 s`, 0 GPU / 0 navegador):**

   Compara el hash SHA-256 determinista de `ui_graphics/` contra `ui_graphics_sha256` en `frontend/public/assets/ui/bake_manifest.json`:

   ```bash
   python scripts/bake_ui_assets.py --check
   ```

> **Estado actual:** `bake_manifest.json` opera en modo `vector_svg_and_webgl` (11 iconos SVG exportados desde `ui_graphics/svg_generators/icons.js`). Si modificas cualquier archivo en `ui_graphics/`, ejecuta `python scripts/bake_ui_assets.py` y confirma ambos directorios juntos en Git.

### Fuentes locales offline (SIL OFL 1.1)

Para que la aplicación funcione **100 % offline sin peticiones a CDNs externos**, `frontend/src/styles/fonts.css` declara `@font-face` locales apuntando a `frontend/public/fonts/`:

* `UncialAntiqua-Regular.woff2` (Uncial Antiqua — SIL OFL 1.1)
* `Almendra-Regular.woff2` (Almendra Regular — SIL OFL 1.1)
* `Almendra-Bold.woff2` (Almendra Bold — SIL OFL 1.1)
* `Almendra-Italic.woff2` (Almendra Italic — SIL OFL 1.1)

Consulta también [frontend/public/fonts/README.md](../../frontend/public/fonts/README.md).

---

## 5. Build local y empaquetado (`scripts/build_local.py`)

`scripts/build_local.py` es el único script de empaquetado tanto en desarrollo local como en `.github/workflows/release.yml` (paridad local ↔ CI):

```bash
# Build ZIP local (desarrollo): valida hash UI + npm run build + zip en dist/ + SHA256SUMS.txt
uv run python scripts/build_local.py

# Build nativo ejecutable único (.exe NSIS / .AppImage / .dmg) con uv empaquetado:
uv run --only-group packaging python scripts/build_local.py --format native --uv-binary <ruta-a-uv> --output-dir dist

# Build y despliegue directo en el directorio local del usuario preservando datos
uv run python scripts/build_local.py --install-local
```

### Flags disponibles

| Flag | Efecto |
| :--- | :--- |
| `--format zip\|native` | Genera `.zip` (por defecto en local) o artefacto nativo único (`.exe` NSIS, `.AppImage`, `.dmg`). |
| `--uv-binary <ruta>` | Empaqueta el binario `uv` dentro del artefacto nativo (plantillas en `scripts/packaging/`). |
| `--bake` | Ejecuta `scripts/bake_ui_assets.py` antes de validar el hash del manifiesto. |
| `--skip-frontend` | Omite `npm --prefix frontend run build` si no hubo cambios en `frontend/`. |
| `--install-local` | Extrae el artefacto en el directorio estándar de instalación del usuario (ver abajo). |
| `--output-dir <ruta>` | Cambia el directorio de salida del artefacto y `SHA256SUMS.txt` (por defecto: `dist/`). |

### Qué incluye, qué excluye y qué preserva

* **Incluye:** `pyproject.toml`, `uv.lock`, `README.md`, `src/`, `launcher/`, `manifests/`, `scripts/` y `frontend/dist/` *(objetivo para el release público: incluir también `LICENSE` y `THIRD_PARTY_LICENSES.md` en `INCLUDED_ROOT_FILES`)*.
* **Excluye automáticamente:** `ui_graphics/`, `scripts/bake_ui_assets.py`, `scripts/dev_engines.py`, `scripts/packaging/`, `tests/`, `.agents/`, `Research/`, `.github/`, `.git/`, `pruebas de diseño UI/`, `dist/` y `__pycache__/*.pyc`.
* **Puerta de tamaño y hash:** falla si el archivo resultante iguala o supera **80 MiB** (`80 MB` gate) y genera `dist/SHA256SUMS.txt`.
* **Preservación garantizada en `--install-local`:** nunca sobrescribe ni elimina **`models/`**, **`config.json`** ni **`.venv`** en el directorio de datos gestionado:
  * **Windows:** `%LOCALAPPDATA%\Alchemix`
  * **Linux:** `$XDG_DATA_HOME/alchemix` (por defecto `~/.local/share/alchemix`)
  * **macOS:** `~/Library/Application Support/Alchemix`

---

## 6. Pruebas automatizadas y checks de CI

La suite de pruebas está diseñada para ejecutarse **sin GPU** usando mocks de hardware, backends simulados y validación determinista de contratos:

```bash
# Ejecutar toda la suite de pruebas (mismo runner que el flujo pytest de CI)
uv run pytest tests/ -v
```

### Comprobaciones completas de `.github/workflows/ci.yml`

Antes de abrir un PR o cerrar un hito, asegúrate de que pasan todos los pasos del pipeline de CI:

```bash
uv lock --check
# Solo en entornos locales con .agents/ presente (en el repo público sin .agents/ lleva guarda condicional)
python .agents/hooks/check_versions.py
python scripts/bake_ui_assets.py --check
uv run ruff check .
uv run ruff format --check .
uv run mypy src/ launcher/
uv run pytest tests/ -v
npm --prefix frontend ci
npm --prefix frontend run build
```

> **Release automático (`release.yml`):** al publicar un tag `v*.*.*`, GitHub Actions instala solo el grupo `packaging` (`uv sync --only-group packaging --frozen`), compila en paralelo un único ejecutable `< 80 MiB` por SO con `uv` empaquetado (`Alchemix-x64-windows.exe` NSIS, `Alchemix-x86_64-linux.AppImage`, `Alchemix-arm64-macos.dmg`) invocando `uv run --no-default-groups --only-group packaging python scripts/build_local.py --format native --uv-binary <ruta-a-uv> --output-dir dist`, consolida `SHA256SUMS.txt` y publica la release.

---

## 7. Convenciones arquitectónicas clave para contribuir

* **Python NO reproduce audio:** `src/alchemix/audio_io/audio.py` solo hace E/S en disco (`soundfile`: validación, metadatos, picos y `WAV` PCM_24). Toda reproducción sincronizada, *Solo/Mute*, pausa mutua y detención global (`AudioTransportCoordinator.stopAll()`) vive en `frontend/src/audio/`.
* **Política Zero-Idle (ADR-010):** la inferencia corre siempre en un subproceso hijo aislado (`spawn`); en estado *idle* el proceso padre mantiene **0 modelos en VRAM/RAM**.
* **Backend único v0.1 y gating de modos:** `PyTorchBackend` (`audio-separator`) con **`.ckpt` / `.th`** es el único backend/formato activo en v0.1 (`cuda` `cu130`, `rocm`, `xpu`, `macos` MPS, `cpu`). `allowed_modes` y `mode_restrictions` se calculan sobre el backend efectivo (`override > config > detected > fallback`), y `POST /api/v1/models/plan` y `POST /api/v1/models/download` rechazan con HTTP `409` (`ERR_MODE_UNSUPPORTED_BY_BACKEND`) cualquier modo no permitido (en `cpu`, solo `light`).
* **Modos atómicos e i18n:** los modos viven aislados en `<models_dir>/<mode_id>/` sin compartir archivos entre modos distintos. Todos los textos de usuario se añaden simultáneamente en `frontend/src/i18n/{cat,es,en}.json` manteniendo el orden de selector **`CAT | ES | EN`** y Español (`es`) por defecto.
* **Ventana *frameless*, icono y reconciliación de límites en Windows (`src/alchemix/desktop/`):** el subpaquete `desktop/` agrupa `window_bounds.py`, `window_lifecycle.py` y `app_icon.py` (dejando `src/alchemix/app.py` como *thin entrypoint*). La ventana arranca sin borde nativo y maximizada dentro de `rcWork`, con tiradores invisibles de redimensionado (`WindowResizeHandles.ts`); `WindowLifecycleController` coordina los eventos nativos, la reconciliación con *debounce* ante suspensión/reanudación (`PowerModes.Resume`), desbloqueo de sesión (`SessionUnlock`) y cambios de pantalla/DPI (`DisplaySettingsChanged`) mediante `WindowSystemEventsWatcher`, y el cierre limpio.
* **Logs de diagnóstico y desinstalación:** `core/logging_utils.py` (`DiagnosticLogManager` y `resolve_session_log_path`) valida `ALCHEMIX_LOG_PATH` y mantiene hasta 5 archivos rotativos en `<data_dir>/logs/` con redacción de tokens (`X-Session-Token` / `?token=`), y `scripts/uninstall.py` (100 % stdlib) limpia todos los directorios gestionados protegiendo siempre `output_dir`.
* **Licencias y modelos:** solo dependencias open source permisivas/OSI (`SIL OFL 1.1` para fuentes) y modelos públicos sin token (`gated: false`).
* **Versionado y trazabilidad:** cualquier cambio en `spec/`, `docs/` o `Research/` debe mantener cabecera YAML Frontmatter válida y pasar `python .agents/hooks/check_versions.py`. Nunca modifiques `status` a `approved` ni incrementes `MAJOR`/`MINOR` sin aprobación explícita del usuario.
