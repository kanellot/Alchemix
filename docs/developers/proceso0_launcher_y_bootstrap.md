---
doc_id: DOC-DEV-PROC0
version: "0.1.2"
status: "draft"
applies_to_app: "0.1.x"
last_updated: "2027-01-02"
---

# Proceso 0 — Launcher, Thin Bootstrapper y `alchemix.platform`

Guía práctica de la arquitectura de arranque de **Alchemix**, la frontera **100 % stdlib** de `src/alchemix/platform/`, la provisión gestionada con `uv`, la recuperación reactiva y el log único por sesión.

## 1. Mapa de procesos y `launcher/`

| Proceso | Entrada | Rol | Dependencias |
| :--- | :--- | :--- | :--- |
| **Proceso 0** (*Thin Bootstrapper*) | `launcher/entrypoint.py` (PyInstaller, `< 80 MB`) | Sincroniza `payload → app/`, gestiona `.venv` con `uv`, abre el log de sesión y supervisa Proceso 1. | Solo stdlib, `launcher.*` y `alchemix.platform.*` |
| **Proceso 1** (*App*) | `<data_dir>/.venv` → `python -m alchemix.app` | API local FastAPI (`127.0.0.1:0`), gestión de modelos/modos y ventana `pywebview`. | Paquete `alchemix` + extra activo |
| **Proceso 2** (*Inferencia*) | Subproceso `spawn` (`alchemix.core.jobs`) | Ejecuta PyTorch en aislamiento y escribe WAV PCM_24; muere al terminar (**Zero-Idle**). | Mismo `.venv` de Proceso 1 |

El artefacto distribuido (`.exe`, `.AppImage`, `.dmg`) solo transporta el bootstrapper, el binario `uv` y el *payload* ligero (`MAX_ARTIFACT_BYTES = 80 MiB`); `scripts/build_local.py` elimina el artefacto y aborta si se alcanza ese límite.

| Archivo de `launcher/` | Responsabilidad |
| :--- | :--- |
| `launcher/entrypoint.py` | Punto de entrada (`main`): resuelve rutas, sincroniza `payload → app/`, gestiona el handler de log, arma el entorno hijo (`build_app_env`), lanza Proceso 1, ejecuta el reintento único y muestra errores fatales. |
| `launcher/bootstrap.py` | Localiza `uv`, calcula SHA-256 de `uv.lock`, aplica *fast-path*, ejecuta `uv python install`/`uv sync` aislado, corre el *smoke test* post-sync y valida `.venv` antes de recrearlo. |
| `launcher/progress_window.py` | Ventana nativa Win32 (`ctypes`) mostrada tras `0.35 s` para evitar parpadeos en arranques rápidos; en macOS y Linux es un *no-op*. |

## 2. Frontera 100 % stdlib: `src/alchemix/platform/`

> **Regla obligatoria:** `src/alchemix/__init__.py` y `src/alchemix/platform/**/*.py` solo pueden importar módulos de la biblioteca estándar (`sys.stdlib_module_names`, `__future__`) y `alchemix.platform.*`. Queda prohibido importar librerías de terceros u otros subpaquetes de `alchemix` (`core`, `api`, `engines`, etc.).

`scripts/packaging/alchemix.spec` empaqueta `launcher/entrypoint.py` incluyendo únicamente `launcher.*` y `alchemix.platform.*`, y excluye dependencias pesadas (`torch`, `numpy`, `scipy`, `fastapi`, `webview`, etc.). Cualquier import externo rompe el límite de **80 MiB** o falla antes de que exista `.venv`.

| Módulo | Contenido |
| :--- | :--- |
| `platform/__init__.py` | Re-exporta la API pública del subpaquete. |
| `platform/hardware.py` | Detección de hardware (`detect_hardware`), reglas de elegibilidad de backend/modos, `GPUAdapter`/`HardwareProfile` serializables a JSON y `ALCHEMIX_HARDWARE_PROFILE`. |
| `platform/logging_base.py` | Rutas por SO (`get_managed_config_dir`, `get_managed_data_dir`), flag `enable_diagnostic_logs`, rotación (`MAX_LOG_FILES = 5`), redacción de secretos, `ALCHEMIX_LOG_PATH` y kwargs de subproceso en Windows. |

