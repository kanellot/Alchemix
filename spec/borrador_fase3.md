---
doc_id: DRAFT-F3
version: "0.1.1"
status: "draft"
last_updated: "2026-12-27"
---

# Borrador de Discusión — Fase 3 (Fine-Tuning y Fixes UI/App)

> **ESTADO: SUPERADO / HISTÓRICO**
> La reconversión de la UI de **Fase 3** a **SVG vectorial nativo + motor WebGL 3-Pass *event-driven*** (Opción A, 0 % GPU en reposo y 0 *tiling*) ya fue **completada**, sustituyendo las antiguas 15 losetas raster PNG/WebP descritas en el diagnóstico histórico siguiente. Para el contrato vigente consultar [spec/ADRs.md](./ADRs.md) (`ADR-011`), [spec/arquitectura_software.md](./arquitectura_software.md) (`SPEC-ARCH`) y [docs/developers/ui_design_reference.md](../docs/developers/ui_design_reference.md) (`DOC-DEV-UI`).

> **Propósito:** Documento vivo de trabajo para anotar todas las observaciones, diagnósticos y decisiones que discutamos durante **Fase 3** antes de aplicar cambios en el código.

---

## 1. Diagnóstico Inicial — Diferencias entre App Actual y Mockups de `pruebas de diseño UI/`

### Resolución de los mockups originales vs. bake actual
* **Mockups originales (`pruebas de diseño UI/mockups_bg2/`):** Renderizados a **`1440×860`** (no 1080p) mediante WebGL 3-Pass en vivo sobre toda la ventana continua, sin mosaico (*tiling*).
* **Bake actual (`frontend/public/assets/ui/`):** Precocinado a `2×` HiDPI (`stone_bg_tile.webp` `1024×1024`, `parchment_card_9s.png` `880×520`, etc.), pensado para carga en `0 ms` sin WebGL en runtime (`ADR-011`).

### Causas detectadas del problema actual del fondo en TV 4K
1. **Recuadros repetidos con marcas oscuras en cruz:**
   * `ui_graphics/shaders/stone_sculpt_pass.glsl` (líneas 51–54), cuando `elemType == 0`, esculpe siempre un borde hundido de 5 px alrededor del lienzo (diseñado para el marco exterior de toda la ventana, no para una loseta).
   * `ui_graphics/shaders/stone_lighting_pass.glsl` (línea 87) aplica una viñeta oscura en las 4 esquinas (`1.0 - dot(uv - 0.5, uv - 0.5) * 0.18`).
   * Al mezclar bordes por *offset* en `stone_bg_tile.webp`, el borde negro de 5 px aparece como marcas en cruz en los 4 lados de cada loseta repetida.
2. **Fondo mucho más oscuro que el catálogo:**
   * `frontend/src/styles/theme-bg2.css` (líneas 66–68) aplica un `radial-gradient(..., rgba(7, 11, 11, 0.94) 75%)` encima de `stone_bg_tile.webp` que no existía en los mockups originales.
3. **Otros desajustes visuales observados en Onboarding (`02`):**
   * Cabecera y pie sin losa continua de piedra cincelada de extremo a extremo.
   * Los 3 pergaminos usan el mismo `parchment_card_9s.png` (en el catálogo tienen 3 rasgados distintos `idx 0/1/2`) y el sello de lacre queda pegado al borde enrollado derecho.
   * `Espacio libre: —` pendiente de mostrar el dato real de disco.

---

## 2. Plan de Reconversión UI — Fase 3 (`F3.2`: De Mapas de Bits a Vectorial / Procedural sin Mosaicos)

### 2.1. Aclaración Técnica Clave (Fidelidad 100 % idéntica a los mockups en 720p–4K)

Al analizar exactamente cómo se generaron los mockups de `pruebas de diseño UI/`, el sistema visual BG2 se compone de **dos capas distintas**:

