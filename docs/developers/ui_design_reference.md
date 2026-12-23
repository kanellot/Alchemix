---
doc_id: DOC-DEV-UI
version: "0.1.5"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2026-12-23"
---

# Referencia Oficial de Diseño UI — Alchemix (v0.1.5)

> **Propósito:** Fuente de verdad visual de **Alchemix** (estilo **RPG de finales de los 90** — piedra tallada, pergamino envejecido con tinta rojiza/sepia, jerarquía metálica Oro Luminoso vs. Plata Bruñida y barras de mármol veteado) para implementar el módulo de interfaz de usuario (`F1.5`: `FastAPI` + `pywebview` + Vite/TS + `wavesurfer.js` + assets precocinados vía `ADR-011`) sin ambigüedades.

---

## ⚠️ Reglas Críticas Normativas (Obligatorias para `Worker` y `Audit Agent`)

1. **Datos de maqueta vs. datos reales de producción:**
   * Los nombres de modelos, tamaños y valores de hardware (p. ej. «16 GB VRAM») visibles en las capturas PNG de `docs/developers/ui_mockups/` son **puramente ilustrativos de maqueta**.
   * En producción, la UI consume **exclusivamente** los datos reales provistos por `manifests/models_manifest.json` (`ADR-005`) y `GET /api/v1/system/hardware` (`launcher/detect_hardware.py`).
2. **Orden obligatorio de idiomas e idioma por defecto:**
   * Aunque las capturas de referencia muestran `ES | EN | CAT`, en la implementación real de **Alchemix** el orden obligatorio en todos los selectores de idioma (cabecera y Ajustes `06`) es **`CAT | ES | EN`** (`Català`, `Español`, `English`).
   * El **idioma por defecto al primer arranque es Español (`es`)**.
3. **Botón principal de acción centrado:**
   * Etiquetas oficiales por idioma: **`✦ FOT-LI`** (CAT), **`✦ DALE VA`** (ES), **`✦ JUST DO IT`** (EN).
4. **Colores semánticos de barras de progreso de mármol:**
   * **`04` (Barra de mármol rojo con vetas blancas):** Reservada para todas las **tareas de extracción / procesamiento de audio**.
   * **`08` (Barra de mármol azul con vetas blancas):** Reservada para todas las **descargas de modelos / assets** (Onboarding `02`, `↓ DESCARGAR` y `REPARAR` en `05`).
5. **Gestión de Modos (`05`) — Reglas exactas:**
   * **Sin barra ni total de «espacio ocupado en disco»:** El layout de `05` muestra los 3 pergaminos de modo (desglose por tarea), la tabla de acciones con tamaño individual por modo (`↓ DESCARGAR`, `ELIMINAR`, `REPARAR`) y abajo la barra de piedra hundida con el **Motor de inferencia activo**.
   * **Modos no descargados bloqueados:** Los modos no descargados (con candado) **no se pueden seleccionar** en el pergamino hasta descargarlos desde `↓ DESCARGAR`.
   * **Sin opción «conservar vs. eliminar modo anterior»:** El usuario decide libremente qué instala y qué elimina en la tabla.
   * **Estados obligatorios:** *0 modos instalados* (banner de aviso al llegar redirigido desde el botón principal) y *Modo incompleto* (botón `REPARAR`).
6. **Carpeta de guardado siempre visible + Scroll tallado BG2 global (no solo Stems):**
   * La barra inferior de piedra hundida `Carpeta de guardado` **siempre muestra una ruta**: la ruta por defecto (`%USERPROFILE%\Music\Alchemix` / `~/Music/Alchemix`) o la configurada por el usuario cuando no hay resultados (`01a` y estado inicial sin canción cargada), y la subcarpeta concreta generada cuando hay resultado (`01b`/`01c`).
   * En `01c` (Stems con 6 o más pistas), cuando las pistas no quepan en pantalla, el contenedor de resultados habilita **scroll vertical interno**.
   * **Scrollbar BG2 global (`M02`):** El estilo de barra de desplazamiento tallada BG2 (carril de piedra oscura, pulgar metálico biselado, `::-webkit-scrollbar-button` y `::-webkit-scrollbar-corner` ocultos/estilizados y compatibilidad en fallback `html.bg2-webgl-fallback`) se aplica **de forma global** a toda la interfaz (`html`/`body`, modales `.bg2-modal-backdrop`, `.bg2-stem-list.is-scrollable` y cualquier contenedor con scroll), evitando cualquier barra de scroll nativa de Windows.
