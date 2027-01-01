---
doc_id: DOC-DEV-PROC0
version: "0.1.0"
status: "draft"
applies_to_app: "0.1.x"
last_updated: "2027-01-01"
---

# Proceso 0 — Launcher, Thin Bootstrapper y módulo `alchemix.platform`

Guía técnica de la arquitectura de arranque de **Alchemix**, el límite estrictamente **100 % biblioteca estándar** de `src/alchemix/platform/`, el *fast-path* optimista por hash de `uv.lock`, la recuperación reactiva de un único reintento y la unificación del archivo de log por sesión.

---

## 1. Arquitectura de tres procesos y *Thin Bootstrapper*

**Alchemix** separa deliberadamente el arranque del empaquetado pesado de Python/PyTorch mediante tres procesos bien diferenciados:

| Proceso | Punto de entrada | Responsabilidad | Dependencias permitidas |
| :--- | :--- | :--- | :--- |
| **Proceso 0** (*Thin Bootstrapper*) | `launcher/entrypoint.py` (congelado con PyInstaller) | Sincroniza el *payload* de la app, gestiona `.venv` aislado con `uv`, abre el archivo único de log de sesión y supervisa el arranque de Proceso 1 (con máx. 1 reparación automática). | Solo stdlib + `launcher.*` + `alchemix.platform.*` |
| **Proceso 1** (*Aplicación principal*) | `<data_dir>/.venv` → `python -m alchemix.app` | Ejecuta higiene de arranque, API local FastAPI en `127.0.0.1:0`, gestor de modelos/modos, ventana `pywebview` y continúa el log único de sesión. | Paquete `alchemix` completo + dependencias del extra activo |
| **Proceso 2** (*Inferencia aislada*) | Subproceso `spawn` desde `alchemix.core.jobs` (`_subprocess_worker_entry`) | Carga pesos PyTorch, ejecuta la tarea de separación, aplica ajuste de CPU/QoS y escribe WAV PCM_24 en `.tmp_<job_id>/`. Muere al finalizar (**Zero-Idle**). | Mismo `.venv` de Proceso 1 |

### Por qué existe el Proceso 0 y la barrera `< 80 MB`

* El artefacto distribuido (`.exe` NSIS, `.AppImage`, `.dmg`) **no incluye PyTorch, `numpy`, `scipy`, `fastapi`, `uvicorn` ni `pywebview`**. Solo transporta el bootstrapper congelado, el binario `uv` y el *payload* ligero de código fuente, manifiestos y `frontend/dist/`.
* La compilación y el empaquetado imponen un límite estricto: **`MAX_ARTIFACT_BYTES = 80 * 1024 * 1024`** (**80 MiB**). Si el artefacto iguala o supera ese umbral, `scripts/build_local.py` lo elimina y aborta el build.
* Al arrancar por primera vez, el Proceso 0 provisiona el entorno virtual gestionado en `<data_dir>/.venv` usando `uv` con el extra adecuado al hardware detectado (`cuda`, `rocm`, `xpu`, `macos` o `cpu`). En arranques posteriores, el *fast-path* omite el sondeo, la sincronización y el *smoke test* previo.

### Módulos de `launcher/`

| Archivo | Responsabilidad |
| :--- | :--- |
| `launcher/entrypoint.py` | Punto de entrada congelado (`main`). Resuelve rutas, sincroniza `payload → app/`, abre el log si procede, ejecuta `bootstrap_environment`, cierra el handler antes de lanzar Proceso 1, propaga variables de entorno (`build_app_env`) y gestiona la recuperación reactiva (máx. 1 reintento) y el reporte fatal (`_show_fatal_error`). |
| `launcher/bootstrap.py` | Lógica del entorno gestionado: localización de `uv` (`find_uv_executable`), cálculo SHA-256 de `uv.lock`, *fast-path* optimista, ejecución aislada de `uv python install` / `uv sync`, *smoke test* post-sync con degradación segura a `cpu`, reparación focalizada y validación de seguridad `_is_safe_managed_venv`. |
| `launcher/progress_window.py` | Ventana nativa Win32 compacta (`BootstrapStatusWindow`) construida exclusivamente con `ctypes`. Se lanza en un hilo `daemon` (`alchemix-bootstrap-status`) tras un retardo de **`0.35 s`** (`delay_seconds`), de modo que los arranques rápidos no parpadean. En macOS y Linux es un *no-op*. |

---

