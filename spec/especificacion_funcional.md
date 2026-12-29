---
doc_id: SPEC-FUNC
version: "0.1.4"
spec_series: "0.1"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2026-12-29"
---

# Especificación Funcional — Alchemix (v0.1)

> **Propósito del documento:** Definir de forma clara y completa el comportamiento funcional y la experiencia de usuario (UX) de **Alchemix** para su primera implementación (v0.1). Las decisiones de arquitectura, stack tecnológico, motores concretos y formatos internos de modelos se abordan en la Especificación Técnica (`SPEC-TECH`) y los ADRs (`SPEC-ADR`).

---

## 1. Visión General del Producto

**Alchemix** es una aplicación de escritorio multiplataforma que permite manipular archivos de audio (canciones) de forma **100 % local** mediante modelos de inteligencia artificial, sin depender de servicios en la nube.

### 1.1. Principios y Filosofía de Diseño
* **100 % Open Source:** Tanto la aplicación como los componentes que gestiona deben cumplir con licencias de código abierto para su distribución en un repositorio público.
* **Instalación inicial ligera:** El código y paquete distribuido inicialmente deben ocupar muy poco espacio. Los componentes pesados necesarios para el procesamiento se descargan bajo demanda en el equipo del usuario tras la primera ejecución.
* **Multiplataforma y adaptable al hardware:** Debe funcionar en **Windows**, **Linux** y **macOS**, adaptándose automáticamente a las capacidades de cada equipo (desde ordenadores básicos sin aceleración gráfica dedicada hasta estaciones de trabajo potentes o equipos Mac con memoria unificada).
* **Sencillez y experiencia guiada:** La aplicación debe ser intuitiva, visual y asistida, ofreciendo ayuda contextual clara en cada paso (especialmente durante la configuración inicial y la gestión de descargas).
* **Calidad por encima de velocidad:** En esta primera versión se prioriza obtener la **máxima calidad de audio posible** según el hardware disponible, empleando modelos específicos para cada tipo de tarea en lugar de priorizar el tiempo de ejecución.

---

## 2. Alcance de la Versión 0.1

### 2.1. Funcionalidades Incluidas (v0.1)
1. **Extracción de voz (Acapella):** Aislar la voz de una canción para obtener únicamente la pista vocal.
2. **Extracción de instrumental:** Eliminar la voz de una canción para obtener la versión instrumental limpia, priorizando calidad de resultado mediante modelos dedicados a esta tarea.
3. **Separación por pistas (Stems):** Dividir una canción en sus distintas pistas instrumentales y vocales. El número exacto de pistas y su clasificación vendrán determinados por las capacidades del modelo asignado a cada modalidad, sin que el usuario tenga que definir manualmente cuántas pistas extraer.

> **Trabajo con archivo único:** En la versión 0.1 la aplicación trabaja siempre con **un único archivo de audio original** cargado a la vez.

### 2.2. Funcionalidades Futuras (No Contempladas en v0.1)
Las siguientes capacidades quedan explícitamente fuera del alcance de esta primera implementación y se evaluarán para versiones posteriores:
* **Extracción guiada por descripción de texto:** Aislamiento de sonidos concretos a partir de un texto descriptivo (ej. modelos tipo SAM).
* **Transcripción de audio a MIDI:** Generación automática de archivos MIDI a partir de un archivo de audio.
* **Procesamiento multiarchivo / por lotes:** Cola de procesamiento simultáneo o secuencial de múltiples canciones.
* **Eliminación de resultados desde la interfaz:** Botón para borrar o enviar a la papelera los archivos resultantes directamente desde la UI.
* **Personalización de la carpeta de modelos:** Cambio manual de la ubicación de almacenamiento de los modelos descargados.

---

## 3. Instalación Inicial y Asistente de Primer Arranque (Onboarding)

Al ejecutar la aplicación por primera vez, un asistente guiado acompaña al usuario paso a paso para preparar el entorno según su equipo y sus necesidades:

1. **Idioma inicial accesible y detección automática del SO:**
   * En el **primer arranque** (cuando no existe `config.json` o no hay un idioma guardado), Alchemix detecta automáticamente el idioma del sistema operativo (**Windows**, **macOS** o **Linux**).
   * Si el idioma del sistema es **español (`es*`)**, **catalán (`ca*` / `cat*`)** o **inglés (`en*`)**, la aplicación arranca automáticamente en ese idioma.
   * Si el sistema operativo utiliza cualquier otro idioma o no puede detectarse, el idioma por defecto (*fallback*) es **inglés (`EN`)**.
   * El selector de idioma está disponible desde el inicio con el orden obligatorio **`CAT | ES | EN`** (**Catalán**, **Español**, **Inglés**) para que el usuario pueda cambiar en cualquier momento. Cualquier cambio manual guardado en `config.json` tiene **prioridad absoluta** sobre el idioma del sistema operativo.
2. **Detección automática del equipo:**
   * La aplicación identifica automáticamente el sistema operativo (Windows, Linux o macOS) y las capacidades de hardware disponibles en la máquina.
3. **Selección del nivel de capacidad (Modo):**
   * El usuario elige únicamente entre tres niveles de funcionamiento:
     * **Modo Ligero / Ultrarrápido:** Pensado para equipos poco potentes o usuarios que desean ocupar poco espacio en disco.
     * **Modo Normal:** Nivel intermedio con mayor calidad y modelos más capaces.
     * **Modo Estudio / Profesional:** Máxima capacidad y calidad de procesamiento.
   * **Instalación completa por modo:** Al seleccionar un modo, la aplicación prepara automáticamente **todos los assets necesarios para las 3 tareas** (**Acapella**, **Instrumental** y **Stems**) de ese modo, sin que el usuario tenga que marcar tareas individuales.
   * **Restricción por hardware:** Las opciones que superen la capacidad real del equipo detectado estarán restringidas o deshabilitadas, mostrando una explicación contextual clara del motivo.
4. **Confirmación transparente de descargas y progreso diferenciado:**
   * Antes de iniciar la descarga del modo elegido, la aplicación informa claramente al usuario de **qué assets se van a descargar** (para habilitar las 3 tareas) y **cuánto espacio exacto ocuparán en el disco duro**, solicitando su confirmación.
   * Durante la descarga de modelos/assets se muestra un diálogo de progreso dedicado con **barra de progreso azul** (diferenciada visualmente de la **barra roja** de las tareas de extracción de audio).

---

## 4. Gestión Posterior de Modos y Assets Descargados

Dado que los modos descargados pueden ocupar un volumen considerable en el disco duro, la interfaz proporciona una pantalla dedicada de **Gestión de Modos y Modelos** para administrarlos después de la instalación inicial:

* **Visibilidad del modo activo y tamaño por modo:**
  * En todo momento debe quedar claro **en qué modo está trabajando actualmente** la aplicación (o indicar claramente si no hay ningún modo instalado).
  * En la pantalla de gestión de modos, se muestra el desglose de modelos por tarea (**Acapella**, **Instrumental**, **Stems**) de cada modo y el **tamaño en disco de cada modo** en la tabla de acciones, además del **motor de inferencia activo** en la barra inferior. No se muestra una barra ni un total global de espacio ocupado en disco.
* **Almacenamiento atómico e independiente por modo:**
  * Cada modo almacena de forma independiente su conjunto completo de assets para las 3 tareas (**Acapella**, **Instrumental** y **Stems**). No se comparten archivos en disco entre modos distintos: si un modelo se utiliza en dos modos diferentes, se descarga y almacena por separado en cada uno para simplificar la lógica funcional y garantizar borrados limpios y atómicos.
* **Selección restringida a modos descargados:**
  * En los selectores de modo, **los modos que no estén descargados aparecen bloqueados (con candado) y no se pueden seleccionar** hasta que el usuario los descargue desde la tabla inferior (`↓ DESCARGAR`).