1. **Pergaminos rasgados (3 variantes `idx 0/1/2`), filtro de tinta `#bg2-ink-bleed`, barras de mármol rojo (`04`) y azul (`08`), sellos de lacre e iconos a pluma:**
   * En los mockups originales **ya eran 100 % SVG vectorial**.
   * Pasarlos de PNG/WebP a **SVG vectorial nativo** en el frontend reproduce **al 100 % el aspecto exacto de los mockups** a cualquier resolución (720p, 1080p, 4K, 8K) con coste prácticamente cero y peso `< 30 KB`.
2. **Piedra tallada 3D (fondo continuo, cabecera/pie de extremo a extremo, paneles, botones hundidos/ornamentados y losas modales):**
   * En los mockups originales **no era SVG**, sino un **shader procedural WebGL de 3 pases** (`stone_rock_pass.glsl`, `stone_sculpt_pass.glsl`, `stone_lighting_pass.glsl`) que se ejecutaba **1 sola vez al abrir, cambiar de vista o redimensionar** (0 bucles de animación, **0 % uso de GPU en reposo**).
   * **Matiz honesto:** un SVG puro (`feTurbulence` + `feDiffuseLighting`) **no puede replicar exactamente** las fisuras *domain-warped* ni el *self-shadowing* de 6 pasos del shader WebGL, y además los filtros SVG a pantalla completa en 4K consumen bastante CPU en cada repintado.

### 2.2. Comparativa de Estrategias para Fase 3

| Criterio | **Opción A (Recomendada): SVG Vectorial + WebGL 3-Pass *Event-Driven*** | **Opción B: 100 % SVG Puro (sin WebGL)** |
| :--- | :--- | :--- |
| **Fidelidad respecto a los mockups** | **100 % idéntico píxel por píxel** (mismo motor que `pruebas de diseño UI/`) | **Aproximado** en la piedra (pergaminos/mármol/iconos sí son idénticos) |
| **Adaptación 720p → 4K sin mosaicos** | **Perfecta** (renderiza a la resolución y DPR exactos de la ventana, 0 tiling) | **Perfecta** (0 tiling) |
| **Consumo en el equipo del usuario** | **0 % GPU en reposo** (solo < 5 ms al abrir/redimensionar/cambiar vista; nunca compite con la inferencia de audio) | **Alto en CPU** al repintar filtros SVG `feTurbulence` sobre 3840×2160 |
| **Fallback sin GPU / WebGL** | Automático a CSS + SVG plano limpio si el equipo no soporta WebGL | Nativo |
| **Impacto en `ADR-011` y build** | Elimina los 15 raster PNG/WebP (`~1.94 MB`) y Playwright del pipeline; el código fuente de `ui_graphics/` se empaqueta directamente en el bundle Vite (`~25 KB`) | Elimina los raster y WebGL; requiere reescribir la piedra en filtros SVG desde cero |

---

### 2.3. Plan de Implementación Propuesto para Fase 3 (`F3.2` — Opción A Recomendada)

Si confirmas la **Opción A (SVG vectorial nativo + WebGL 3-Pass *event-driven*, 0 % GPU en reposo)**, el trabajo se divide en 5 pasos atómicos:

1. **Paso 1 — Actualización documental (`Specs Agent`, `ADR-011` / `DOC-DEV-UI`):**
   * Enmendar `ADR-011` (nueva versión `0.1.2` o adenda en `ADRs.md` + `DOC-DEV-UI`) sustituyendo los 15 mapas de bits precocinados por **renderizado vectorial SVG nativo + motor WebGL 3-Pass *event-driven*** (sin mosaicos, 0 % GPU en reposo, sin Playwright obligatorio para assets).
2. **Paso 2 — Motor gráfico ligero en `frontend/src/graphics/` (`Worker`):**
   * Integrar directamente desde `ui_graphics/` (ya migrado de `pruebas de diseño UI/`):
     * **`svgRenderer.ts`:** inyecta el SVG vectorial en vivo de pergaminos (3 variantes `idx 0/1/2` con bordes rasgados exactos), filtro `#bg2-ink-bleed`, barras de mármol rojo (`04`) y azul (`08`) e iconos a pluma.
     * **`stoneWebGL.ts`:** puerto TypeScript limpio del motor WebGL 3-Pass de `pruebas de diseño UI/bg2-svg-defs.js` que lee los rectángulos reales del DOM (`getBoundingClientRect()`) y renderiza el lienzo continuo **solo bajo demanda** (al montar vista, cambiar modal, pulsar botón o redimensionar con *debounce* — 0 `requestAnimationFrame` en reposo), con fallback CSS automático si WebGL no está disponible.
