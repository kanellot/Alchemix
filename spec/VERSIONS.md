# Registro Central de Versiones y Trazabilidad — kAudio Studio

> Mantenido por **Coordinator** y validado deterministamente por `python .agents/hooks/check_versions.py` según [versioning_and_traceability.md](../.agents/rules/versioning_and_traceability.md).

---

## 1. Matriz de Trazabilidad (Aplicación ↔ Especificaciones)

| Serie App | Spec Funcional (`SPEC-FUNC`) | Spec Técnica (`SPEC-TECH`) | Arquitectura (`SPEC-ARCH`) | Decisiones (`SPEC-ADR`) | Fases (`SPEC-PHASES`) | Estado | Git Tag | Fecha |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :---: |
| `0.1.x` | [`0.1.0`](./especificacion_funcional.md) (`approved`) | [`0.1.0`](./especificacion_tecnica.md) (`approved`) | [`0.1.0`](./arquitectura_software.md) (`approved`) | [`0.1.0`](./ADRs.md) (`approved`) | [`0.1.0`](./FASES_DEL_PROYECTO.md) (`approved`) | Fase 0 aprobada (lista para Fase 1) | `spec-v0.1.0` | 2026-12-17 |

---

## 2. Documentación Viva (`docs/`) — Mantenida por Specs Agent

| Doc ID | Audiencia | Archivo | Versión | Serie App | Estado | Última actualización |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: |
| `DOC-USER-INDEX` | Usuarios | [docs/usuarios/README.md](../docs/usuarios/README.md) | `0.1.0` | `0.1.x` | `draft` | 2026-12-17 |
| `DOC-DEV-INDEX` | Desarrolladores | [docs/developers/README.md](../docs/developers/README.md) | `0.1.0` | `0.1.x` | `draft` | 2026-12-17 |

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
| `SPEC-ORCH` | [especificacion_de_la_orquestacion.md](../.agents/especificacion_de_la_orquestacion.md) | `0.1.0` | `active` | 2026-12-17 |

---

## 5. Historial de Hitos de Versionado

* **2026-12-17:** Aprobada y cerrada la documentación base de **Fase 0** en serie `0.1.0` (`SPEC-FUNC`, `SPEC-TECH`, `SPEC-ARCH`, `SPEC-ADR`, `SPEC-PHASES` en `approved`; `SPEC-ORCH` `active`; índices `docs/` y `Research/` en `0.1.0`). Repositorio Git inicializado con commit base y tag **`spec-v0.1.0`**.