* **Gestión directa de instalación y eliminación por parte del usuario:**
  * El usuario gestiona libremente y de forma explícita qué modos instala (`↓ DESCARGAR`) y qué modos elimina (`ELIMINAR`) en la tabla de modos. **No existe ningún flujo automático ni opción de «conservar vs. eliminar modo anterior» al descargar un nuevo modo**: instalar un modo simplemente lo descarga en su directorio independiente sin tocar los demás modos ya presentes.
  * La descarga de cualquier modo o reparación utiliza el diálogo de progreso de descarga con **barra azul**.
* **Eliminación atómica de modos (incluido dejar 0 modos instalados):**
  * El usuario puede eliminar fácilmente cualquier modo instalado para recuperar de forma íntegra el espacio exacto que ocupa en disco, sin afectar a ningún otro modo conservado. No existe borrado individual de modelos sueltos.
  * El usuario puede eliminar **cualquier modo instalado, incluido el modo activo y el último modo instalado**:
    * Si elimina el modo activo pero quedan otros modos instalados, la aplicación activa automáticamente otro modo instalado disponible.
    * Si elimina todos los modos instalados, la aplicación queda en estado sin modos instalados; en cuanto el usuario pulse el botón principal de acción (**«✦ DALE VA»** / **«✦ FOT-LI»** / **«✦ JUST DO IT»**), se abrirá directamente la pantalla de gestión/descarga de modos con un banner de aviso indicando que es necesario tener al menos un modo instalado para poder realizar la tarea.
* **Integridad y reparación por modo:**
  * Si la aplicación detecta que a un modo instalado le falta algún archivo o presenta un fallo de integridad, lo marcará como incompleto y ofrecerá una acción directa de **«REPARAR»** (*Reparar / Redescargar faltantes*) para restaurarlo.

---

## 5. Flujo de Trabajo Principal y Experiencia de Usuario

### 5.1. Carga y Reproductor del Archivo Original
* El usuario carga una única canción desde su equipo (mediante selector de archivos o arrastrando y soltando el archivo en la interfaz).
* **Formatos de entrada admitidos:** `WAV`, `FLAC` y `MP3` son obligatorios. Si las decisiones técnicas posteriores permiten soportar formatos adicionales sin fricción, serán bienvenidos.
* **Controles del reproductor original:**
  * Visualización de la **forma de onda** completa del archivo original.
  * Reproducción completa del archivo (Play / Pausa) con indicador de tiempo (`tiempo actual / duración total`) y control de volumen.
  * Posibilidad de **marcar o hacer clic en cualquier punto de la onda** para iniciar la escucha desde ese instante exacto.

### 5.2. Selección y Ejecución de Tareas
* La interfaz dispone de un botón principal de acción centrado cuyas etiquetas oficiales por idioma son:
  * **Catalán (`CAT`):** **`✦ FOT-LI`**
  * **Español (`ES`):** **`✦ DALE VA`**
  * **Inglés (`EN`):** **`✦ JUST DO IT`**
* **Validación de modo instalado:**
  * Si el usuario pulsa el botón principal sin tener ningún modo instalado, la aplicación **redirige/abre directamente la pantalla de gestión y descarga de modos**, mostrando un aviso claro indicando que se necesita tener al menos un modo instalado para poder realizar la tarea.
  * Si el modo activo está incompleto por algún archivo faltante o dañado, se guía al usuario a la pantalla de modos para ejecutar **«REPARAR»**.
* **Selección de tarea con modo activo íntegro:**
  * Al pulsar el botón principal con un modo activo íntegro, se abre el diálogo de tareas donde las **3 opciones están siempre habilitadas** (ya que cada modo incluye de forma atómica los assets de las tres tareas):
    * **Extraer Acapella**
    * **Conseguir Instrumental**
    * **Separar por pistas (Stems)**
* Durante la ejecución, la interfaz muestra el diálogo de progreso de tarea con **barra de progreso roja**, fases actuales y botón de cancelación.

### 5.3. Reproductor y Visualización de Resultados
Una vez finalizada la tarea, los resultados se muestran en el **reproductor de resultados** de la interfaz:

* **Resultado de pista única (Acapella o Instrumental):**
  * Se presenta con un reproductor equivalente al del archivo original: visualización de forma de onda, reproducción completa, indicador de tiempo y selección libre del punto de inicio de escucha.