## 2. El módulo `src/alchemix/platform/` (barrera estricta 100 % stdlib)

`src/alchemix/platform/` contiene las primitivas compartidas entre el **Proceso 0** (`launcher/`) y la **aplicación principal** (`alchemix`). Su existencia permite que **Alchemix** sea 100 % autocontenido (como wheel o al ejecutarse desde un IDE sin `launcher/`) y elimina la duplicación de detección de hardware y logging.

### Contenido de cada archivo

| Archivo | Contenido principal |
| :--- | :--- |
| `src/alchemix/platform/__init__.py` | Docstring normativo que recuerda la prohibición de dependencias externas y re-exporta la API pública del subpaquete (`__all__`). |
| `src/alchemix/platform/hardware.py` | Detección de OS/arquitectura/CPU/RAM/GPU usando solo stdlib (`detect_hardware`), reglas deterministas de elegibilidad de backend y modos (`evaluate_hardware_profile`), dataclasses inmutables `GPUAdapter` y `HardwareProfile` con serialización y validación estricta (`to_dict`, `to_json`, `from_dict`, `from_json`), constantes (`HARDWARE_PROFILE_ENV_VAR = "ALCHEMIX_HARDWARE_PROFILE"`, `MIN_NVIDIA_DRIVER_MAJOR = 550`, `MIN_CUDA_COMPUTE_CAP = (7, 5)`, `WIN11_MIN_BUILD = 22000`, `LINUX_KFD_FIX_CMD`, códigos `WARN_*`) y utilidades (`is_ignored_adapter`, `is_rdna34_amd_gpu`, `is_windows_11`, `parse_compute_cap`, `parse_driver_major`, `parse_os_version_tuple`). |
| `src/alchemix/platform/logging_base.py` | Primitivas de logging y rutas por SO: constantes (`APP_NAME_WIN_MAC = "Alchemix"`, `APP_NAME_LINUX = "alchemix"`, `MAX_LOG_FILES = 5`, `LOG_FILE_PREFIX = "alchemix_"`, `LOG_FILE_SUFFIX = ".log"`, `LOG_FORMAT`, `SESSION_LOG_PATH_ENV_VAR = "ALCHEMIX_LOG_PATH"`), redacción y saneo (`redact_secrets`, `sanitize_log_line_text`, `SecretRedactingFilter`, `RedactingFormatter`), gestión de ficheros rotativos (`prune_old_logs`, `next_log_path`, `has_file_handler`, `attach_file_handler`, `detach_file_handler`), rutas estándar (`get_managed_config_dir`, `get_managed_data_dir`), lectura del flag (`is_diagnostic_logging_enabled`) y flags de subproceso en Windows (`windows_subprocess_kwargs`). |

### Regla obligatoria: 100 % biblioteca estándar

> **Prohibición absoluta:** En `src/alchemix/platform/**/*.py` y en `src/alchemix/__init__.py` **no se puede importar ninguna librería de terceros ni ningún otro subpaquete de `alchemix`** (`alchemix.core`, `alchemix.api`, `alchemix.engines`, etc.). Solo se admiten módulos de `sys.stdlib_module_names`, `__future__` y `alchemix.platform.*`.

**Justificación técnica:**

1. `scripts/packaging/alchemix.spec` empaqueta `launcher/entrypoint.py` con `pathex=[REPO_ROOT, REPO_ROOT / "src"]` y lista en `hiddenimports` únicamente `launcher`, `launcher.bootstrap`, `launcher.progress_window`, `alchemix.platform`, `alchemix.platform.hardware` y `alchemix.platform.logging_base`.
2. El mismo `.spec` excluye explícitamente paquetes pesados (`torch`, `torchaudio`, `numpy`, `scipy`, `onnxruntime`, `openvino`, `fastapi`, `uvicorn`, `webview`, `ui_graphics`, `tests`).
3. Si `src/alchemix/__init__.py` o cualquier archivo dentro de `src/alchemix/platform/` importara un módulo externo o de otro subpaquete, PyInstaller arrastraría dependencias pesadas (rompiendo el límite **`< 80 MB`**) o fallaría en tiempo de arranque antes de que exista `.venv`.

### Dirección de dependencias permitida

```text
launcher/  ───────────►  alchemix.platform  (y stdlib)
src/alchemix/  ───────►  alchemix.platform  (y sus propias deps)
src/alchemix/  ──X────►  launcher/          (PROHIBIDO)
alchemix.platform  ─X─►  terceros / alchemix.* (PROHIBIDO)
```

