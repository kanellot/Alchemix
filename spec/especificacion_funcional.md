---
doc_id: SPEC-FUNC
version: "0.1.0"
spec_series: "0.1"
status: "approved"
applies_to_app: "0.1.x"
last_updated: "2026-12-17"
---

# Especificación Funcional — kAudio Studio (v0.1)

> **Propósito del documento:** Definir de forma clara y completa el comportamiento funcional y la experiencia de usuario (UX) de **kAudio Studio** para su primera implementación (v0.1). Las decisiones de arquitectura, stack tecnológico, motores concretos y formatos internos de modelos se abordarán posteriormente en el documento de Especificación Técnica.

---

## 1. Visión General del Producto

**kAudio Studio** es una aplicación de escritorio multiplataforma que permite manipular archivos de audio (canciones) de forma **100 % local** mediante modelos de inteligencia artificial, sin depender de servicios en la nube.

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

1. **Idioma inicial accesible:**
   * Aunque el **español** es el idioma por defecto, el selector de idioma está disponible desde el inicio para que el usuario pueda cambiar a inglés si lo prefiere.
2. **Detección automática del equipo:**
   * La aplicación identifica automáticamente el sistema operativo (Windows, Linux o macOS) y las capacidades de hardware disponibles en la máquina.
3. **Selección del nivel de capacidad (Profesionalidad):**
   * El usuario puede elegir entre tres niveles de funcionamiento:
     * **Modo Ligero / Ultrarrápido:** Pensado para equipos poco potentes o usuarios que desean ocupar poco espacio en disco.
     * **Modo Normal:** Nivel intermedio con mayor calidad y modelos más capaces.
     * **Modo Estudio / Profesional:** Máxima capacidad y calidad de procesamiento.
   * **Restricción por hardware:** Las opciones que superen la capacidad real del equipo detectado estarán restringidas o deshabilitadas, mostrando una explicación contextual clara del motivo.
4. **Selección de tareas a instalar:**
   * Un cuadro de diálogo permite marcar qué funciones se desean utilizar:
     * Extraer Acapella.
     * Conseguir versión Instrumental.
     * Separar por pistas (Stems).
   * El usuario puede seleccionar **una, dos o las tres opciones**. Esto determina exactamente qué componentes se descargarán, evitando ocupar espacio innecesario si solo se necesita una funcionalidad concreta.
5. **Confirmación transparente de descargas y espacio en disco:**
   * Antes de iniciar cualquier descarga, la aplicación informa claramente al usuario de **qué componentes se van a descargar** y **cuánto espacio exacto ocuparán en el disco duro**, solicitando su confirmación y mostrando el progreso en todo momento.

---

## 4. Gestión Posterior de Niveles, Tareas y Assets Descargados

Dado que los componentes y modelos descargados pueden ocupar un volumen considerable en el disco duro, la interfaz proporciona un menú dedicado para administrarlos después de la instalación inicial:

* **Visibilidad del modo activo y consumo de espacio:**
  * En todo momento debe quedar claro **en qué nivel/modo está trabajando actualmente** la aplicación.
  * En el menú de gestión de modos y assets descargados, se muestra claramente **cuánto espacio ocupa cada asset o modo** individualmente y el **espacio total** que está utilizando la aplicación en disco con todos sus assets.
* **Añadir nuevas tareas:** Si en el primer arranque el usuario solo instaló una tarea (por ejemplo, Acapella), podrá habilitar y descargar posteriormente las tareas restantes (Instrumental o Stems).
* **Cambio de nivel de capacidad:** Si el hardware del equipo lo permite, el usuario puede cambiar en cualquier momento de nivel (por ejemplo, pasar de *Modo Ligero* a *Modo Normal* o *Modo Estudio* si busca mayor calidad).
  * **Descarga incremental:** Al cambiar de modo, únicamente se descargarán los elementos que cambien o falten respecto a los ya instalados.
  * **Conservación o sustitución opcional:** Cuando un cambio de modo implique nuevos componentes, la aplicación permitirá al usuario elegir entre:
    * **Eliminar** los elementos del modo anterior para liberar espacio en disco, o
    * **Conservar** ambos modos instalados para poder alternar entre ellos en el futuro sin volver a descargar nada.