* **Resultado multipista (Separación por pistas / Stems):**
  * Se muestran todas las pistas generadas por el modelo correspondiente (4 pistas en Modo Ligero; 6 pistas en Modo Normal y Modo Estudio).
  * **Desplazamiento vertical (*scroll*) para 6 o más pistas:** Cuando el número de pistas (6 stems o más) supere el espacio vertical disponible en pantalla, el panel de resultados habilita un **scroll vertical interno** con barra de desplazamiento e iconos integrados con la misma estética visual del resto de la interfaz.
  * **Reproducción sincronizada:** El usuario puede reproducir todas las pistas simultáneamente de forma perfectamente sincronizada y elegir el punto de inicio común.
  * **Controles por pista:** Cada pista dispone de comandos individuales de **Solo** (escuchar únicamente esa pista) y **Mute** (silenciar esa pista concreta mientras suenan las demás).
* **Exclusividad entre reproductores y detención automática global:**
  * El reproductor del archivo original y el reproductor de resultados son independientes, pero **nunca pueden sonar ambos a la vez**: al pulsar *Play* en uno de los reproductores, si el otro estaba sonando, se pausará automáticamente.
  * **Detención automática ante cualquier acción o cambio de pantalla:** El audio (original o resultados) **solo puede reproducirse mientras el usuario permanece en la vista principal** interactuando con los controles de reproducción (*Play/Pausa*, *seek*, *volumen*, *Solo*, *Mute*). Cualquier otra acción o cambio de pantalla/modal (pulsar el botón principal, abrir el diálogo de extracción, acceder a Gestión de Modos o Ajustes, cargar un nuevo archivo, iniciar una tarea o abrir cualquier modal) **detiene inmediatamente toda reproducción activa**.
* **Sustitución de resultados en pantalla:**
  * La vista de salida muestra siempre **exclusivamente el resultado de la última tarea ejecutada**.
  * Al cargar un nuevo archivo original o ejecutar una nueva tarea, los elementos visuales y el reproductor de salida se actualizan con el nuevo resultado, desapareciendo el anterior de la interfaz. No se mantiene un historial de escucha de resultados previos en la UI.

---

## 6. Guardado Automático y Nomenclatura de Archivos

* **Guardado automático y permanente en disco:**
  * Al finalizar correctamente una tarea, los archivos de audio resultantes se guardan **de forma automática y permanente** en la carpeta de destino configurada por el usuario.
  * De este modo, el usuario puede acceder a los archivos de inmediato desde el explorador de archivos de su sistema operativo sin pasos adicionales.
* **Carpeta de guardado siempre visible en la vista principal:**
  * La barra inferior de **Carpeta de guardado** siempre muestra una ruta, incluso cuando todavía no se ha ejecutado ninguna tarea ni se ha cargado ninguna canción.
  * Si el usuario no ha configurado una ruta personalizada, muestra la **ruta por defecto** de Alchemix; cuando existe un resultado activo en pantalla, muestra la **subcarpeta concreta generada** para ese resultado.
* **Formato de los archivos resultantes:**
  * Preferentemente `WAV` o `FLAC` (fijado en `WAV` PCM lineal en `SPEC-TECH` / `ADR-006`).
* **Estructura de carpetas y nomenclatura:**
  * Por cada tarea ejecutada se crea una subcarpeta dentro de la carpeta de destino configurada, siguiendo el patrón:
    * `<nombre_cancion>_acapella/`
    * `<nombre_cancion>_instrumental/`
    * `<nombre_cancion>_stems/`
  * Dentro de dicha subcarpeta se guardan los archivos resultantes con el siguiente nombre:
    * **Acapella:** `<nombre_cancion>_acapella.<ext>`
    * **Instrumental:** `<nombre_cancion>_instrumental.<ext>`
    * **Stems:** `<nombre_cancion>_stems_<nombre_pista>.<ext>` (un archivo por cada pista generada).