* **`launcher/detect_hardware.py` ya no existe:** toda la detección de hardware vive únicamente en `src/alchemix/platform/hardware.py`.
* Ningún módulo bajo `src/alchemix/` puede importar `launcher` ni `launcher.*`.

### Triple protección determinista

La frontera de imports se verifica de forma automática en **tres capas independientes** usando AST (`ast.parse` + resolución de imports relativos y absolutos):

| Capa | Ubicación | Qué comprueba y cuándo se ejecuta |
| :--- | :--- | :--- |
| **1. Test guardián AST** | `tests/unit/platform/test_hardware.py` | Valida el repositorio real (`test_repo_stdlib_boundary_passes`), verifica casos negativos aislados en `tmp_path` (import de terceros en `platform/`, import de `alchemix.core` en `platform/`, import no-stdlib en `src/alchemix/__init__.py`, import de `launcher` desde `src/alchemix/`, import de terceros en `launcher/`) y comprueba el CLI (`test_build_local_cli_check_stdlib_boundary_exits_zero`). |
| **2. Validador en el builder** | `scripts/build_local.py` (`validate_platform_stdlib_boundary`) | Disponible como comando independiente (`python scripts/build_local.py --check-stdlib-boundary`) y ejecutado obligatoriamente mediante `_assert_stdlib_boundary()` al inicio de `build_release_archive()` y `build_native_artifact()`. |
| **3. Puerta explícita en CI/Release** | `.github/workflows/release.yml` | El paso **`Verify stdlib import boundary`** ejecuta `python scripts/build_local.py --check-stdlib-boundary` en cada SO de la matriz (Windows, Linux, macOS) **antes** de compilar el instalador nativo. |

Las reglas exactas verificadas por `validate_platform_stdlib_boundary()` son:
* `src/alchemix/__init__.py` y `src/alchemix/platform/**/*.py` solo importan stdlib o `alchemix.platform.*`.
* `launcher/**/*.py` solo importa stdlib, `launcher.*` o `alchemix.platform.*`.
* Ningún archivo bajo `src/alchemix/` importa `launcher` ni `launcher.*`.

---

## 3. Flujo completo paso a paso del Proceso 0

```mermaid
flowchart TD
    A["Inicio: launcher/entrypoint.py:main()"] --> B["Resolver data_dir y config_dir por SO"]
    B --> C["sync_payload_to_dir (preserva models, config.json, .venv, uv)"]
    C --> D{"enable_diagnostic_logs != false en config_dir/config.json?"}
    D -- "Sí" --> E["Podar a MAX_LOG_FILES - 1 (4) y abrir alchemix_*.log"]
    D -- "No" --> F["log_handler = None (0 I/O)"]
    E --> G["find_uv_executable(payload_dir, app_dir)"]
    F --> G
    G --> H["bootstrap_environment (ventana diferida 0.35 s)"]
    H --> I{"Existe .venv + Python y SHA-256 de uv.lock coincide?"}
    I -- "Sí (fast-path)" --> J["Omitir detect_hardware(), uv sync y smoke test"]
    I -- "No (primera vez o lock cambiado)" --> K["detect_hardware(), uv python install, uv sync y guardar hash"]
    K --> L["Smoke test post-sync (30 s)"]
    L -- "env_corrupt" --> M["Reinstalar paquete o recrear .venv si es seguro"]
    M --> N{"Smoke test OK?"}
    L -- "device_unavailable" --> O["Degradar a cpu, re-sincronizar y marcar degraded=True"]
    L -- "OK" --> P["Cerrar handler de log (detach_file_handler)"]
    N -- "Sí" --> P
    N -- "No (env_corrupt / unknown)" --> Z["Registrar error, mostrar diálogo fatal y salir != 0"]
    O --> P
    J --> P
    P --> Q["Lanzar Proceso 1 (ALCHEMIX_LOG_PATH y perfil opcional)"]
    Q --> R{"exit_code == 0?"}
    R -- "Sí" --> S["Salida limpia (0)"]
    R -- "No" --> T["Reabrir log en append (si activo)"]
    T --> U{"Fallo temprano (elapsed menor a 15.0 s)?"}
    U -- "No (fallo tardío)" --> Z
    U -- "Sí (1 único reintento)" --> V["bootstrap_environment(force_recreate=True) con guarda de ruta"]
    V --> W["detach_file_handler() y relanzar Proceso 1"]
    W --> X{"retry_code == 0?"}
    X -- "Sí" --> S
    X -- "No" --> Z
```

