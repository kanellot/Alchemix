# Registro Central de Versiones y Trazabilidad — Alchemix

> Mantenido por **Coordinator** y validado deterministamente por `python .agents/hooks/check_versions.py` según [versioning_and_traceability.md](../.agents/rules/versioning_and_traceability.md).

---

## 1. Matriz de Trazabilidad (Aplicación ↔ Especificaciones)

| Serie App | Spec Funcional (`SPEC-FUNC`) | Spec Técnica (`SPEC-TECH`) | Arquitectura (`SPEC-ARCH`) | Decisiones (`SPEC-ADR`) | Fases (`SPEC-PHASES`) | Estado | Git Tag | Fecha |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :---: |
| `0.1.x` | [`0.1.4`](./especificacion_funcional.md) (`approved`) | [`0.1.11`](./especificacion_tecnica.md) (`approved`) | [`0.1.4`](./arquitectura_software.md) (`approved`) | [`0.1.4`](./ADRs.md) (`approved`) | [`0.1.3`](./FASES_DEL_PROYECTO.md) (`approved`) | Fase 0 aprobada v0.1.1; sincronización alfa; idioma SO; desinstalación sin rastros; módulo stdlib `platform`, subpaquete `desktop/` y *thin entrypoint* `app.py` | `spec_v0.1.1` | 2027-01-02 |

---

## 2. Documentación Viva (`docs/`) — Mantenida por Specs Agent

| Doc ID | Audiencia | Archivo | Versión | Serie App | Estado | Última actualización |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: |
| `DOC-USER-INDEX` | Usuarios | [docs/usuarios/README.md](../docs/usuarios/README.md) | `0.1.4` | `0.1.x` | `draft` | 2026-12-29 |
| `DOC-DEV-INDEX` | Desarrolladores | [docs/developers/README.md](../docs/developers/README.md) | `0.1.4` | `0.1.x` | `draft` | 2027-01-02 |
| `DOC-DEV-PROC0` | Desarrolladores | [docs/developers/proceso0_launcher_y_bootstrap.md](../docs/developers/proceso0_launcher_y_bootstrap.md) | `0.1.2` | `0.1.x` | `draft` | 2027-01-02 |
| `DOC-DEV-UI` | Desarrolladores | [docs/developers/ui_design_reference.md](../docs/developers/ui_design_reference.md) | `0.1.7` | `0.1.x` | `approved` | 2027-01-02 |

---

## 3. Documentos de Investigación Base (`Research/`)

| Doc ID | Archivo | Versión | Estado | Usado como base en | Última actualización |
| :--- | :--- | :---: | :--- | :--- | :---: |
| `RES-MODELS` | [models.md](../Research/models.md) | `0.1.0` | `active` | Serie `0.1` | 2026-12-17 |
| `RES-ENGINES` | [inference_engines.md](../Research/inference_engines.md) | `0.1.0` | `active` | Serie `0.1` | 2026-12-17 |
| `RES-AUDIO` | [audio_engine.md](../Research/audio_engine.md) | `0.1.0` | `active` | Serie `0.1` | 2026-12-17 |
| `RES-DEPLOY` | [deploy_install.md](../Research/deploy_install.md) | `0.1.0` | `active` | Serie `0.1` | 2026-12-17 |

---

## 4. Documentos de Orquestación y Gobierno (`.agents/`)

| Doc ID | Archivo | Versión | Estado | Última actualización |
| :--- | :--- | :---: | :--- | :---: |
| `SPEC-ORCH` | [especificacion_de_la_orquestacion.md](../.agents/especificacion_de_la_orquestacion.md) | `0.1.5` | `active` | 2027-01-01 |
| `DRAFT-F3` | [borrador_fase3.md](./borrador_fase3.md) | `0.1.1` | `draft` | 2026-12-27 |

---

## 5. Historial de Hitos de Versionado

