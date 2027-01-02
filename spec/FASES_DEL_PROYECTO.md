---
doc_id: SPEC-PHASES
version: "0.1.3"
spec_series: "0.1"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2027-01-02"
---

# Fases del Proyecto — Alchemix

> **Propósito del documento:** Definir formalmente las fases de desarrollo de **Alchemix**, sus objetivos, entregables y puertas de control (*gates*) antes de avanzar a la siguiente fase.

---

## Fase 0 — Investigación, Especificaciones y Arquitectura (Documentación Previa)
* **Objetivo:** Investigar el estado del arte, definir el alcance funcional, cerrar todas las decisiones técnicas y arquitectónicas (incluyendo identidad visual Alchemix estilo BG2 y pipeline de precocinado UI), y establecer el gobierno del proyecto antes de escribir código de producción.
* **Entregables (Serie `0.1.x`):**
  * Estudios base en [Research/](../Research/) (`models.md`, `inference_engines.md`, `audio_engine.md`, `deploy_install.md` — v`0.1.0`).
  * [spec/especificacion_funcional.md](./especificacion_funcional.md) (`SPEC-FUNC` v`0.1.1`).
  * [spec/especificacion_tecnica.md](./especificacion_tecnica.md) (`SPEC-TECH` v`0.1.1`).
  * [spec/arquitectura_software.md](./arquitectura_software.md) (`SPEC-ARCH` v`0.1.1`) con el stack completo.
  * [spec/ADRs.md](./ADRs.md) (`SPEC-ADR` v`0.1.1` — ADR-001 a ADR-011).
  * [docs/developers/ui_design_reference.md](../docs/developers/ui_design_reference.md) (`DOC-DEV-UI` v`0.1.1` — 10 vistas oficiales Alchemix estilo BG2).
  * Orquestación, guardias deterministas y memoria persistente en [.agents/](../.agents/).
* **Gate de cierre:** Revisión y aprobación explícita del usuario + `python .agents/hooks/check_versions.py` en verde + etiqueta Git de cierre de especificaciones.

---

## Fase 1 — Implementación Modular v0.1 (en Hitos y Microlotes)
* **Objetivo:** Implementar la versión de pruebas `v0.1.0` de **Alchemix** siguiendo estrictamente los contratos de `SPEC-TECH`, `SPEC-ARCH` y `DOC-DEV-UI`, dividida en microlotes atómicos ([ROADMAP.md](../.agents/memory/ROADMAP.md)).
* **Ciclo obligatorio por microlote:** `Worker` (código) → `Audit Agent` (auditoría solo lectura) → `Testing Agent` (tests en `tests/`) → `Specs Agent` (documentación en `docs/usuarios/` y `docs/developers/`).
* **Bloques:**
  1. Estructura base (`src/alchemix/`), `pyproject.toml` (`0.1.0`), `config.json` e i18n trilingüe (`cat`/`es`/`en`, orden `CAT | ES | EN`, Español por defecto).
  2. Instalador y Gestor de Motores/Modelos (`Thin Bootstrapper + uv`, detección HW, descargas transaccionales `.part` + SHA-256, almacenamiento atómico por modo).
  3. Motores de Inferencia y Tareas (Acapella, Instrumental, Stems, subproceso Zero-Idle, salida `WAV` numerada).
  4. Gráficos UI precocinados (`ui_graphics/` + pipeline `scripts/bake_ui_assets.py` → `frontend/public/assets/ui/`, `ADR-011`), Frontend Web (`Vite + TS + Web Audio API + wavesurfer.js` core con `stopAll()` global y scroll BG2 en 6+ stems) y ventana nativa (`pywebview`).
  5. Script de build local (`scripts/build_local.py`, integrando precocinado UI) y workflows CI/CD (`ci.yml`, `release.yml`).
* **Gate de cierre:** Suite de tests en verde, auditoría aprobada y `check_versions.py` en verde.

---

## Fase 2 — Pruebas Reales y Estabilización en Windows + RTX 5070
* **Objetivo:** Ejecutar las primeras pruebas de integración y QA real en **Windows + NVIDIA RTX 5070**, validar los flujos de extremo a extremo (onboarding, descarga/reparación atómica de modos, separación de audio y reproductor multipista sincronizado), completar guías base de usuario (`docs/usuarios/`) y desarrollador (`docs/developers/`), y dejar la base estabilizada para el pulido de Fase 3.
* **Gate de cierre:** Validación manual en entorno real Windows + RTX 5070 + suite de tests en verde + `check_versions.py` en verde.