3. **Paso 3 — Adaptación de estilos y componentes (`frontend/src/styles/theme-bg2.css` y `frontend/src/ui/*`):**
   * Eliminar las referencias a los 15 `.png`/`.webp` y quitar el `radial-gradient` oscuro de `body` que oscurecía el fondo.
   * Restaurar las clases exactas de `pruebas de diseño UI/theme-bg2.css` (barra superior e inferior de piedra continua de extremo a extremo, biseles tallados, sellos de lacre con margen correcto y 3 pergaminos con `idx 0/1/2`).
   * Conectar también el cálculo real de `Espacio libre` en `OnboardingWizard.ts` (`POST /api/v1/models/plan`).
4. **Paso 4 — Limpieza del pipeline y CI (`scripts/`, `frontend/public/assets/ui/`, `.github/workflows/`):**
   * Eliminar los 15 mapas de bits precocinados de `frontend/public/assets/ui/` (ahorrando ~1.94 MB en el repo).
   * Simplificar `scripts/bake_ui_assets.py` (o sustituirlo por un validador ligero de integridad de shaders/SVG sin Playwright) y actualizar `scripts/build_local.py` y `ci.yml` / `release.yml`.
5. **Paso 5 — Auditoría, Tests y Validación Visual en TV 4K + 1080p:**
   * Actualizar `tests/unit/test_f1_5_ui_bake.py` y `tests/integration/test_f2_1_e2e_flow.py`.
   * Recompilar `frontend/dist/`, abrir `.venv\Scripts\python.exe -m alchemix.app` en tu TV 4K y verificar paridad 100 % con las 10 capturas del catálogo (tanto a 4K como redimensionando a ventana pequeña).

---

### 2.4. Decisiones Confirmadas por el Usuario (`F3.1`)

1. **Requisito estricto de fidelidad visual:** La interfaz de la aplicación debe ser **100 % idéntica a los mockups del catálogo** en cualquier resolución (desde ventanas **720p** hasta televisores **4K**), con **cero mosaicos (*tiling*)** ni oscurecimiento artificial del fondo.
2. **Estrategia gráfica confirmada — Opción A (SVG Vectorial Nativo + WebGL 3-Pass *Event-Driven*):**
   * **SVG vectorial nativo** para los 3 pergaminos rasgados (`idx 0/1/2`), filtro de tinta `#bg2-ink-bleed`, barras de mármol rojo (`04`) y azul (`08`), sellos de lacre e iconos grabados a pluma.
   * **WebGL 3-Pass *event-driven*** para la piedra tallada 3D continua (fondo, cabecera/pie de extremo a extremo, paneles, botones y losas modales), renderizando 1 solo fotograma ante eventos (montaje, cambio de vista/modal, pulsación o redimensionamiento con *debounce*), **0 % uso de GPU en reposo** y **fallback automático a CSS** si WebGL no está disponible.
   * **Pipeline ligero:** Eliminación de las 15 losetas raster PNG/WebP (`~1.94 MB`); `scripts/bake_ui_assets.py` exporta iconos SVG + `bake_manifest.json` (`mode: "vector_svg_and_webgl"`) y mantiene `--check` `< 0.1 s` sin Playwright.
3. **Política de nomenclatura confirmada:** Eliminación completa del nombre comercial anterior de la franquicia RPG clásica y sustitución uniforme por **«RPG de finales de los 90»** (y *late-90s RPG* en comentarios en inglés) en toda la documentación (`spec/`, `docs/`) y comentarios de código fuente (sin modificar la carpeta histórica `pruebas de diseño UI/`).
4. **Alcance incluido en el mismo lote `F3.1`:** Conexión del valor real de **`Espacio libre`** en `OnboardingWizard.ts` (`POST /api/v1/models/plan`) y actualización documental (adenda en `ADR-011` y `DOC-DEV-UI`).