**Dirección de dependencias:**

* `launcher/` → `alchemix.platform` y stdlib.
* `src/alchemix/` → `alchemix.platform` y sus propias dependencias (**nunca** importa `launcher/`).

**Triple protección AST:**

| Capa | Ubicación | Qué valida |
| :--- | :--- | :--- |
| 1. Test guardián | `tests/unit/platform/test_hardware.py` | Comprueba el repositorio real, casos negativos aislados y el flag CLI del builder. |
| 2. Builder local | `scripts/build_local.py --check-stdlib-boundary` | Ejecuta las reglas AST de forma independiente y al inicio de cada build/empaquetado. |
| 3. CI / Release | `.github/workflows/release.yml` (`Verify stdlib import boundary`) | Bloquea el empaquetado en Windows, Linux y macOS si se viola la frontera. |

## 3. Rutas por SO y sincronización de *payload*

| SO | `config_dir` (`config.json`) | `data_dir` (`app/`, `.venv/`, `uv/`, `models/`, `logs/`) |
| :--- | :--- | :--- |
| **Windows** | `%APPDATA%\Alchemix` | `%LOCALAPPDATA%\Alchemix` |
| **macOS** | `~/Library/Application Support/Alchemix` | `~/Library/Application Support/Alchemix` |
| **Linux** | `$XDG_CONFIG_HOME/alchemix` *(o `~/.config/alchemix`)* | `$XDG_DATA_HOME/alchemix` *(o `~/.local/share/alchemix`)* |

`entrypoint.py` lee `config.json` desde `config_dir` (no `data_dir`) para respetar preferencias como `enable_diagnostic_logs`. En modo congelado, copia `<_MEIPASS>/payload` hacia `<data_dir>/app` asegurando permisos de escritura y preservando intactos **`models`**, **`config.json`**, **`.venv`** y **`uv`**. El binario `uv` se busca primero en el *payload*/`app_dir`/`_MEIPASS`/directorio del ejecutable y finalmente en `PATH`.

## 4. Flujo de arranque y recuperación reactiva

```mermaid
flowchart TD
    A["Proceso 0: rutas y sync payload -> app/"] --> B["Abrir log si enable_diagnostic_logs != false"]
    B --> C{".venv listo y SHA-256 de uv.lock coincide?"}
    C -- "Sí (fast-path)" --> D["Omitir detect_hardware, uv sync y smoke test"]
    C -- "No" --> E["detect_hardware + uv python install 3.12 + uv sync"]
    E --> F["Smoke test post-sync (30 s)"]
    F -- "env_corrupt" --> G["Reinstalar paquete o recrear .venv"]
    F -- "device_unavailable" --> H["Degradar a extra cpu (degraded=True)"]
    G --> I["Cerrar handler (detach_file_handler)"]
    H --> I
    F -- "OK" --> I
    D --> I
    I --> J["Lanzar Proceso 1 (ALCHEMIX_LOG_PATH + perfil opcional)"]
    J --> K{"exit_code == 0?"}
    K -- "Sí" --> L["Salida 0"]
    K -- "No y < 15 s" --> M["Reabrir log, force_recreate=True, cerrar handler"]
    M --> J2["Relanzar Proceso 1 (intento 2/2)"]
    J2 --> O{"retry_code == 0?"}
    O -- "Sí" --> L
    O -- "No" --> N["Error fatal con ruta de log y salida != 0"]
    K -- "No (>= 15 s)" --> N
```