* **Eliminación sencilla de assets:** El usuario podrá eliminar fácilmente desde este menú cualquier modelo o componente descargado para recuperar espacio en disco, con indicación clara del espacio que se liberará.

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
* La interfaz dispone de un botón principal de acción (por ejemplo, *"Extraer"*, etiqueta definitiva por concretar en diseño UI).
* Al pulsar este botón, se abre una ventana o diálogo donde el usuario selecciona la tarea a ejecutar:
  * **Extraer Acapella**
  * **Conseguir Instrumental**
  * **Separar por pistas (Stems)**
* **Disponibilidad condicionada:** Únicamente estarán habilitadas las opciones cuyos modelos y componentes necesarios estén actualmente descargados. Las opciones no instaladas mostrarán ayuda contextual indicando que requieren descarga previa.
* Durante la ejecución, la interfaz muestra el estado y progreso de la tarea de forma clara.

### 5.3. Reproductor y Visualización de Resultados
Una vez finalizada la tarea, los resultados se muestran en el **reproductor de resultados** de la interfaz:

* **Resultado de pista única (Acapella o Instrumental):**
  * Se presenta con un reproductor equivalente al del archivo original: visualización de forma de onda, reproducción completa, indicador de tiempo y selección libre del punto de inicio de escucha.
* **Resultado multipista (Separación por pistas / Stems):**
  * Se muestran todas las pistas generadas por el modelo correspondiente.
  * **Reproducción sincronizada:** El usuario puede reproducir todas las pistas simultáneamente de forma perfectamente sincronizada y elegir el punto de inicio común.
  * **Controles por pista:** Cada pista dispone de comandos individuales de **Solo** (escuchar únicamente esa pista) y **Mute** (silenciar esa pista concreta mientras suenan las demás).
* **Exclusividad entre reproductores:**
  * El reproductor del archivo original y el reproductor de resultados son independientes, pero **nunca pueden sonar ambos a la vez**: al pulsar *Play* en uno de los reproductores, si el otro estaba sonando, se pausará automáticamente.
* **Sustitución de resultados en pantalla:**
  * La vista de salida muestra siempre **exclusivamente el resultado de la última tarea ejecutada**.
  * Al cargar un nuevo archivo original o ejecutar una nueva tarea, los elementos visuales y el reproductor de salida se actualizan con el nuevo resultado, desapareciendo el anterior de la interfaz. No se mantiene un historial de escucha de resultados previos en la UI.

---

## 6. Guardado Automático y Nomenclatura de Archivos

* **Guardado automático y permanente en disco:**
  * Al finalizar correctamente una tarea, los archivos de audio resultantes se guardan **de forma automática y permanente** en la carpeta de destino configurada por el usuario.
  * De este modo, el usuario puede acceder a los archivos de inmediato desde el explorador de archivos de su sistema operativo sin pasos adicionales.
* **Formato de los archivos resultantes:**
  * Preferentemente `WAV` o `FLAC` (el formato exacto se definirá en la especificación técnica en función del formato nativo de salida de los modelos empleados).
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
* **Asset inaccesible por URL:** Información explícita al usuario si no se puede acceder o descargar un asset concreto desde su URL configurada.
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
* La interfaz gráfica incluye un **selector de idioma** accesible para el usuario que actualiza todos los textos visibles de la aplicación.
* Todos los textos de la interfaz deben gestionarse mediante archivos de idioma externos separados, facilitando el mantenimiento y la futura incorporación de nuevos idiomas.
* **Idiomas iniciales (v0.1):** **Español** (idioma por defecto) e **Inglés**.