---

## Fase 3 — Pulido Final, Empaquetado Nativo y Primer Alpha Testing (`v0.1.0-alpha.1`)
* **Objetivo:** Consolidar la experiencia de escritorio, el rendimiento, el empaquetado nativo de archivo único y la observabilidad para publicar la primera **prerelease de *alpha testing*** (**`v0.1.0-alpha.1`**) multiplataforma.
* **Hitos y entregables completados/incluidos en Fase 3:**
  * **Reconversión gráfica UI sin mosaicos (`ADR-011`):** Sustitución de las 15 losetas raster por **SVG vectorial nativo + motor WebGL 3-Pass *event-driven*** (720p–4K sin *tiling*, **0 % GPU en reposo**, fallback automático a CSS) y pipeline `scripts/bake_ui_assets.py` en 100 % stdlib (`vector_svg_and_webgl`).
  * **Ventana *frameless*, redimensionado y seguridad de límites (`E07`/`E12`/`E15`/`E31`):** Barra superior integrada con controles BG2 y arrastre `pywebview-drag-region`, inicio maximizado, tiradores invisibles de redimensionado (`WindowResizeHandles.ts` + anchura mínima dinámica) y reconciliación de límites ante suspensión/reanudación y cambios de pantalla en Windows (`src/alchemix/desktop/window_bounds.py` y `window_lifecycle.py`).
  * **Desinstalación limpia completa (`E16`):** Flujo en Ajustes (`06`) y `scripts/uninstall.py` (100 % stdlib) que elimina todos los directorios gestionados protegiendo siempre `output_dir`.
  * **Logs de diagnóstico rotativos (`E17`/`E19`):** Captura en texto plano (`<data_dir>/logs/`, hasta 5 sesiones rotativas, activada por defecto en `0.1.x`) con redacción estricta de tokens y acceso directo desde Ajustes (`06`).
  * **Motor único `PyTorchBackend` (`E25`):** Consolidación en un único backend activo (`audio-separator`, `.ckpt`/`.th`) para las 5 configuraciones (`cuda` `cu130`, `rocm`, `xpu`, `macos` MPS, `cpu` solo `light`), con gating HTTP `409 ERR_MODE_UNSUPPORTED_BY_BACKEND`.
  * **Optimización CPU (`E27`/`E28`):** Desactivación de EcoQoS / *power throttling* en Windows y política dinámica de hilos/afinidad P-core (`core/cpu_tuning.py`).
  * **Empaquetado nativo de archivo único (`E21`):** Thin Bootstrapper `< 80 MiB` por plataforma (`Alchemix-x64-windows.exe` NSIS, `Alchemix-x86_64-linux.AppImage`, `Alchemix-arm64-macos.dmg`) con `uv` empaquetado (`launcher/entrypoint.py` + `scripts/packaging/`).
  * **Identidad visual del ejecutable (`E22`/`E23`):** Icono oficial de caldero dorado (`src/alchemix/assets/alchemix.{ico,icns,png}`) integrado en ventana, barra de tareas/Dock e instaladores (`src/alchemix/desktop/app_icon.py`).
  * **Cierre de *alpha testing*:** Sincronización documental, verificación de licencias y preparación de la prerelease **`v0.1.0-alpha.1`**.
* **Gate de cierre:** Auditoría y tests en verde + `check_versions.py` en verde + validación del release `v0.1.0-alpha.1` (prerelease) + aprobación explícita del usuario.

---

## Fase 4+ — Evolución hacia `v0.2.x` y `v1.0.0` (Futuro)
* **Objetivo:** Incorporar el *feedback* del *alpha testing* multiplataforma (Windows, Linux y macOS), evaluar aceleradores opcionales futuros (p. ej. integración de wheels oficiales AMD ROCm para Windows 11, `cu126`, ONNX/DirectML, OpenVINO o Apple MLX nativo) y planificar en series `0.2.x` / `1.0.0` las funcionalidades fuera de v0.1 (extracción por texto, Audio → MIDI, procesamiento por lotes, gestión avanzada de resultados y carpeta de modelos configurable).