* ***Fast-path*:** si `.venv`, su Python y el hash guardado en `.venv/.alchemix_lock_hash` coinciden con el SHA-256 de `app/uv.lock`, Proceso 0 omite `detect_hardware()`, `uv sync` y el *smoke test* previo.
* **Provisión / actualización:** `uv` corre aislado con `UV_PROJECT_ENVIRONMENT` (`<data_dir>/.venv`), `UV_PYTHON_INSTALL_DIR` (`<data_dir>/uv/python`) y `UV_CACHE_DIR` (`<data_dir>/uv/cache`). Instala Python `3.12` si falta, ejecuta `uv sync --frozen --no-default-groups --extra <backend>`, guarda el hash y lanza un *smoke test* (`30 s`) que valida `torch` y el dispositivo. Un fallo `env_corrupt` intenta reinstalar el paquete o recrear `.venv`; `device_unavailable` degrada a `cpu` y marca `degraded=True`.
* **Recuperación reactiva (máx. 1 reintento):** si Proceso 1 termina con código `!= 0` en **`< 15.0 s`**, Proceso 0 reabre el log en modo `"a"` y reejecuta `bootstrap_environment(force_recreate=True)`. Antes de borrar `.venv`, `_is_safe_managed_venv()` exige nombre exacto, ruta canónica dentro de `data_dir` y ausencia de symlink/junction. Un fallo tardío (`>= 15.0 s`) o en el segundo intento termina con error fatal sin bucle.

## 5. Log único de sesión y `ALCHEMIX_HARDWARE_PROFILE`

* **Archivo único (`Proceso 0 → 1 → 2`):** se genera `<data_dir>/logs/alchemix_YYYY-MM-DD_HH-MM-SS_ffffff.log` con redacción de secretos y se propaga vía `ALCHEMIX_LOG_PATH`.
* **Cierre previo en Proceso 0:** `entrypoint.py` llama siempre a `detach_file_handler()` (`flush` + `close`) antes de lanzar Proceso 1 para evitar bloqueos de fichero en Windows; solo lo reabre en `"a"` ante error o excepción.
* **Cero I/O si está desactivado:** si `config_dir/config.json` declara `"enable_diagnostic_logs": false`, no se crea ni abre ningún archivo y se elimina `ALCHEMIX_LOG_PATH` del entorno hijo.
* **Rotación y validación:** Proceso 0 poda a `4` archivos antes de crear el nuevo (máximo `5`). Proceso 1 (`resolve_session_log_path()` en `src/alchemix/core/logging_utils.py`) valida que `ALCHEMIX_LOG_PATH` no sea symlink, resida dentro de `logs/` y coincida con `alchemix_*.log`; lo abre en `"a"` sin volver a podar. `JobManager` propaga esa misma ruta al worker `spawn` (Proceso 2), que la abre en `"a"` y la cierra en `finally`.
* **Perfil de hardware (`ALCHEMIX_HARDWARE_PROFILE`):** tras sync o reparación, Proceso 0 serializa `HardwareProfile` a JSON en esta variable para evitar un segundo sondeo en Proceso 1. En el *fast-path* la elimina del entorno hijo para no arrastrar datos obsoletos. En modo standalone/IDE (sin la variable o con JSON inválido), `get_cached_hardware_profile()` invoca `detect_hardware()` de forma autónoma.

## 6. Verificación local rápida

```bash
# 1. Validar la frontera 100 % stdlib (AST)
python scripts/build_local.py --check-stdlib-boundary

# 2. Ejecutar tests de platform/ y launcher/
uv run --no-sync pytest tests/unit/platform/ tests/launcher/ -v

# 3. Ejecutar Proceso 1 directamente en modo standalone / IDE
python -m alchemix.app
```

Variables útiles al depurar Proceso 1 sin el launcher: `ALCHEMIX_DEV_URL=http://127.0.0.1:5173` (Vite HMR + DevTools) y `ALCHEMIX_BACKEND_OVERRIDE=<cuda|rocm|xpu|macos|cpu>`.