7. **Detención automática de audio (`AudioTransportCoordinator.stopAll()`):**
   * El audio solo puede sonar mientras el usuario permanece en la vista principal interactuando con controles de reproducción (*Play/Pausa*, *seek*, *volumen*, *Solo*, *Mute*).
   * Cualquier otra acción o cambio de pantalla/modal (pulsar el botón principal, abrir `03`, `05`, `06`, cargar nuevo archivo, iniciar tarea o abrir cualquier modal) **detiene inmediatamente la reproducción activa**.
8. **Reutilización de plantilla de alerta (`07`):**
   * La misma plantilla de diálogo de error de `07` (pergamino con icono grabado a pluma y tinta) se reutiliza también para **Asset inaccesible por URL / error de integridad SHA-256** (`ERR_ASSET_UNREACHABLE` / `ERR_CHECKSUM_MISMATCH`).
9. **Arquitectura de Precocinado de Gráficos UI (`ADR-011`):**
   * El código fuente procedural (WebGL 3-Pass + generadores SVG, adaptado de `pruebas de diseño UI/`) vive en **`ui_graphics/`** (solo desarrollo; **excluido del instalador final**).
   * El script **`scripts/bake_ui_assets.py`** precocina en la estación de desarrollo los ~15–20 assets (~1–2 MB totales: piedra tileable, marcos/botones `9-slice`, pergaminos, sellos de lacre, iconos y texturas de mármol rojo/azul) hacia **`frontend/public/assets/ui/`** y escribe **`frontend/public/assets/ui/bake_manifest.json`** con el hash de `ui_graphics/`, junto con las tipografías locales `.woff2` (`Uncial Antiqua` y `Almendra`, SIL OFL 1.1) en **`frontend/public/fonts/`**.
   * En producción, el frontend carga los assets precocinados en **0 ms sin requerir WebGL en tiempo de ejecución**.

