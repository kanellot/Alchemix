---
doc_id: RES-AUDIO
version: "0.1.0"
status: "active"
last_updated: "2026-12-17"
---

# Estudio de Motores de Reproducción de Audio Open Source

> **Objetivo del documento:** Evaluar las mejores opciones *open source* para reproducir audio en múltiples formatos (`WAV`, `FLAC`, `MP3`, `OGG`, `M4A`) con visualización de forma de onda, reproducción selectiva (*seeking* desde cualquier punto y selección de regiones) y soporte para audios originales y resultantes (incluyendo reproducción sincronizada multipista), analizando si conviene usar un motor existente o construir uno nativo, así como su impacto en **CI/CD** y en la **instalación del usuario final** ([deploy_install.md](file:///c:/Users/kanel/kAduio_Studio/Research/deploy_install.md)).

---

## 1. Requisitos Funcionales y Técnicos del Motor de Audio

Para una plataforma de manipulación de audio como la planteada en [models.md](file:///c:/Users/kanel/kAduio_Studio/Research/models.md), el motor de reproducción debe cubrir:
1. **Formatos:** `WAV`, `FLAC`, `MP3` como base obligatoria (y deseable `OGG`, `M4A/AAC`, `OPUS`).
2. **Reproducción selectiva (*Seeking* / *Scrubbing*):** Iniciar la reproducción de forma instantánea desde cualquier punto clicado sobre la forma de onda, y permitir seleccionar fragmentos (ej. para transcribir un solo fragmento a MIDI o aislar una sección por texto).
3. **Comparación A/B y Reproducción Multipista Sincronizada:** Poder reproducir simultáneamente el resultado de una separación por pistas (Voz, Batería, Bajo, Guitarra, Piano, Otros) con controles de **Solo / Mute / Volumen** perfectamente sincronizados a nivel de muestra, o alternar al instante entre *Original* y *Acapella / Instrumental*.
4. **Licencia Open Source permisiva:** MIT, BSD-3-Clause o Apache-2.0 (evitando dependencias GPL que contaminen la licencia del proyecto).
5. **Despliegue limpio en Windows, Linux y macOS:** Sin obligar al usuario final a instalar manualmente `FFmpeg`, `PortAudio` o `libmpv` en su sistema.

---

## 2. Matriz Comparativa de Opciones Evaluadas

| Opción | Tipo | Formatos Nativos | Seeking Exacto | Multipista Sincronizado | Licencia | Fricción CI/CD e Instalación |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| **1. Web Audio API + `wavesurfer.js` (Core)** | Motor del navegador / WebView | WAV, FLAC, MP3, OGG, AAC/M4A | **Excelente** (muestra exacta) | **Excelente** (mismo `AudioContext`) | Estándar Web + **BSD-3-Clause** | **Nula (0 MB extra)** |
| **2. `sounddevice` + `soundfile`** | Librerías Python con C empaquetado | WAV, FLAC, MP3, OGG, AIFF | **Muy bueno** (`sf.seek(frame)`) | Bueno (mezcla NumPy en callback) | **MIT + BSD-3-Clause** | **Muy baja** (wheels autocontenidos) |
| **3. `pyminiaudio` (`miniaudio`)** | Wrapper Python de C *single-header* | WAV, FLAC, MP3, Vorbis | Básico-Medio (en wrapper Python) | Limitado en API Python | **MIT / Public Domain** | **Muy baja** (wheel autocontenido) |
| **4. Motor Nativo Propio en Rust (`cpal` + `symphonia` + `PyO3`)** | Motor nativo compilado a wheel Python | WAV, FLAC, MP3, AAC, M4A, OGG, Opus | **Excelente** (nivel DAW) | **Excelente** (sin GIL, *lock-free*) | **MIT / Apache-2.0** | Media (compilar wheels en CI con `maturin`) |
| **5. `python-mpv` (`libmpv`)** | Wrapper de reproductor externo | Todos (vía FFmpeg) | Muy bueno | Complejo (múltiples instancias) | LGPLv2.1+ / GPL | **Alta** (empaquetar DLL/.dylib/.so por SO) |
| **6. `PySide6 QtMultimedia`** | Framework Qt | Depende de backend FFmpeg de Qt | Bueno | **Deficiente** (deriva entre pistas) | LGPLv3 / GPL | Baja si ya se usa PySide6 |

---

## 3. Análisis Detallado de Opciones Existentes

### Opción 1: Web Audio API + `wavesurfer.js` Core *(Si la UI es Web local / Tauri / pywebview / Electron)*
Si la interfaz de usuario corre sobre un entorno web (FastAPI + React/Svelte en navegador local, o empaquetada en **Tauri** / `pywebview`), el propio motor **Web Audio API** del navegador/WebView es un motor de audio de nivel profesional ya instalado en todos los sistemas operativos.

* **Características:**
  * Decodifica `WAV`, `FLAC`, `MP3`, `OGG` y `M4A/AAC` de forma nativa.
  * **Seeking exacto y sin clics:** `AudioBufferSourceNode.start(when, offsetSeconds)` permite saltar a cualquier milisegundo de la onda de forma instantánea.
  * **Sincronización multipista perfecta:** Al compartir un único reloj hardware (`AudioContext.currentTime`), reproducir 6 stems en paralelo con botones *Mute / Solo / Volumen* y alternar A/B con el audio original mantiene una sincronización exacta a nivel de muestra (cero deriva).
  * **Visualización de onda y regiones:** `wavesurfer.js` (core) permite dibujar la onda, hacer zoom y seleccionar rangos temporales (`RegionsPlugin`) para enviarlos al backend Python.
* **Advertencia de licencia importante:** El núcleo de `wavesurfer.js` es **BSD-3-Clause** (100% open source permisivo), pero el super-plugin oficial `wavesurfer-multitrack` tiene licencia comercial. Para mantener el proyecto **100% open source**, basta con usar el núcleo de `wavesurfer.js` (o un Canvas propio) y escribir un sincronizador propio de ~80–120 líneas sobre `AudioContext` + `GainNode` por pista.
* **Limitación a controlar:** `decodeAudioData()` descomprime el audio en RAM del navegador (~50 MB por canción estéreo de 5 min a 44.1 kHz; ~300 MB para 6 pistas). Para canciones normales es perfecto; para archivos muy largos (> 30–60 min) conviene usar *streaming* desde el backend local o *AudioWorklet*.
* **Impacto en CI/CD e Instalación:** **Cero**. No añade ningún binario nativo, driver ni dependencia C al instalador ni a los workflows de GitHub Actions.

---

### Opción 2: `sounddevice` (PortAudio) + `soundfile` (`libsndfile`) *(Si la UI es Nativa Python / Desktop)*
Es la combinación estándar y más madura dentro del ecosistema Python científico/audio.

* **Características:**
  * **`soundfile` (BSD-3-Clause):** Envuelve `libsndfile`. Las versiones modernas soportan lectura y escritura nativa de **WAV, FLAC, OGG, AIFF y MP3** (sin necesitar FFmpeg externo), con `seek(frame)` exacto a nivel de muestra PCM.
  * **`sounddevice` (MIT):** Envuelve **PortAudio** para reproducir arrays de NumPy en tiempo real con baja latencia sobre **WASAPI/ASIO** (Windows), **CoreAudio** (macOS) y **ALSA/PulseAudio/PipeWire** (Linux).
  * **Seeking y Multipista:** Al usar `sd.OutputStream(callback=...)`, el desarrollador controla el puntero de lectura (`current_frame`). Hacer *seek* consiste simplemente en actualizar ese índice atómicamente; mezclar 6 stems consiste en sumar los bloques NumPy de las pistas activas multiplicados por su ganancia (`Solo/Mute`) dentro del buffer de salida.
* **Impacto en CI/CD e Instalación:** **Muy limpio**. Tanto `soundfile` como `sounddevice` publican *binary wheels* en PyPI para **Windows, macOS (arm64/x64) y Linux** que **ya incluyen dentro los binarios compilados** de `libsndfile` (con soporte FLAC/MP3/OGG) y `PortAudio`. Se instalan automáticamente con `uv sync` sin pasos extra en CI ni descargas externas para el usuario.
  * *Matiz menor en Linux:* En escritorios Linux estándar (Ubuntu, Fedora, Arch) funciona directo; solo en entornos headless/contenedores mínimos podría faltar `libasound2` o `libpulse`.
* **Limitaciones:**
  * No decodifica contenedores `M4A/AAC` ni `OPUS` de forma nativa (se soluciona fácilmente añadiendo **`PyAV`**, licencia BSD-3-Clause, cuyos wheels ya empaquetan FFmpeg compilado en modo LGPL, solo como decodificador de entrada).
  * El *callback* de audio se ejecuta en Python: bajo carga extrema de CPU o pausas del recolector de basura (GC) / GIL, pueden producirse pequeños *glitches* si el tamaño de bloque (*blocksize*) es demasiado pequeño (se mitiga usando buffers de 1024–2048 muestras y un hilo productor con *ring buffer*).

---

### Opción 3: `pyminiaudio` (`miniaudio` C)
* **Características:** Envoltorio Python (CFFI) de la famosa librería C *single-header* `miniaudio` (MIT-0 / Public Domain). Decodifica WAV, FLAC, MP3 y Vorbis y gestiona el dispositivo de salida en Windows/macOS/Linux sin dependencias externas.
* **Ventaja:** Peso mínimo (< 2 MB), cero dependencias del sistema.
* **Inconveniente:** Aunque el núcleo C de `miniaudio` tiene un potente grafo de nodos (`ma_node_graph`) y `ma_sound_seek_to_pcm_frame`, su wrapper Python (`pyminiaudio`) expone una API más orientada a generadores simples y resulta menos cómodo para construir un mezclador multipista con *scrubbing* fino que `sounddevice` + NumPy.

---

### Opción 4: Reproductores Externos (`python-mpv` / `PySide6 QtMultimedia`) — Por qué evitarlos como núcleo
* **`python-mpv` (`libmpv`):** Reproduce cualquier formato existente con excelente *seeking*, **pero penaliza gravemente el CI/CD y la instalación**: `python-mpv` no incluye `libmpv` en su wheel. Obliga a descargar, empaquetar y mantener binarios de `mpv-2.dll` (Windows), `libmpv.dylib` (macOS) y dependencias de sistema (Linux) en GitHub Actions, además de complicar la sincronización exacta de 6 stems simultáneos.
* **`QtMultimedia` (PySide6):** Cómodo si solo se reproduce un archivo a la vez, pero carece de sincronización a nivel de muestra entre múltiples reproductores (al reproducir 6 stems simultáneos se desfasan audiblemente al hacer *seek*).

---

## 4. ¿Vale la pena Implementar un Motor de Audio Nativo Propio?

### Cómo sería un Motor Nativo Propio Óptimo (Rust + `PyO3` / `maturin`)
Si se decidiera construir un motor propio, la opción moderna y 100% open source (MIT / Apache-2.0) es escribir un pequeño crate en **Rust** y exponerlo como módulo nativo de Python vía **`PyO3`** + **`maturin`**:
* **`cpal`:** Capa de E/S de audio multiplataforma en Rust puro (WASAPI, CoreAudio, ALSA/PipeWire).
* **`symphonia`:** Decodificador 100% Rust puro para **WAV, FLAC, MP3, AAC, M4A, OGG, Opus** con *seeking* preciso por frame PCM y **cero dependencias de C ni FFmpeg**.
* **Arquitectura interna:** Hilo de audio en tiempo real *lock-free* completamente ajeno al GIL de Python, con mezclador multipista (Solo/Mute/Gain/Loop/Crossfade en *seek* para evitar clics) y cálculo ultrarrápido de picos de onda.
* **Impacto en CI/CD:** Requiere añadir un job de `PyO3/maturin-action` en GitHub Actions para compilar wheels binarios (Windows x64, Linux x64, macOS arm64/x64). Para el usuario final, sigue instalándose como un wheel Python transparente vía `uv`.

### Veredicto: ¿Construir Propio vs. Usar Existente?

| Escenario | Recomendación | Justificación |
| :--- | :--- | :--- |
| **Fase 1 (MVP y v1.0)** | **NO construir motor nativo propio.** Usar **Web Audio API** (si UI web/Tauri) o **`sounddevice` + `soundfile`** (si UI nativa Python). | Cubren WAV/FLAC/MP3, *seeking* instantáneo y reproducción sincronizada con **cero sobrecarga en CI/CD** y días de desarrollo en lugar de semanas. |
| **Fase 2 (Evolución nivel DAW)** | **SÍ considerar motor nativo en Rust (`cpal` + `symphonia` + `PyO3`).** | Solo si en el futuro se añaden efectos DSP en tiempo real (EQ, pitch/tempo shifting en vivo, monitoreo ASIO de <5 ms) o edición multipista pesada (>10 pistas largas sin sobrecargar RAM del navegador). |

---

## 5. Arquitectura de Forma de Onda (*Waveform*) y Reproducción Selectiva

Un error habitual en apps de audio es decodificar el archivo completo en la interfaz gráfica solo para dibujar la onda. La arquitectura óptima **desacopla el cálculo de la onda de la reproducción**:

1. **Pre-cálculo de picos (*Waveform Peaks*) en Python:**
   * Al cargar el audio original o al terminar de generar un stem (acapella, instrumental, pistas), el backend lee el audio con `soundfile` y calcula un vector ligero de pares `(min, max)` (ej. **2.000 a 4.000 puntos** por pista ≈ **16–32 KB** en formato binario/JSON).
   * Este vector se guarda junto a la caché del proyecto para que abrir la onda sea instantáneo (< 5 ms).
2. **Interacción en la UI:**
   * La UI renderiza la onda a partir de esos picos, permitiendo **zoom**, **clic en cualquier punto (`seek(t)`)** y **selección de región (`[t_start, t_end]`)**.
   * La selección de región sirve tanto para reproducir en bucle (*loop*) como para enviar únicamente ese fragmento a la **Tarea 5 (Audio → MIDI)** o **Tarea 4 (Extracción por Texto)**.
3. **Sincronización del cabezal (*Playhead*):**
   * El motor de reproducción expone su posición exacta (`current_time` en segundos/frames) a 60 fps (`requestAnimationFrame` en Web o `QTimer` en Qt) para mover el cursor suavemente sobre la onda.

```mermaid
flowchart LR
    FILE["Audio (WAV / FLAC / MP3)"] --> DEC["Backend Python (soundfile / PyAV)"]
    DEC -->|"Cálculo rápido NumPy"| PEAKS["Vector de Picos (~20 KB)"]
    PEAKS --> UI["UI Onda Interactiva (Zoom / Click-to-Seek / Región)"]

    UI -->|"play(t) / seek(t) / mute / solo"| ENG{"Motor de Reproducción"}
    ENG -->|"Opción UI Web/Tauri"| WA["Web Audio API (AudioContext + GainNodes)"]
    ENG -->|"Opción UI Nativa Python"| SD["sounddevice + soundfile (o Rust PyO3 v2)"]
    WA --> OUT["Altavoces / Interfaz de Audio"]
    SD --> OUT
```

> **Bonus para la Tarea 5 (Previsualización de archivos MIDI):** El motor de audio reproduce WAV/FLAC/MP3, pero los resultados de la Tarea 5 son archivos `.mid`. Para que el usuario pueda **escuchar el MIDI resultante** dentro de la misma UI y compararlo con la pista original, se puede integrar un sintetizador ligero *open source* con un SoundFont (`.sf2`) libre (ej. **SpessaSynth** MIT en Web Audio API, o **`pyfluidsynth`** LGPL en Python).

---

## 6. Impacto en CI/CD y en la Instalación del Usuario Final

Alineando estas opciones con la arquitectura **Thin Installer + `uv`** definida en [deploy_install.md](file:///c:/Users/kanel/kAduio_Studio/Research/deploy_install.md):

| Motor Elegido | Cambios en CI/CD (GitHub Actions) | Peso añadido al instalador | Riesgo de fallo en equipo del usuario |
| :--- | :--- | :---: | :--- |
| **Web Audio API + `wavesurfer.js` core** | Ninguno (solo `npm build` del frontend). | **0 MB** | **Mínimo** (usa el subsistema de audio nativo del navegador/WebView). |
| **`sounddevice` + `soundfile`** (+ `PyAV` opcional) | Ninguno: añadirlos a `dependencies` en `pyproject.toml`. `uv` descarga los wheels binarios por SO. | **~5–15 MB** (descargados por `uv` al instalar). | **Muy bajo** (wheels incluyen `PortAudio` y `libsndfile` con MP3/FLAC). |
| **Motor Rust (`cpal` + `symphonia` + `PyO3`)** | Añadir job `maturin` en matriz Win/Linux/macOS para compilar y publicar wheels en el release. | **~3–5 MB** | **Muy bajo** (cero dependencias C/FFmpeg externas). |
| **`python-mpv` (`libmpv`)** | Alto: scripts por SO para descargar/empaquetar DLLs/`.dylib`/`.so` + manejo de rutas dinámicas. | **~30–60 MB** | **Medio-Alto** (conflictos de librerías compartidas en Linux/macOS). |

---

## 7. Recomendación Final según la Arquitectura de UI

La decisión del motor de reproducción está directamente ligada a la tecnología de interfaz gráfica que se elija para la plataforma:

1. **Si la plataforma usa UI Web (FastAPI + React/Svelte en navegador local, Tauri o `pywebview`) — *Camino más limpio*:**
   * **Reproducción y Multipista:** **Web Audio API** (con sincronizador propio de ~100 líneas sobre `AudioContext` + `GainNode` por stem).
   * **Visualización de onda y regiones:** **`wavesurfer.js` (core, BSD-3-Clause)** alimentado con **picos precalculados en Python** (`soundfile`).
   * **Decodificación / Exportación en Backend Python:** `soundfile` (WAV/FLAC/MP3/OGG) + `PyAV` (opcional, BSD-3-Clause, para importar M4A/AAC/Opus).
   * **Resultado:** 100% open source, sincronización multipista perfecta, cero dependencias extra en CI/CD.

2. **Si la plataforma usa UI Nativa en Python (PySide6 / Qt):**
   * **v1.0:** **`sounddevice` (MIT) + `soundfile` (BSD-3-Clause)** con mezclador NumPy en *callback* y *ring buffer*, dibujando la onda con `pyqtgraph` / Canvas Qt sobre los picos precalculados.
   * **v2.0 (si se requiere nivel DAW):** Migrar el backend de reproducción a un crate **Rust (`cpal` + `symphonia` + `PyO3`)** manteniendo intacta la misma interfaz Python hacia la UI.