* **2026-12-17:** Aprobada y cerrada la documentación base de **Fase 0** en serie `0.1.0` (`SPEC-FUNC`, `SPEC-TECH`, `SPEC-ARCH`, `SPEC-ADR`, `SPEC-PHASES` en `approved`; `SPEC-ORCH` `active`; índices `docs/` y `Research/` en `0.1.0`). Repositorio Git inicializado con commit base y tag **`spec-v0.1.0`**.
* **2026-12-18:** Aprobada y etiquetada como **`spec_v0.1.1`** la actualización completa `0.1.1` (`approved`) de `SPEC-FUNC`, `SPEC-TECH`, `SPEC-ARCH`, `SPEC-ADR` (`ADR-001`–`ADR-011`), `SPEC-PHASES` y `DOC-DEV-UI` (más índices `docs/*/README.md` en `0.1.1`): renombrado oficial a **Alchemix** (`src/alchemix/`), i18n trilingüe (`CAT | ES | EN`, Español por defecto), modos atómicos sin `keep_previous_modes` ni espacio total en `05`, detención global de audio (`stopAll()`), diseño oficial BG2 con 10 capturas actualizadas y pipeline de precocinado build-time (`ui_graphics/` + `scripts/bake_ui_assets.py` + `bake_manifest.json`).
* **2026-12-21:** Actualizado `SPEC-ORCH` a **`0.1.3`** (`active`): consolidada como único método válido la arquitectura binaria de **2 capas** con backlog por épicas (`.agents/memory/backlog/INDEX.md` + `Exx_<modulo>.md` + `ARCHIVE.md` *append-only*), disparadores literales **`ejecutar swarm <ID>`** (secuencial) y **`ejecutar epic <ID>`**, política de reciclaje por épica/caché, `[ROLE_GUARD:<role-id>]` obligatorio en briefs de swarm y actualización de nombre a **Alchemix**.
* **2026-12-22:** Actualizado `SPEC-ORCH` a **`0.1.4`** (`active`): diferenciación explícita entre **épicas operativas (`Exx`)** y **fases de cierre/hito (`Fxx`)** en `backlog/INDEX.md` (contadores `next_epic_id` y `next_phase_id`), incorporación del disparador literal **`ejecutar fase <Fxx>`** y migración de la antigua épica `E05` a **`F03`**.
* **2026-12-23:** Actualizados `SPEC-TECH` y `DOC-DEV-UI` a **`0.1.2`** (`approved` preservado, PATCH — `E07.1`): ventana `frameless=True`, `easy_drag=False` e inicio `maximized=True` sin cambios de esquema en `config.json`, controles de ventana integrados en `TopBar` con región `pywebview-drag-region`, contrato autenticado `/api/v1/system/window/{state,minimize,toggle-maximize,close}` y scrollbar tallado BG2 global.
* **2026-12-23:** Actualizados `SPEC-FUNC` (`0.1.2`), `SPEC-TECH` (`0.1.3`), `DOC-DEV-UI` (`0.1.3`) y `DOC-USER-INDEX` (`0.1.2`) (estados preservados, PATCH — `E16.1`): contrato de desinstalación limpia completa (`scripts/uninstall.py`, `<data_dir>` + `<config_dir>`, protección estricta de `output_dir`, `POST /api/v1/system/uninstall` y confirmación en `SettingsModal`).
* **2026-12-23:** Actualizados `SPEC-TECH` (`0.1.4`) y `DOC-DEV-UI` (`0.1.4`) (`approved` preservado, PATCH — `E17.1`): contrato de logs de diagnóstico rotativos (`enable_diagnostic_logs`, `<data_dir>/logs/`, `MAX_LOG_FILES = 5`, redacción de tokens, endpoints `/api/v1/system/logs/*`, toggle + botón en `SettingsModal`) y alineación de `§4.4` (`--config-dir`, `no_external_python`).
* **2026-12-23:** Actualizados `SPEC-TECH` (`0.1.5`) y `DOC-DEV-UI` (`0.1.5`) (`approved` preservado, PATCH — `E19.1`): `enable_diagnostic_logs` pasa a `true` por defecto en la serie `0.1.x` (ausente/`null` → `true`; `false` explícito se respeta siempre con 0 archivos y 0 I/O).
* **2026-12-23:** Actualizado `SPEC-TECH` (`0.1.6`, `approved` preservado, PATCH — `E17.5`): `§4.5` amplía la cobertura obligatoria de logs a detección de hardware (`detect_hardware.py`), bootstrap del motor (`bootstrap.py`), descarga/verificación/reparación/borrado de modelos (`installer/*`, `routes_models.py`) e higiene de arranque, además de la preservación del handler activo bajo `uvicorn` (`B01`).
* **2026-12-27:** Sincronización de cierre alfa (`F03.1`, PATCH, `status` preservado): `DRAFT-F3` (`0.1.1`, marcado como histórico/superado), `SPEC-PHASES` (`0.1.2`), `SPEC-ADR` (`0.1.2`), `SPEC-ARCH` (`0.1.2`), `SPEC-TECH` (`0.1.7`), `DOC-DEV-INDEX` (`0.1.2`), `DOC-USER-INDEX` (`0.1.3`) y `DOC-DEV-UI` (`0.1.6`); enlaces absolutos locales `file:///` convertidos a relativos y referencias públicas a IDs internos eliminadas.
* **2026-12-29:** Actualizados `SPEC-FUNC` (`0.1.3`) y `SPEC-TECH` (`0.1.8`) (`approved` preservado, PATCH — `E34.1`): autodetección de idioma del SO en primer arranque (`es*`, `ca*`/`cat*`, `en*`, fallback **`"en"`**), normalización de variantes regionales en backend/frontend y prioridad absoluta de `config.json` existente.
* **2026-12-29:** Actualizados `SPEC-FUNC` (`0.1.4`), `SPEC-TECH` (`0.1.9`), `SPEC-ADR` (`0.1.3`) y `DOC-USER-INDEX` (`0.1.4`) (estados preservados, PATCH — `E36.1`): aislamiento de `uv` en `<data_dir>/uv/`, desinstalación completa desde el SO en Windows (`alchemix.nsi`, protegiendo `output_dir` y preservando datos en actualizaciones), limpieza sin rastros en macOS/Linux (`scripts/uninstall.py` + rutas explícitas + `.app`/`.AppImage`), `GET /api/v1/system/platform`, `POST /api/v1/system/open-apps-settings` y guía completa por SO en `docs/usuarios/README.md`.
* **2027-01-01:** Actualizado `SPEC-ORCH` a **`0.1.5`** (`active`): incorporadas `.agents/rules/engineering_standards.md` y `.agents/rules/testing_standards.md`, nuevo relevo secuencial `Worker → Testing Agent → Audit Agent` (para auditar código y tests en una pasada), *circuit-breaker* de 2 rondas + escalado pedagógico ante fricción arquitectónica (`DEC-029`), soporte Vitest en `Testing Agent` y adopción de Conventional Commits + ramas temáticas sobre rama de integración (`DEC-027`).
* **2027-01-01:** Actualizados `SPEC-TECH` (`0.1.10`), `SPEC-ARCH` (`0.1.3`) y `SPEC-ADR` (`0.1.4`) (PATCH, `approved` preservado): nuevo submódulo 100 % stdlib `src/alchemix/platform/` (barrera protegida en tests, `build_local.py` y `release.yml`), eliminación de `launcher/detect_hardware.py`, *fast-path* optimista por hash de `uv.lock` con recuperación reactiva de 1 reintento y archivo único de log por sesión (`ALCHEMIX_LOG_PATH`).
* **2027-01-01:** Creada la guía técnica `DOC-DEV-PROC0` (`0.1.1`, `draft`, `docs/developers/proceso0_launcher_y_bootstrap.md`, condensada a manual breve en tiempo presente) y actualizado `DOC-DEV-INDEX` (`0.1.3`, `draft`) documentando el Proceso 0, la barrera 100 % stdlib de `src/alchemix/platform/` y su triple protección determinista.
* **2027-01-02:** Actualizados `SPEC-TECH` (`0.1.11`), `SPEC-ARCH` (`0.1.4`), `SPEC-PHASES` (`0.1.3`), `DOC-DEV-UI` (`0.1.7`), `DOC-DEV-INDEX` (`0.1.4`) y `DOC-DEV-PROC0` (`0.1.2`) (PATCH, estados preservados): documentación sincronizada con el subpaquete `src/alchemix/desktop/` (`window_bounds.py`, `window_lifecycle.py` / `WindowLifecycleController`, `app_icon.py`), `app.py` como *thin entrypoint*, traslado de `resolve_session_log_path()` a `src/alchemix/core/logging_utils.py` y suite espejo en `tests/unit/desktop/` y `tests/unit/test_app.py`.