> **Adenda Fase 3 (`F3.1` — Evolución a SVG Vectorial Nativo + WebGL 3-Pass *Event-Driven*):**
> En Fase 3 se sustituyen las 15 losetas raster estáticas (`stone_bg_tile.webp`, `*_9s.png`, `medallion_*.png`, `marble_*_tile.webp`) por **SVG vectorial nativo** (3 pergaminos rasgados `idx 0/1/2`, `#bg2-ink-bleed`, mármol rojo `04` y azul `08`, iconos a pluma) y un motor **WebGL 3-Pass *event-driven*** (piedra tallada 3D continua a `devicePixelRatio` nativo con **0 % GPU en reposo**, **0 mosaicos/*tiling***, **paridad 720p–4K** y fallback automático a CSS). El pipeline `scripts/bake_ui_assets.py` opera en modo `vector_svg_and_webgl` (iconos SVG + `bake_manifest.json` + `--check` `< 0.1 s` sin Playwright). Las reglas normativas funcionales 1–8 y el catálogo de 10 pantallas siguen plenamente vigentes.

> **Adenda Ventana *Frameless* e Inicio Maximizado (`E07` — v0.1.2):**
> * **Sin barra de título nativa:** La ventana de escritorio arranca con `frameless=True`, `easy_drag=False` y `maximized=True` (preservando `window_width`/`window_height` como tamaño restaurado al desmaximizar).
> * **Controles integrados en `TopBar`:** A la derecha del selector **`CAT | ES | EN`** se ubican los 3 botones de ventana integrados con estética BG2 (**Minimizar**, **Maximizar/Restaurar** reflejando el estado real de la ventana y **Cerrar**), visibles en todas las rutas y con tooltips/etiquetas trilingües (`CAT | ES | EN`).
> * **Arrastre y doble clic:** El espacio libre de `.bg2-topbar` actúa como región de arrastre (`pywebview-drag-region`) sin interceptar clics sobre los botones ni sobre `CAT | ES | EN`; el doble clic en ese espacio libre alterna maximizar/restaurar.
> * **Scroll global BG2:** La barra de scroll tallada (carril oscuro `#0b1010` y pulgar metálico biselado BG2, sin botones/flechas ni esquinas nativas blancas) se aplica globalmente a toda la UI, incluyendo `html`/`body`, `.bg2-modal-backdrop`, `.bg2-stem-list.is-scrollable` y `html.bg2-webgl-fallback`.

> **Adenda Desinstalación Limpia en Ajustes (`E16` — v0.1.3):**
> * **Acción sutil de peligro en `SettingsModal` (`06`):** Incluye un enlace/botón discreto **«Desinstalar Alchemix…»** (`CAT`: *«Desinstal·lar Alchemix…»*, `ES`: *«Desinstalar Alchemix…»*, `EN`: *«Uninstall Alchemix…»*) visualmente diferenciado del botón primario *Guardar cambios*.
> * **Confirmación explícita:** Al pulsarlo se detiene el audio (`coordinator.stopAll()`) y se abre un diálogo modal con estética BG2 que enumera claramente **qué se eliminará** (aplicación, modelos `models/`, motores `.venv/`, logs `logs/` y `config.json`) y **qué se conservará** (archivos de audio exportados en `output_dir`).
> * **Integración backend:** Confirmar invoca `POST /api/v1/system/uninstall` (`{ ok, supported }`). Si el entorno es un checkout de desarrollo (`.git/`) o no hay ventana nativa, muestra un aviso localizado sin cerrar la app ni borrar archivos.

> **Adenda Logs de Diagnóstico en Ajustes (`E17` — v0.1.4):**
> * **Toggle trilingüe en `SettingsModal` (`06`):** Interruptor **«Logs de diagnóstico»** (`CAT`: *«Logs de diagnòstic»*, `ES`: *«Logs de diagnóstico»*, `EN`: *«Diagnostic logs»*), activado por defecto en `0.1.x` (`enable_diagnostic_logs: true`, `E19`), desactivable explícitamente por el usuario, editado en borrador y persistido al pulsar *Guardar cambios*.
> * **Botón *«Abrir carpeta de logs»*:** Acción secundaria en estética BG2 siempre accesible en Ajustes para inspeccionar `<data_dir>/logs/` (hasta 5 archivos rotativos) llamando a `POST /api/v1/system/logs/open-folder`.

---

## Sistema Visual Oficial — Estilo RPG de finales de los 90 (Alchemix)

| Token / Elemento | Especificación de Referencia |
| :--- | :--- |
| **Identidad de marca** | **`Alchemix`** + icono de **caldero de alquimista humeante** en relieve dorado. |
| **Tipografía (OFL 1.1 local)** | **`Uncial Antiqua`** (títulos, cabecera y botones) + **`Almendra`** (textos secundarios, etiquetas, rutas y cuerpo). Empaquetadas localmente en `.woff2` (100 % offline). |
| **Oro Luminoso** (`#fffbe2 → #fae08e → #dfb04c`) | Barra superior (`Alchemix`, insignia de modo activo / `v0.1`, `Modelos`, `Ajustes`, `CAT \| ES \| EN`), botón principal (`✦ DALE VA` / `✦ FOT-LI` / `✦ JUST DO IT`), botones primarios inferiores de modales y cruces de cierre `✕`. |
| **Plata Bruñida** (`#ffffff → #e4eef0 → #b5c4c8`) | Títulos de sección/vista, encabezados de panel, tiempos, rutas, controles de transporte (`Play/Pause`, `S / M`, `+ Cargar archivo`, `Abrir carpeta`), botones secundarios de tabla (`← Volver`, `Eliminar`, `Descargar`, `Reparar`) y `Cambiar carpeta`. |
| **Superficies de piedra (`9-slice` / tileable)** | Piedra caliza/pizarra fracturada para paneles y losas modales flotantes; **piedra hundida en sombra** para `Hardware detectado` (`02`), `Motor de inferencia` (`05`) y `Carpeta de guardado` (`01a`/`01b`/`01c`). |
| **Pergamino antiguo + tinta** | Pergamino rugoso con bordes rasgados asimétricos, texto en tinta rojiza/sepia (`#4b160b`), sellos de lacre para selección única e iconos grabados a pluma y tinta. |
| **Barras de progreso de mármol** | **Mármol rojo** con vetas blancas (`04`, tareas de extracción) · **Mármol azul** con vetas blancas (`08`, descargas y reparaciones de modelos). |
| **Colores de ondas de audio** | **Original:** Cian · **Stems (6 pistas):** Voz (Ámbar), Batería (Violeta), Bajo (Esmeralda), Guitarra (Coral/Rosa `#FB7185`), Piano (Turquesa `#2DD4BF`), Otros (Azul cielo). |

---

## Arquitectura de Carpetas UI y Pipeline de Precocinado (*Build-Time Baking*)

Para ofrecer la estética artesanal estilo **RPG de finales de los 90** sin penalizar el arranque, sin requerir WebGL en tiempo de ejecución y sin necesitar GPU ni navegadores *headless* en CI, **Alchemix** separa estrictamente el **código fuente procedural de gráficos** de los **assets precocinados** consumidos por el frontend (`ADR-011`).

### 1. Árbol de Carpetas y Responsabilidades

```text
Alchemix/
├── ui_graphics/                                 # SOLO DESARROLLO — EXCLUIDO DEL INSTALADOR FINAL
│   ├── shaders/
│   │   ├── stone_rock_pass.glsl                 # Pase 1: relieve y fracturas de roca mineral
│   │   ├── stone_sculpt_pass.glsl               # Pase 2: cincelado de biseles y cavidades
│   │   └── stone_lighting_pass.glsl             # Pase 3: iluminación direccional y oclusión
│   ├── svg_generators/
│   │   ├── parchment.js                         # Generador procedural de pergaminos y bordes rasgados
│   │   ├── marbles.js                           # Generador de vetas de mármol rojo (04) y azul (08)
│   │   └── icons.js                             # Iconos grabados a pluma/tinta y ornamentos BG2
│   └── bake_harness.html                        # Entorno local de renderizado WebGL/SVG para precocinado
├── scripts/
│   └── bake_ui_assets.py                        # Pipeline local (solo dev; EXCLUIDO del instalador final)
├── frontend/
│   ├── public/                                  # VERSIONADO EN GIT (sin Git LFS; ~1–2 MB totales)
│   │   ├── fonts/
│   │   │   └── *.woff2                          # Uncial Antiqua y Almendra (SIL OFL 1.1, 100 % offline)
│   │   └── assets/
│   │       └── ui/
│   │           ├── bake_manifest.json           # Hash determinista de ui_graphics/ + inventario de assets
│   │           ├── stone_bg_tile.webp           # Fondo de piedra caliza/pizarra seamless tileable
│   │           ├── panel_9s.png                 # Pieza 9-slice: panel principal elevado
│   │           ├── sunken_9s.png                # Pieza 9-slice: barra de piedra hundida en sombra
│   │           ├── recessed_9s.png              # Pieza 9-slice: cavidad rebajada (contenedores)
│   │           ├── modal_slab_9s.png            # Pieza 9-slice: losa flotante para diálogos modales
│   │           ├── btn_normal_9s.png            # Pieza 9-slice: botón estándar reposo
│   │           ├── btn_pressed_9s.png           # Pieza 9-slice: botón estándar pulsado
│   │           ├── btn_ornate_9s.png            # Pieza 9-slice: botón principal ornamentado reposo
│   │           ├── btn_ornate_pressed_9s.png    # Pieza 9-slice: botón principal ornamentado pulsado
│   │           ├── parchment_card_9s.png        # Pieza 9-slice: tarjeta de pergamino envejecido
│   │           ├── scrollbar_9s.png             # Pieza 9-slice: barra de scroll BG2 (6+ stems)
│   │           ├── medallion_normal.png         # Medallón circular de control (reposo)
│   │           ├── medallion_pressed.png        # Medallón circular de control (pulsado)
│   │           ├── marble_red_tile.webp         # Textura tileable mármol rojo (progreso extracción 04)
│   │           ├── marble_blue_tile.webp        # Textura tileable mármol azul (progreso descargas 08)
│   │           └── icons/
│   │               └── *.svg                    # Iconos vectoriales grabados a pluma y tinta
│   ├── src/
│   │   ├── main.ts                              # Punto de entrada y gestor de estado/vistas
│   │   ├── styles/
│   │   │   ├── fonts.css                        # Declaraciones @font-face apuntando a /fonts/*.woff2
│   │   │   └── theme-bg2.css                    # Reglas CSS border-image (9-slice), texturas y paleta BG2
│   │   ├── i18n/
│   │   │   ├── index.ts                         # Cargador i18n (orden CAT | ES | EN; defecto: es)
│   │   │   ├── cat.json
│   │   │   ├── es.json
│   │   │   └── en.json
│   │   ├── api/
│   │   │   ├── client.ts                        # Cliente REST tipado (X-Session-Token)
│   │   │   └── events.ts                        # Cliente WebSocket (/ws/events)
│   │   ├── audio/
│   │   │   ├── coordinator.ts                   # AudioTransportCoordinator (exclusividad + stopAll())
│   │   │   ├── multitrack.ts                    # Sincronizador multipista Web Audio API (GainNodes)
│   │   │   └── waveform.ts                      # Wrapper wavesurfer.js core con picos del backend
│   │   └── ui/
│   │       ├── TopBar.ts                        # Cabecera: marca Alchemix, modo activo, Modelos, Ajustes, idioma
│   │       ├── MainWorkspace.ts                 # Vistas 01a / 01b / 01c + botón principal + carpeta guardado
│   │       ├── OnboardingWizard.ts              # Vista 02: asistente de primer arranque y selección de modo
│   │       ├── ExtractTaskModal.ts              # Vista 03: diálogo de selección de tarea (sello de lacre)
│   │       ├── TaskProgressModal.ts             # Vista 04: progreso de extracción en mármol rojo + cancelar
│   │       ├── ModeManagerView.ts               # Vista 05: gestión de modos, tabla de acciones y motor activo
│   │       ├── SettingsModal.ts                 # Vista 06: ajustes (carpeta salida, ruta modelos, idioma)
│   │       ├── ErrorModal.ts                    # Vista 07: plantilla unificada de avisos y errores
│   │       └── DownloadProgressModal.ts         # Vista 08: progreso de descargas/reparación en mármol azul
│   └── dist/                                    # IGNORADO EN GIT — generado por Vite (npm run build)
└── src/
    └── alchemix/
        ├── app.py                               # Abre la ventana nativa pywebview apuntando a FastAPI
        └── api/                                 # Sirve frontend/dist/ como estáticos (0 renderizado gráfico en Python)
```

1. **`ui_graphics/` (solo desarrollo):** Contiene los shaders GLSL de 3 pases, los generadores SVG procedurales y `bake_harness.html`. Es la fuente de verdad editable del estilo visual, pero **se excluye completamente del instalador final**.
2. **`scripts/bake_ui_assets.py` (pipeline local):** Se ejecuta únicamente en la estación de desarrollo cuando cambia algún archivo en `ui_graphics/`. Renderiza los ~15–20 assets optimizados (~1–2 MB en total) dentro de `frontend/public/assets/ui/` y actualiza `frontend/public/assets/ui/bake_manifest.json` con el hash determinista de `ui_graphics/`. También **se excluye del instalador final**.
3. **`frontend/public/` (versionado en Git, sin Git LFS):** Contiene las tipografías OFL locales (`fonts/*.woff2`) y los assets precocinados (`assets/ui/*`, incluido `bake_manifest.json`). Su peso reducido (~1–2 MB) permite versionarlos directamente en Git sin necesidad de Git LFS.
4. **`frontend/src/`:** Implementa la aplicación TypeScript/Vite consumiendo los assets de `frontend/public/` vía CSS estándar (`border-image` para piezas `9-slice` y `background-image` para texturas *tileables*) y organizando la interfaz en los 9 componentes de `frontend/src/ui/`.
5. **`frontend/dist/` y `src/alchemix/`:** Vite compila `frontend/src/` y copia `frontend/public/` en `frontend/dist/` (ignorado en Git). En producción, `src/alchemix/api/` sirve `frontend/dist/` y `src/alchemix/app.py` lo muestra en la ventana nativa `pywebview`, sin que Python realice ningún renderizado gráfico.

### 2. Flujo de Ejecución: Desarrollo vs. CI/GitHub Actions vs. Usuario Final

| Entorno | ¿Ejecuta `bake_ui_assets.py` / WebGL? | Comportamiento exacto |
| :--- | :---: | :--- |
| **Estación de Desarrollo** | **Solo si cambia `ui_graphics/`** | El desarrollador ejecuta `uv run python scripts/bake_ui_assets.py` al modificar shaders o generadores en `ui_graphics/`. Esto regenera `frontend/public/assets/ui/` y `bake_manifest.json`, y se hace **commit de ambos** (`ui_graphics/` + `frontend/public/assets/ui/`). En iteraciones sin cambios gráficos, no hace falta re-hornear. |
| **CI / GitHub Actions (`ci.yml` / `release.yml`)** | **No (0 GPU, 0 WebGL, 0 navegador headless)** | Ejecuta una verificación instantánea en Python (`< 0.1 s`) comparando el hash actual de `ui_graphics/` con `frontend/public/assets/ui/bake_manifest.json` (fallando si alguien modificó `ui_graphics/` sin re-hornear). Al empaquetar, `scripts/build_local.py` compila `frontend/dist/` y **excluye explícitamente `ui_graphics/` y `scripts/bake_ui_assets.py`** del artefacto de release. |
| **Ordenador del Usuario Final** | **No (0 WebGL en runtime)** | Carga instantánea en **`0 ms`** mediante CSS `border-image` (`9-slice`) y texturas *tileables* precocinadas, con tipografías `.woff2` (SIL OFL 1.1) **100 % offline** y **0 % de uso de GPU/WebGL** por la interfaz. |

---

## Catálogo de las 10 Pantallas y Diálogos de Referencia (v0.1.1)

| # | Pantalla / Diálogo | Archivo de referencia | Alcance y Notas Normativas |
| :-: | :--- | :--- | :--- |
| 1a | **Vista Principal (Sin Resultados)** | [`01a_principal_sin_resultados.png`](./ui_mockups/01a_principal_sin_resultados.png) | Ventana principal con canción cargada (o estado inicial), botón principal centrado (`✦ DALE VA` / `✦ FOT-LI` / `✦ JUST DO IT`), panel de resultados vacío y barra inferior `Carpeta de guardado` mostrando siempre la ruta por defecto o configurada. |
| 1b | **Vista Principal (1 Pista — Acapella / Instrumental)** | [`01b_principal_una_pista.png`](./ui_mockups/01b_principal_una_pista.png) | Resultado de pista única con reproductor equivalente al original y barra inferior `Carpeta de guardado` mostrando la subcarpeta generada. |
| 1c | **Vista Principal (Multipista — Stems)** | [`01c_principal_stems.png`](./ui_mockups/01c_principal_stems.png) | Resultado multipista (4 o 6 stems) con controles `Solo`/`Mute` sincronizados, **scroll vertical interno estilo BG2 cuando hay 6+ pistas** que no caben en pantalla y colores de onda de 6 pistas. |
| 2 | **Asistente de Primer Arranque (Onboarding)** | [`02_onboarding.png`](./ui_mockups/02_onboarding.png) | Selector `CAT \| ES \| EN` (Español por defecto), barra hundida `Hardware detectado`, 3 pergaminos de modo (sin checkboxes de tareas) con bloqueo contextual por HW y confirmación de espacio. |
| 3 | **Diálogo de Selección de Tarea** | [`03_dialogo_extraer.png`](./ui_mockups/03_dialogo_extraer.png) | Modal flotante sobre la vista principal con las 3 tareas (`Acapella`, `Instrumental`, `Stems`) siempre habilitadas cuando hay modo activo íntegro, iconos a pluma y selección única con sello de lacre. |
| 4 | **Diálogo de Progreso de Tarea y Cancelación** | [`04_dialogo_progreso_cancelacion.png`](./ui_mockups/04_dialogo_progreso_cancelacion.png) | Modal de extracción en curso con **barra de progreso en mármol rojo**, fases en pergamino, nota de limpieza transaccional (0 residuos) y botón `Cancelar tarea`. |
| 5 | **Gestión de Modos y Modelos** | [`05_modelos_y_espacio.png`](./ui_mockups/05_modelos_y_espacio.png) | 3 pergaminos de modo (modos no descargados con candado **no seleccionables**), tabla con tamaño por modo y acciones (`↓ DESCARGAR`, `ELIMINAR`, `REPARAR`), barra inferior `Motor de inferencia`. **Sin espacio total ocupado ni flujo de conservar/eliminar modo anterior.** |
| 6 | **Diálogo de Ajustes** | [`06_dialogo_ajustes.png`](./ui_mockups/06_dialogo_ajustes.png) | Modal flotante sobre la vista principal con carpeta de resultados configurable, ruta de modelos en solo lectura, selector de idioma **`CAT \| ES \| EN`**, toggle **«Logs de diagnóstico»** + botón **«Abrir carpeta de logs»** (`E17`), versión de Alchemix y acción sutil de peligro **«Desinstalar Alchemix…»** (`E16`, confirmación explícita). |
| 7 | **Diálogos de Aviso y Errores** | [`07_dialogos_errores.png`](./ui_mockups/07_dialogos_errores.png) | Plantilla unificada de alertas en pergamino con iconos a pluma para: *Espacio insuficiente en disco*, *Sin conexión a internet*, *Archivo de audio no válido/corrupto* y *Asset inaccesible por URL / error SHA-256*. |
| 8 | **Diálogo de Descarga de Assets / Modelos** | [`08_dialogo_descarga_assets.png`](./ui_mockups/08_dialogo_descarga_assets.png) | Modal dedicado a descargas de modelos (Onboarding `02`, `↓ DESCARGAR` y `REPARAR` en `05`) con **barra de progreso en mármol azul**, fases de descarga + verificación SHA-256 en pergamino y botón `Cancelar descarga`. |

---

## Previsualización

### 1a. Vista Principal — Sin Resultados
![Vista Principal Sin Resultados](./ui_mockups/01a_principal_sin_resultados.png)

### 1b. Vista Principal — Resultado de 1 Pista (Acapella / Instrumental)
![Vista Principal Una Pista](./ui_mockups/01b_principal_una_pista.png)

### 1c. Vista Principal — Resultado Multipista (Stems)
![Vista Principal Stems](./ui_mockups/01c_principal_stems.png)

### 2. Asistente de Primer Arranque (Onboarding)
![Onboarding](./ui_mockups/02_onboarding.png)

### 3. Diálogo de Selección de Tarea
![Diálogo de Selección de Tarea](./ui_mockups/03_dialogo_extraer.png)

### 4. Diálogo de Progreso de Tarea y Cancelación (Mármol Rojo)
![Diálogo de Progreso de Tarea](./ui_mockups/04_dialogo_progreso_cancelacion.png)

### 5. Gestión de Modos y Modelos
![Gestión de Modos y Modelos](./ui_mockups/05_modelos_y_espacio.png)

### 6. Diálogo de Ajustes
![Diálogo de Ajustes](./ui_mockups/06_dialogo_ajustes.png)

### 7. Diálogos de Aviso y Manejo de Errores
![Diálogos de Errores](./ui_mockups/07_dialogos_errores.png)

### 8. Diálogo de Descarga de Assets / Modelos (Mármol Azul)
![Diálogo de Descarga de Assets](./ui_mockups/08_dialogo_descarga_assets.png)