### 3.1 Resolución de `data_dir` y `config_dir` por SO

`alchemix.platform.logging_base` distingue estrictamente el directorio de configuración (`config_dir`) del directorio de datos (`data_dir`):

| SO | `get_managed_config_dir()` (`config.json`) | `get_managed_data_dir()` (`app/`, `.venv/`, `uv/`, `models/`, `logs/`) |
| :--- | :--- | :--- |
| **Windows** | `%APPDATA%\Alchemix` *(fallback `~/AppData/Roaming/Alchemix`)* | `%LOCALAPPDATA%\Alchemix` *(fallback `~/AppData/Local/Alchemix`)* |
| **macOS** | `~/Library/Application Support/Alchemix` | `~/Library/Application Support/Alchemix` |
| **Linux** | `$XDG_CONFIG_HOME/alchemix` *(fallback `~/.config/alchemix`)* | `$XDG_DATA_HOME/alchemix` *(fallback `~/.local/share/alchemix`)* |

**Por qué es crítico distinguirlos:** en Windows y Linux, `config_dir` y `data_dir` apuntan a carpetas distintas. Si el Proceso 0 buscara `config.json` dentro de `data_dir`, ignoraría la preferencia real del usuario (por ejemplo `enable_diagnostic_logs: false`). Por eso `entrypoint.py` pasa explícitamente `config_path=get_managed_config_dir() / "config.json"` a `open_bootstrap_log_if_enabled()`. *(Cuando `open_bootstrap_log_if_enabled` se llama sin `config_path`, comprueba primero `get_managed_config_dir() / "config.json"` y solo hace fallback a `data_dir / "config.json"` si el primero no existe.)*

### 3.2 Sincronización `payload → app/` y localización de `uv`

1. **`resolve_payload_dir()`:** cuando la app corre congelada (`sys._MEIPASS`), devuelve `<_MEIPASS>/payload` si existe; en desarrollo devuelve la raíz del repositorio.
2. **`sync_payload_to_dir(payload_dir, app_dir)`:** si `src_root == dst_root` no hace nada. En caso contrario copia cada entrada hacia `<data_dir>/app` respetando:
   * **`PRESERVED_DATA_ITEMS = {"models", "config.json", ".venv", "uv"}`**: nunca se copian, sobrescriben ni eliminan durante la sincronización.
   * **`_copy_writable()`**: añade permiso de escritura del usuario (`stat.S_IWUSR`) antes y después de `shutil.copy2` para evitar fallos cuando `_MEIPASS` contiene archivos de solo lectura.
3. **`find_uv_executable()`:** busca `uv.exe`/`uv` (Windows) o `uv` (POSIX) en este orden: `search_dirs` (`payload_dir`, `app_dir`), `sys._MEIPASS`, directorio del ejecutable actual, `<exe_parent>/bin` y finalmente `PATH` (`shutil.which`). Si no lo encuentra, lanza `FileNotFoundError`.

### 3.3 Arranque optimista (*fast-path*) por hash SHA-256 de `uv.lock`

En `bootstrap_environment()`, el Proceso 0 evalúa primero el estado del entorno:

* Calcula `lock_hash = compute_file_sha256(app_dir / "uv.lock")` (lectura por bloques de 64 KiB).
* Lee `<data_dir>/.venv/.alchemix_lock_hash` (`LOCK_HASH_FILENAME`), si existe.
* Calcula `needs_sync = not (venv_dir.exists() and venv_python.exists() and stored_hash == lock_hash)`.

#### Camino rápido (`needs_sync == False` y `force_recreate == False`)

* **No** ejecuta `detect_hardware()`.
* **No** ejecuta `uv python install` ni `uv sync`.
* **No** ejecuta el *smoke test* previo.
* Devuelve inmediatamente `BootstrapResult(venv_dir=..., python_path=..., backend=None, requested_backend=None, synced=False, degraded=False, lock_hash=lock_hash, hardware_profile=profile)`.

#### Camino de provisión o actualización (`needs_sync == True` o `force_recreate == True`)