* **Prevención de sobrescritura (Numeración automática):**
  * Si se vuelve a ejecutar la misma tarea sobre una canción con el mismo nombre y ya existe un resultado previo en destino, la aplicación **no sobrescribirá** los archivos anteriores; numerará automáticamente la nueva carpeta y/o archivos (por ejemplo, `_1`, `_2`, `_3`…) para garantizar nombres únicos.

---

## 7. Cancelación Transaccional y Manejo de Errores

### 7.1. Cancelación Limpia de Tareas y Descargas
* El usuario puede **cancelar en cualquier momento** tanto una descarga de assets en curso como una tarea de procesamiento de audio en ejecución.
* **Comportamiento transaccional:** Si una descarga o una tarea se cancela antes de finalizar, la operación debe revertirse por completo de modo que **no quede ningún archivo parcial, temporal ni residual en el disco duro** referente a la operación cancelada.

### 7.2. Gestión de Errores e Información al Usuario
La aplicación debe detectar y comunicar mediante mensajes claros y comprensibles cualquier incidencia operativa, incluyendo al menos:
* **Sin conexión a internet:** Aviso claro cuando no sea posible descargar componentes o modelos, permitiendo reintentar más tarde.
* **Asset inaccesible por URL o error de integridad (SHA-256):** Información explícita al usuario si no se puede acceder o descargar un asset concreto desde su URL configurada o falla su verificación de integridad.
* **Espacio insuficiente en disco:** Validación previa antes de iniciar descargas o ejecutar tareas, informando al usuario de la falta de espacio disponible.
* **Archivo de audio no válido o corrupto:** Aviso comprensible si el usuario intenta cargar un archivo dañado o en un formato no soportado.

---

## 8. Configuración, Rutas e Internacionalización

### 8.1. Gestión de Carpetas y Configuración Persistente
* **Carpeta de resultados configurable desde la UI:**
  * El usuario puede elegir la carpeta de destino donde se guardarán automáticamente las subcarpetas y archivos resultantes de las tareas.
  * Cualquier ruta personalizada por el usuario queda guardada en la configuración persistente de la aplicación.
* **Almacenamiento gestionado de modelos:**
  * Los modelos y assets descargados se almacenan automáticamente en la ruta por defecto gestionada por la aplicación dentro del entorno de usuario del sistema operativo (no configurable manualmente en v0.1).
* **Valores por defecto multiplataforma:**
  * La configuración persistente define rutas por defecto válidas y accesibles dentro del entorno de usuario en **Windows**, **Linux** y **macOS**.
* **Definición de recursos por tarea y nivel:**
  * La configuración/catálogo de la aplicación contempla la correspondencia de qué modelos y URLs de descarga se utilizan para cada tarea (**Acapella**, **Instrumental**, **Stems**) en cada nivel de potencia (**Ligero**, **Normal**, **Estudio**).

### 8.2. Soporte Multiidioma (Internacionalización)
* La interfaz gráfica incluye un **selector de idioma** accesible para el usuario (en cabecera y Ajustes) que actualiza todos los textos visibles de la aplicación.
* Todos los textos de la interfaz deben gestionarse mediante archivos de idioma externos separados, facilitando el mantenimiento y la futura incorporación de nuevos idiomas.
* **Idiomas iniciales (v0.1), detección automática y orden obligatorio:** **Catalán (`CAT`)**, **Español (`ES`)** e **Inglés (`EN`)**, mostrados siempre en el orden **`CAT | ES | EN`** (`Català`, `Español`, `English`). En el primer arranque (sin `config.json` o sin idioma guardado), se selecciona automáticamente el idioma del sistema operativo si es `es*`, `ca*`/`cat*` o `en*`; en caso contrario (otro idioma o detección fallida), el idioma por defecto (*fallback*) es **inglés (`EN`)**. Una vez elegido y guardado un idioma manualmente en `config.json`, esa preferencia prevalece siempre sobre el idioma del SO.

### 8.3. Desinstalación Limpia Completa
El usuario debe poder **desinstalar Alchemix por completo** de forma transparente, segura y sin residuos gestionados:

* **Elementos eliminados (alcance gestionado):**
  * Archivos de la aplicación gestionados (incluido `app/` en Windows, `Alchemix.app` en macOS o el archivo `.AppImage` en Linux cuando se desinstala desde la app), entorno aislado de motores de inferencia (`.venv/`), Python y cachés aislados de `uv` (`uv/` dentro del directorio gestionado de datos), modelos descargados (`models/`), registros de diagnóstico (`logs/`), archivo de configuración persistente (`config.json`) y cachés, preferencias, estado guardado o integraciones de escritorio gestionadas explícitamente por el sistema operativo.
  * **No interferencia con el sistema:** la desinstalación **nunca** modifica ni elimina la instalación global de Python, el `uv` global del usuario ni la variable de entorno `PATH` del sistema operativo.
* **Protección obligatoria de los audios exportados (`output_dir`):**
  * Los archivos de audio exportados por el usuario (**Acapella**, **Instrumental** y **Stems**) ubicados en la carpeta de resultados configurada (`output_dir`) **no se eliminan jamás**.
  * Si por error `output_dir` estuviera ubicada dentro del directorio gestionado de la aplicación, la desinstalación protege íntegramente `output_dir` (eliminando únicamente los elementos gestionados externos a ella) y muestra un aviso explícito al usuario.
* **Transparencia y confirmación explícita:**
  * Antes de eliminar ningún archivo, la aplicación, el desinstalador del SO o la herramienta CLI presentan información clara de qué se **eliminará** (**aplicación**, **modelos**, **motores `.venv`**, **entorno `uv` aislado**, **registros `logs/`**, **configuración y cachés**) y qué se **conservará** (los audios exportados en `output_dir`), y exigen confirmación explícita del usuario. En CLI se muestra además el desglose y espacio total en disco que se va a liberar.
* **Vías de desinstalación por sistema operativo:**
  * **Windows (`Uninstall.exe` vía sistema operativo):** la desinstalación oficial se realiza desde el propio SO (**Configuración → Aplicaciones** o **Panel de Control → Programas y características**), ejecutando el desinstalador NSIS (`Uninstall.exe`), que elimina por completo `%LOCALAPPDATA%\Alchemix` (`.venv/`, `models/`, `logs/`, `uv/`, `app/`), `%APPDATA%\Alchemix` (`config.json`), accesos directos y entradas del registro — **protegiendo siempre `output_dir`**. Las **actualizaciones/reinstalaciones** ejecutando el instalador encima de una versión previa **siguen preservando** `models/`, `.venv/`, `uv/` y `config.json`. En la ventana de **Ajustes** de Windows, en lugar de duplicar el botón de desinstalación directa, se muestra un aviso localizado y un botón de acceso directo a **Configuración → Aplicaciones**.
  * **macOS y Linux (botón en Ajustes sin rastros):** en **Ajustes** se ofrece la acción discreta de peligro **«Desinstalar Alchemix…»** (trilingüe **`CAT | ES | EN`**: *«Desinstal·lar Alchemix…»* / *«Desinstalar Alchemix…»* / *«Uninstall Alchemix…»*), que abre el diálogo de confirmación explícita. Al confirmar, la aplicación cancela cualquier operación activa, se cierra limpiamente y completa en diferido el borrado íntegro de todos los rastros explícitos de Alchemix (datos, configuración, cachés, preferencias, estado guardado, WebKit/HTTPStorages, entradas `.desktop`/iconos en Linux, `.venv/`, `models/`, `logs/`, `uv/` aislado y el propio `Alchemix.app` o `.AppImage`), dejando el equipo sin residuos gestionados y conservando siempre `output_dir`.
  * **Desde línea de comandos (CLI):** script autónomo multiplataforma (`scripts/uninstall.py`) con modo de simulación previa (`--dry-run`) que muestra qué se eliminaría, el tamaño total y la ruta protegida `output_dir` sin modificar el disco.
* **Protección en entorno de desarrollo:** ejecutar la desinstalación sobre una copia de repositorio de desarrollo (`git`) nunca elimina silenciosamente archivos de código fuente.
