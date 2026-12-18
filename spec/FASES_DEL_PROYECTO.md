---
doc_id: SPEC-PHASES
version: "0.1.1"
spec_series: "0.1"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2026-12-18"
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

## Fase 2 — Pruebas Reales, Estabilización y Release `v0.1.0`
* **Objetivo:** Ejecutar pruebas en entornos reales (Windows, Linux y macOS), pulir UX y rendimiento, completar guías de usuario (`docs/usuarios/`) y desarrollador (`docs/developers/`), y publicar el primer release de pruebas `v0.1.0` de **Alchemix**.
* **Gate de cierre:** Validación manual en entorno real + aprobación del usuario + tag Git `v0.1.0`.

---

## Fase 3+ — Evolución hacia `v1.0.0` (Futuro)
* **Objetivo:** Incorporar aprendizajes de la serie `0.1.x` y evaluar en nuevas series `0.2.x` / `1.0.0` las funcionalidades reservadas fuera de v0.1 (extracción por texto, Audio → MIDI, procesamiento por lotes, gestión avanzada de resultados y carpeta de modelos).