1. Obtiene el perfil de hardware (reutiliza `profile` si se pasó; si no, llama a `detect_hardware()`).
2. Aísla completamente `uv` respecto al entorno del sistema exportando estas variables al subproceso de sincronización:
   * `UV_PROJECT_ENVIRONMENT = <data_dir>/.venv`
   * `UV_PYTHON_INSTALL_DIR = <data_dir>/uv/python`
   * `UV_CACHE_DIR = <data_dir>/uv/cache`
3. Si falta el ejecutable Python del virtualenv (`Scripts/python.exe` en Windows, `bin/python` en POSIX), ejecuta `uv python install 3.12` (`DEFAULT_PYTHON_VERSION`).
4. Ejecuta `uv sync --frozen --no-default-groups --extra <backend>` con el backend recomendado (o `backend_override`).
5. Tras un `uv sync` exitoso, guarda `lock_hash` en `<data_dir>/.venv/.alchemix_lock_hash`.
6. Ejecuta el ***smoke test* post-sync** (`_run_default_smoke_test`, timeout `30 s`), que importa `torch`, imprime el marcador `__ALCHEMIX_STAGE__=DEVICE` y verifica disponibilidad del dispositivo del backend solicitado (`cuda`/`rocm`, `xpu`, `macos` MPS o `cpu`):
   * **`env_corrupt`** (fallo antes del marcador, p. ej. librería o atributo corrupto): si `_extract_corrupt_package_name()` identifica un paquete válido, intenta primero `uv sync --reinstall-package <paquete>`; si falla o persiste corrupto y `_is_safe_managed_venv()` lo autoriza, elimina y recrea `.venv`, vuelve a sincronizar y repite el *smoke test*. Si sigue fallando en `env_corrupt` o `unknown`, eleva `RuntimeError` con extracto redactado de stderr.
   * **`device_unavailable`** (fallo tras el marcador, p. ej. driver/GPU no accesible para el backend solicitado): aplica `fallback_backend()` (degrada a `cpu`), re-sincroniza con `--extra cpu`, repite el *smoke test* y marca `degraded=True`.

### 3.4 Recuperación reactiva (máximo 1 reintento)

Como el *fast-path* omite el *smoke test* previo, la verificación real ocurre al lanzar Proceso 1 (`<venv_python> -m alchemix.app` con `cwd=app_dir` y `windows_subprocess_kwargs()` para ocultar consolas en Windows):

1. Si Proceso 1 devuelve `0`: salida limpia.
2. Si Proceso 1 devuelve código distinto de `0`, `entrypoint.py` reabre el archivo de log en modo `"a"` (si el logging está activo) y evalúa `is_early_startup_failure(exit_code, elapsed)`:
   * Regla exacta: **`exit_code != 0 and elapsed < EARLY_EXIT_RECOVERY_THRESHOLD_SEC`**, donde `EARLY_EXIT_RECOVERY_THRESHOLD_SEC = 15.0` segundos.
3. **Fallo tardío (`elapsed >= 15.0 s`):** se asume que el entorno `.venv` es válido y el fallo ocurrió en tiempo de ejecución posterior; **no** se recrea `.venv`. Se registra el error y se muestra `_show_fatal_error()` (diálogo Win32 `MessageBoxW` en Windows, `stderr` en otros SO) con la ruta del log o la nota `"Diagnostic logs are disabled."`.
4. **Fallo temprano (`elapsed < 15.0 s`):** se ejecuta **exactamente un reintento** llamando a `bootstrap_environment(..., force_recreate=True)` mientras `BootstrapStatusWindow` muestra `"Repairing Alchemix environment..."`.
   * **Guardia de seguridad antes de borrar `.venv`:** `_is_safe_managed_venv(venv_dir, target_data_dir)` exige que `venv_dir.name == ".venv"`, no sea enlace simbólico (`is_symlink()`) ni junction (`is_junction()`), y que tanto `venv_dir.parent.resolve()` como `venv_dir.resolve()` coincidan exactamente con `target_data_dir.resolve()` y `target_data_dir.resolve() / ".venv"`. Si no se cumple, aborta lanzando `RuntimeError` sin borrar nada.
5. Antes del segundo lanzamiento de Proceso 1 se vuelve a cerrar el `FileHandler` (`detach_file_handler`).
6. Si el segundo intento vuelve a fallar (cualquier código distinto de `0`), **no** entra en bucle: registra el error fatal, muestra `_show_fatal_error()` y retorna `retry_code`.
7. Cualquier excepción no controlada en `main()` se captura, se registra con traceback (reabriendo el log en `"a"` si hace falta), se presenta al usuario y devuelve `1`; el bloque `finally` asegura que ningún `FileHandler` quede abierto.

---

## 4. Archivo único de log por sesión (`Proceso 0 → Proceso 1 → Proceso 2`)

Cada ejecución de **Alchemix** produce **un único archivo** `alchemix_YYYY-MM-DD_HH-MM-SS_ffffff.log` en `<data_dir>/logs/` (o **0 archivos** si `enable_diagnostic_logs` es `false`).

```mermaid
sequenceDiagram
    participant P0 as Proceso 0 (launcher)
    participant FS as "<data_dir>/logs/alchemix_*.log"
    participant P1 as Proceso 1 (alchemix.app)
    participant P2 as Proceso 2 (worker spawn)

    P0->>P0: Leer config_dir/config.json (enable_diagnostic_logs)
    alt Logging habilitado
        P0->>FS: Podar a 4 logs antiguos y abrir 1 archivo nuevo (mode="a")
        P0->>FS: Escribir trazas de sync y bootstrap
        P0->>P0: detach_file_handler() (flush + close, evita bloqueo en Windows)
        P0->>P1: Spawn con ALCHEMIX_LOG_PATH=<ruta>
        P1->>P1: resolve_session_log_path(logs_dir) valida ruta segura
        P1->>FS: DiagnosticLogManager continúa en mode="a" (sin podar ni crear otro)
        P1->>FS: Escribir cabecera de sesión + eventos API/startup/jobs
        P1->>P2: Spawn con kwarg log_path=<ruta>
        P2->>FS: attach_subprocess_file_handler(mode="a")
        P2->>P2: detach_subprocess_file_handler() en finally
        P1->>P1: diagnostic_logger.close()
        opt P1 termina con exit_code != 0
            P0->>FS: attach_file_handler(mode="a") para error/reintento
            P0->>P0: detach_file_handler() antes de relanzar o salir
        end
    else enable_diagnostic_logs == false
        P0->>P1: Spawn sin ALCHEMIX_LOG_PATH (0 archivos, 0 I/O)
    end
```

### Invariantes de seguridad y consistencia

* **Cero I/O cuando está deshabilitado:** `is_diagnostic_logging_enabled(cfg_path)` devuelve `False` solo cuando `config.json` declara explícitamente `"enable_diagnostic_logs": false`. Si el archivo no existe, omite la clave o es inválido/ilegible, adopta `True` por defecto. Cuando es `False`, `build_app_env()` además elimina `ALCHEMIX_LOG_PATH` si viniera heredada.
* **Rotación exacta sin doble poda:** Proceso 0 poda a `MAX_LOG_FILES - 1` (`4`) antes de crear el archivo de sesión, de modo que al finalizar haya como máximo `MAX_LOG_FILES = 5` archivos. Proceso 1 recibe `existing_log_path` y **omite** `prune_old_logs()` y `next_log_path()`.
* **Prevención de bloqueos en Windows:** `entrypoint.py` **siempre** ejecuta `detach_file_handler()` (elimina del logger, `flush()` y `close()`) antes de iniciar Proceso 1, y solo lo reabre en modo `"a"` si Proceso 1 devuelve error o salta una excepción.
* **Validación de `ALCHEMIX_LOG_PATH` en Proceso 1:** `resolve_session_log_path(logs_dir)` (`src/alchemix/app.py`) solo acepta la ruta heredada si:
  1. No está vacía.
  2. No es un enlace simbólico (`raw_path.is_symlink()` es `False`).
  3. Resuelta (`Path.resolve()`), permanece dentro de `logs_dir.resolve()` (`is_relative_to`).
  4. Si existe, es un fichero regular (`is_file()`).
  5. Su nombre empieza por `alchemix_` y termina por `.log`.
  
  Si falla cualquier comprobación, la ignora con un *warning* y Proceso 1 genera su propio archivo único seguro en `logs_dir`.
* **Propagación a Proceso 2:** `JobManager.start_job()` (`src/alchemix/core/jobs.py`) pasa `log_path` al worker `spawn` (`_subprocess_worker_entry`) únicamente cuando `diagnostic_logger` está activo y tiene ruta. El worker usa `attach_subprocess_file_handler()` en modo `"a"` sobre los loggers `("alchemix", "audio_separator", "separator")` y lo cierra con `detach_subprocess_file_handler()` en `finally`.
* **Redacción estricta:** todos los handlers creados con `attach_file_handler()` aplican `SecretRedactingFilter` y `RedactingFormatter` para ocultar tokens (`token=`, `X-Session-Token`, `Authorization`).

---

## 5. Paso de `ALCHEMIX_HARDWARE_PROFILE` y ejecución standalone

`build_app_env(base_env, result, log_path)` controla la transferencia de contexto de hardware desde Proceso 0 hacia Proceso 1:

* **Tras sync o reparación (`result.hardware_profile is not None`):** serializa el perfil con `result.hardware_profile.to_json()` y lo exporta en **`ALCHEMIX_HARDWARE_PROFILE`** (`HARDWARE_PROFILE_ENV_VAR`). Proceso 1 reutiliza ese JSON directamente y evita sondear GPU/RAM dos veces.
* **En el *fast-path* (`result.hardware_profile is None`):** elimina explícitamente `ALCHEMIX_HARDWARE_PROFILE` del entorno hijo (`env.pop(...)`) para evitar que sobreviva un perfil obsoleto heredado del proceso padre.
* **En Proceso 1 (`src/alchemix/core/runtime_backend.py`):** `get_cached_hardware_profile()` usa un lock y caché en memoria del proceso:
  1. Si ya hay perfil cacheado, lo devuelve.
  2. Si `ALCHEMIX_HARDWARE_PROFILE` existe y es JSON válido (`HardwareProfile.from_json`), lo cachea y devuelve **sin** llamar a `detect_hardware()`.
  3. Si la variable falta (ejecución standalone en IDE o *fast-path*) o el JSON es corrupto (emite warning y lo ignora), invoca `detect_hardware()` de forma autónoma y cachea el resultado.

---

## 6. Guía rápida de verificación y desarrollo local

### Comprobar la barrera 100 % stdlib

```bash
python scripts/build_local.py --check-stdlib-boundary
```

Debe imprimir `OK: Stdlib import boundary check passed.` y terminar con código `0`.

### Ejecutar las pruebas de plataforma y launcher

```bash
uv run --no-sync pytest tests/unit/platform/ tests/launcher/ -v
```

* `tests/unit/platform/` contiene las reglas de hardware, serialización JSON, el test guardián AST y las primitivas de logging/redacción/rotación.
* `tests/launcher/` cubre `bootstrap_environment` (*fast-path*, sync, degradación, guardias de seguridad) y `entrypoint` (sincronización de *payload*, entorno hijo, log único y recuperación reactiva).
* Para comprobar también la continuación del log en Proceso 1/2: `uv run --no-sync pytest tests/unit/core/test_logging_utils.py -v`.

### Depurar Proceso 1 sin el launcher (PyCharm / terminal)

El paquete `alchemix` es totalmente autónomo:

1. Configura el intérprete al virtualenv activo (p. ej. `.venv/Scripts/python.exe` o `.venv/bin/python`).
2. Ejecuta el módulo **`alchemix.app`** (`python -m alchemix.app`).
3. En este modo standalone, `get_cached_hardware_profile()` detecta el hardware localmente y `DiagnosticLogManager` crea un único archivo `alchemix_*.log` en `<data_dir>/logs/` (si `enable_diagnostic_logs` está activo).
4. Variables útiles para depuración local:
   * `ALCHEMIX_DEV_URL=http://127.0.0.1:5173` — abre `pywebview` apuntando a Vite HMR con DevTools habilitados.
   * `ALCHEMIX_BACKEND_OVERRIDE=<cuda|rocm|xpu|macos|cpu>` — fuerza temporalmente el backend efectivo sin modificar `config.json`.

### Probar el Proceso 0 en local

```bash
# Ejecutar el entrypoint en modo desarrollo (payload = raíz del repo)
python -m launcher.entrypoint

# Empaquetar artefacto nativo validando barrera stdlib y límite < 80 MB
uv run --only-group packaging python scripts/build_local.py --format native --uv-binary <ruta-a-uv> --output-dir dist
```

### Checklist antes de editar `src/alchemix/platform/`

* ¿El código usa **únicamente** módulos de la biblioteca estándar de Python y `alchemix.platform.*`?
* ¿Evita importar otros subpaquetes de `alchemix` (`core`, `api`, `engines`, `installer`, `tasks`) y librerías de terceros?
* ¿Pasan `python scripts/build_local.py --check-stdlib-boundary` y `uv run --no-sync pytest tests/unit/platform/ tests/launcher/ -v`?
