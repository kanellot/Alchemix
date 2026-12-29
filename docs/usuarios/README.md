---
doc_id: DOC-USER-INDEX
version: "0.1.4"
status: "draft"
applies_to_app: "0.1.x"
last_updated: "2026-12-29"
---

# Guía de Usuario — Alchemix (v0.1)

**Alchemix** es una aplicación de escritorio **100 % local y de código abierto** para separar pistas de audio con inteligencia artificial directamente en tu ordenador, sin cuentas, sin tokens y sin subir tus canciones a la nube.

> **Nota de *Alpha Testing* (`v0.1.0-alpha.1`):**
> * **Instaladores aún sin firma comercial:** En esta prerelease de pruebas, **Windows SmartScreen** o **macOS Gatekeeper** pueden mostrar un aviso de editor no verificado al abrir el instalador. Asegúrate de descargar el archivo únicamente desde los **GitHub Releases oficiales** y verificar su suma SHA-256 con `SHA256SUMS.txt`.
> * **Licencias:** Alchemix se distribuye bajo licencia **MIT** ([`LICENSE`](../../LICENSE)). El listado completo de licencias de terceros se publica en `THIRD_PARTY_LICENSES.md` *(incluido en el repositorio/release)*.

---

## 1. Qué puedes hacer en Alchemix v0.1

En esta primera versión puedes trabajar con **un archivo de audio original a la vez** y ejecutar cualquiera de estas tres tareas:

* **Extraer Acapella:** aísla la voz principal de la canción.
* **Conseguir Instrumental:** elimina la voz y conserva la base instrumental limpia (en **Modo Estudio** combina dos modelos de forma secuencial para máxima calidad).
* **Separar por pistas (Stems):** divide la canción en pistas independientes sincronizadas (**4 pistas** en Modo Ligero; **6 pistas** en Modo Normal y Modo Estudio).

> **Privacidad y recursos:** Alchemix solo descarga los modelos de IA que tú eliges y los mantiene en tu equipo. Mientras no estás procesando audio, **no queda ningún modelo cargado en memoria (VRAM/RAM)**.

---

## 2. Instalación, actualización y asistente de primer arranque (`02`)

La aplicación inicial ocupa poco espacio (`< 80 MB`) y prepara el entorno automáticamente en tu equipo (el Python gestionado y la caché de `uv` se guardan aislados dentro de la carpeta de datos de Alchemix, sin tocar tu Python ni `uv` globales).

### Cómo instalar o actualizar en cada sistema operativo

| Sistema operativo | Paquete oficial | Cómo instalar | Cómo actualizar encima sin perder tus datos |
| :--- | :--- | :--- | :--- |
| **Windows (x64)** | `Alchemix-x64-windows.exe` | Ejecuta el instalador NSIS; instala Alchemix en `%LOCALAPPDATA%\Alchemix\app` y crea los accesos directos del menú Inicio (y opcionalmente Escritorio). | Ejecuta el nuevo `.exe` encima de la instalación actual: **conserva** tus modelos (`models/`), tu entorno (`.venv/` y `uv/`), tus ajustes (`config.json`) y tus audios (`output_dir`). |
| **macOS (Apple Silicon `arm64`)** | `Alchemix-arm64-macos.dmg` | Abre el `.dmg` y arrastra **`Alchemix.app`** a la carpeta **`Aplicaciones`**. | Abre el nuevo `.dmg`, arrastra **`Alchemix.app`** a **`Aplicaciones`** y elige **Reemplazar**: **conserva** tus modelos, `.venv/`, `uv/`, `config.json` y `output_dir`. |
| **Linux (`x86_64`)** | `Alchemix-x86_64-linux.AppImage` | Concede permiso de ejecución (`chmod +x Alchemix-x86_64-linux.AppImage`) y ábrelo (o muévelo a tu carpeta habitual de aplicaciones, p. ej. `~/Applications/`). | Sustituye el archivo `.AppImage` por la nueva versión (mantén el permiso de ejecución): **conserva** `~/.local/share/alchemix`, `~/.config/alchemix` y `output_dir`. |

> **Actualizaciones rápidas:** si la nueva versión no ha cambiado sus dependencias internas (`uv.lock`), Alchemix reutiliza directamente tu entorno existente sin volver a descargar PyTorch ni los modelos.

### Asistente de primer arranque

Al abrir Alchemix por primera vez aparece el **Asistente de Primer Arranque**:

1. **Idioma accesible desde el principio:** el idioma por defecto es **Español (`ES`)**. En la cabecera tienes siempre el selector en orden **`CAT | ES | EN`** (*Català*, *Español*, *English*).
2. **Detección automática de tu equipo:** Alchemix identifica tu sistema operativo (Windows, Linux o macOS), procesador, memoria RAM, tarjeta gráfica (GPU) y VRAM o memoria unificada, asignando automáticamente el mejor motor de inferencia disponible (y mostrando avisos si detecta controladores antiguos o falta de permisos).
3. **Elección de modo (`Ligero`, `Normal` o `Estudio`):**
   * Al elegir un modo, Alchemix prepara automáticamente **todos los archivos necesarios para las 3 tareas** (*Acapella*, *Instrumental* y *Stems*), sin necesidad de marcar opciones individuales.
   * Si un modo supera la capacidad detectada de tu equipo, aparece **deshabilitado (`No disponible`)** con una explicación clara del motivo.
4. **Confirmación y descarga segura:**
   * Antes de descargar nada, verás la lista de componentes, la **Descarga total** y el **Espacio libre** disponible en disco.
   * Al pulsar **`Confirmar e instalar`**, se abre el diálogo de descarga con **barra de progreso de mármol azul** y verificación de integridad **SHA-256**.
   * Puedes pulsar **`Cancelar descarga`** en cualquier momento: Alchemix borra los archivos parciales sin dejar residuos.

> **Código de colores de las barras de progreso:** la **barra azul** indica siempre **descargas o reparaciones de modelos**; la **barra roja** indica siempre **tareas de extracción de audio**.

---

## 3. Modos disponibles y requisitos de hardware

Cada modo almacena sus propios modelos de forma **atómica e independiente**. Los modos no comparten archivos entre sí: si instalas dos modos, cada uno ocupa su propia carpeta para que puedas borrar cualquier modo de forma limpia y exacta. Por este motivo, Alchemix muestra el tamaño de cada modo por separado y **no muestra un total global de espacio ocupado en disco**.

| Modo | Acapella (1 pista) | Instrumental (1 pista) | Stems (multipista) | Win/Linux VRAM (Mín. / Rec.) | Win/Linux RAM (Mín. / Rec.) | macOS Apple Silicon (Mín. / Rec.) | Tamaño aprox. |
| :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **Modo Ligero** *(Ultrarrápido)* | `MDX23C InstVoc HQ` | `MDX23C InstVoc HQ` *(compartido dentro del modo)* | `HTDemucs v4` (4 pistas: Voz, Batería, Bajo, Otros) | 0 GB (CPU/iGPU) / ≥ 4 GB | 8 GB / 16 GB | 8 GB / 16 GB | ~600 MB |
| **Modo Normal** *(Equilibrado)* | `Mel-Band RoFormer Vocals` | `Mel-Band RoFormer Inst` | `HTDemucs 6s` (6 pistas: Voz, Batería, Bajo, Guitarra, Piano, Otros) | 6 GB (GPU dedicada) / 8–10 GB | 8 GB / 16 GB | 16 GB / 16–24 GB | ~1.200 MB |
| **Modo Estudio** *(Máxima fidelidad)* | `BS-RoFormer Viperx 1297` | Ensemble secuencial (`BS-RoFormer Viperx 1297` + `Mel-Band RoFormer Inst`) | `BS-RoFormer-SW` (6 pistas: Voz, Batería, Bajo, Guitarra, Piano, Otros) | 8 GB (*chunking* en 6s) / ≥ 12 GB | 16 GB / 32 GB | 24 GB / ≥ 32 GB | ~1.275 MB |

**Compatibilidad de GPU vs. solo CPU (resumen por sistema operativo):**

En **Alchemix v0.1** se utiliza un único motor unificado (**PyTorch** con modelos `.ckpt`/`.th`) para garantizar máxima estabilidad y calidad en todos los equipos:

| Sistema operativo | Tu tarjeta gráfica / equipo | ¿Usa GPU o CPU? | Modos disponibles |
| :--- | :--- | :---: | :--- |
| **Windows / Linux** | NVIDIA **GTX 16xx o RTX 20–50** (`>= sm_75`, CUDA `cu130`) | **GPU** | Según VRAM: **Ligero** (`< 6 GB`), **Ligero + Normal** (`6–8 GB`), **los 3 modos** (`≥ 8 GB`; *chunking* automático si `< 12 GB`) |
| **Windows / Linux** | NVIDIA **GTX 10xx / GTX 9xx** o más antiguas (`< sm_75`) | **CPU** | **Solo Modo Ligero** |
| **Windows 11** | AMD **RDNA 3/4** (RX 7000 / RX 9000 / Ryzen AI) | **CPU** *(pendiente de integración de wheels oficiales AMD ROCm para Windows 11)* | **Solo Modo Ligero** hasta que esté disponible el soporte ROCm oficial en Win11 |
| **Windows 10** | AMD RDNA 3/4 | **CPU** | **Solo Modo Ligero** |
| **Windows** | AMD **RX 6000 o anteriores**, gráficas integradas antiguas, ARM/Snapdragon o sin GPU dedicada | **CPU** | **Solo Modo Ligero** |
| **Linux** | AMD con **ROCm** soportado y permisos en `/dev/kfd` | **GPU** | Según VRAM (`< 6` / `6–8` / `≥ 8 GB`) |
| **Windows / Linux** | Intel **Arc / Core Ultra** (`xpu`) | **GPU** | Según VRAM (`< 6` / `6–8` / `≥ 8 GB`) |
| **Linux** | Gráficas integradas antiguas o sin GPU compatible | **CPU** | **Solo Modo Ligero** |
| **macOS 14 o superior** | Apple Silicon (`M1`–`M4`, `arm64`, mediante `PyTorch MPS`) | **GPU** | **Ligero** (`< 16 GB`), **Ligero + Normal** (`16–24 GB`), **los 3 modos** (`≥ 24 GB` de memoria unificada) |
| **macOS** | Mac **Intel** (`x86_64`) o macOS `< 14` | **CPU** | **Solo Modo Ligero** |

* **En resumen:** si tu equipo trabaja **en CPU** (por ejemplo, sin GPU dedicada, con una NVIDIA GTX 10xx o anterior, AMD RX 6000 o anterior en Windows, o Mac Intel), Alchemix funciona correctamente en **Modo Ligero** y mantiene bloqueados **Normal** y **Estudio** para evitar errores de memoria o tiempos excesivos. En versiones futuras (v0.2+) se podrán valorar aceleradores opcionales adicionales (como CUDA `cu126`, ONNX/DirectML, OpenVINO o Apple MLX nativo).

---

## 4. Cargar una canción

En la vista principal (**`Archivo Original`**):

1. **Arrastra y suelta** un archivo de audio sobre la zona de carga o pulsa **`+ Cargar archivo`** para abrir el selector del sistema.
2. **Formatos obligatorios:** **`WAV`**, **`FLAC`** y **`MP3`**. También se admiten los formatos nativos adicionales **`OGG`** y **`AIFF` / `AIF`**.
3. Una vez cargado, verás la **forma de onda** completa y los controles del reproductor:
   * **Reproducir / Pausar** con contador de tiempo (`actual / total`).
   * **Clic en cualquier punto de la onda** para saltar al instante exacto.
   * **Control de volumen** general.

Si intentas cargar un archivo dañado o de un formato no admitido, aparecerá un aviso sin afectar a la canción que tuvieras cargada antes.

---

## 5. Extraer Acapella, Instrumental o Stems

Con una canción cargada, pulsa el botón principal centrado (su etiqueta cambia según el idioma activo):

* Español (`ES`): **`✦ DALE VA`**
* Catalán (`CAT`): **`✦ FOT-LI`**
* Inglés (`EN`): **`✦ JUST DO IT`**

Qué ocurre al pulsarlo:

* **Si no tienes ningún modo instalado:** Alchemix te lleva directamente a **Gestión de Modos y Modelos** con un aviso indicando que debes descargar al menos un modo para procesar audio.
* **Si al modo activo le falta algún archivo o está dañado:** se muestra un aviso para ir a Gestión de Modos y pulsar **`Reparar`**.
* **Si el modo activo está listo:** se abre el diálogo de extracción con las 3 opciones siempre habilitadas (**Extraer Acapella**, **Conseguir Instrumental** y **Separar por pistas (Stems)**). Elige una y pulsa **`Iniciar extracción`**.

Durante el proceso verás el diálogo con la **barra de progreso de mármol rojo** y la fase actual (*Preparando audio*, *Ejecutando separación de pistas*, *Guardando archivos WAV en destino*). Si pulsas **`Cancelar tarea`**, el subproceso se detiene al instante y **se eliminan todos los archivos temporales sin dejar residuos**.

---

## 6. Reproductor multipista y comportamiento del audio

Cuando la tarea termina, el resultado aparece en la zona inferior de la vista principal (siempre muestra **únicamente el resultado de la última tarea ejecutada**; al cargar otra canción o lanzar una nueva tarea, el resultado anterior desaparece de la pantalla):

* **Acapella o Instrumental (1 pista):** forma de onda completa con reproducción, salto por clic y volumen.
* **Stems (4 o 6 pistas sincronizadas):** todas las pistas se reproducen en perfecta sincronía con el mismo punto de inicio. Cuando hay **6 o más pistas** y no caben verticalmente, se activa un **desplazamiento (*scroll*) vertical interno** con el mismo estilo de piedra tallada de la interfaz.
* **Controles por pista:**
  * **`S` (Solo):** escucha únicamente la pista (o pistas) marcada(s) en Solo.
  * **`M` (Silenciar / Mute):** silencia esa pista mientras siguen sonando las demás.
  * Los cambios de Solo/Mute aplican una transición suave para evitar chasquidos.
* **Pausa mutua entre reproductores:** el reproductor del **Archivo Original** y el de **Resultados** nunca suenan a la vez. Al pulsar *Reproducir* en uno, el otro se pausa automáticamente.
* **Detención automática global (`stopAll()`):** el audio solo suena mientras estás en la vista principal usando los controles de reproducción. Cualquier otra acción o cambio de vista (pulsar el botón principal, abrir un diálogo, ir a **Modelos y espacio** o **Ajustes**, cambiar el idioma, cargar otra canción o iniciar una tarea) **detiene inmediatamente toda reproducción activa**.

---

## 7. Guardado automático y organización de archivos

Alchemix guarda automáticamente los resultados en tu disco en formato **`WAV` PCM 24-bit (44.1 kHz)** sin pasos extra.

Debajo del panel de resultados tienes siempre visible la barra **`Carpeta de guardado:`** junto al botón **`Abrir carpeta`**:

* Antes de procesar una canción (o sin resultado activo), muestra tu **carpeta de salida configurada** (o la ruta por defecto).
* Tras completar una tarea, muestra la **subcarpeta concreta generada** para ese resultado.

**Rutas por defecto según el sistema operativo:**

* **Windows:** `%USERPROFILE%\Music\Alchemix`
* **Linux:** `~/Music/Alchemix`
* **macOS:** `~/Music/Alchemix`

**Estructura de carpetas y nombres (sin sobrescritura):**

* `<nombre_cancion>_acapella/<nombre_cancion>_acapella.wav`
* `<nombre_cancion>_instrumental/<nombre_cancion>_instrumental.wav`
* `<nombre_cancion>_stems/<nombre_cancion>_stems_<pista>.wav` (p. ej. `vocals`, `drums`, `bass`, `guitar`, `piano`, `other`)

Si repites la misma tarea sobre una canción con el mismo nombre, Alchemix **nunca sobrescribe** archivos anteriores: añade un sufijo numérico automático (`_1`, `_2`, `_3`…).

---

## 8. Gestión de Modos y Modelos (`05`)

Pulsa **`Modelos y espacio`** en la cabecera para administrar tus modos instalados:

* **Tarjetas (pergaminos) de modo:** muestran los modelos asignados a *Acapella*, *Instrumental* y *Stems* en cada nivel. **Los modos que no están descargados muestran un candado** y no se pueden activar hasta descargarlos desde la tabla inferior.
* **Tabla de acciones por modo:** muestra el tamaño individual de cada modo, su estado (`Activo e instalado`, `Instalado`, `Incompleto`, `No instalado`) y sus acciones directas:
  * **`↓ Descargar`:** descarga de forma atómica ese modo (con la barra de progreso azul) **sin tocar ni borrar otros modos ya instalados**. No existe ninguna pregunta automática de «conservar vs. eliminar modo anterior».
  * **`Reparar`:** aparece cuando falta algún archivo o no supera la verificación SHA-256; redescarga solo los archivos dañados o ausentes de ese modo.
  * **`Eliminar`:** borra por completo la carpeta de ese modo y libera exactamente el espacio que ocupaba. Puedes eliminar **cualquier modo instalado, incluido el modo activo o el último modo instalado**:
    * Si borras el modo activo y quedan otros, Alchemix activa automáticamente otro modo instalado disponible.
    * Si borras todos los modos, podrás volver a descargar uno en cualquier momento antes de tu próxima extracción.
* **Barra inferior:** indica el **Motor de inferencia** activo en tu equipo y si cuenta con aceleración por hardware o está ejecutándose en CPU.

---

## 9. Ajustes (`06`)

Pulsa **`Ajustes`** en la cabecera para cambiar:

* **Carpeta de resultados:** pulsa **`Cambiar carpeta`** para elegir dónde se guardarán automáticamente tus nuevas extracciones.
* **Almacenamiento de modelos (gestionado):** en v0.1 los modelos se guardan automáticamente en la carpeta estándar gestionada por la aplicación según tu sistema operativo (no es configurable manualmente):
  * **Windows:** `%LOCALAPPDATA%\Alchemix\`
  * **Linux:** `~/.local/share/alchemix/`
  * **macOS:** `~/Library/Application Support/Alchemix/`
* **Idioma de la interfaz:** selector **`CAT | ES | EN`**. El cambio se aplica al instante sin reiniciar y se guarda para futuros arranques.
* **Logs de diagnóstico:** interruptor **«Logs de diagnóstico»** (activado por defecto en la serie `0.1.x`; puedes desactivarlo en cualquier momento y aplicar el cambio con *Guardar cambios*). Alchemix conserva hasta **5 archivos rotativos** de sesión en texto plano dentro de `<data_dir>/logs/` (ocultando siempre tokens de sesión) y ofrece el botón **«Abrir carpeta de logs»** para localizarlos fácilmente al reportar incidencias.
* **Desinstalación:**
  * En **Windows**, muestra un aviso y un botón de acceso directo a **Configuración → Aplicaciones**, donde se ejecuta el desinstalador oficial del sistema operativo (`Uninstall.exe`).
  * En **macOS y Linux**, ofrece el botón **«Desinstalar Alchemix…»** para eliminar por completo la aplicación y todos sus rastros gestionados (ver sección 11).

---

## 10. Solución de problemas y alertas (`07`)

### Avisos y errores frecuentes

| Alerta en pantalla | Qué significa | Cómo solucionarlo |
| :--- | :--- | :--- |
| **Sin conexión a internet** | No hay acceso para descargar modelos desde internet. | Comprueba tu conexión y pulsa **`Reintentar`**. Tus modelos ya descargados siguen funcionando con normalidad en local. |
| **Recurso de modelo inaccesible** | El servidor remoto devolvió un error (404/403/5xx) al descargar un asset. | Espera unos minutos y reintenta, o revisa si un firewall o proxy bloquea la descarga. |
| **Error de integridad (SHA-256)** | Un archivo descargado no coincidía con su firma SHA-256 y se descartó automáticamente. | Reintenta la descarga desde **Modelos y espacio** (`↓ Descargar` o **`Reparar`**). |
| **Espacio insuficiente en disco** | No hay espacio libre suficiente para completar la descarga (`≥ 1,5×` el tamaño pendiente) o la extracción (`≥ 2,0×` el tamaño estimado de salida). | Libera espacio, elimina un modo que no uses en **`Gestionar espacio`** o cambia la carpeta de resultados en **Ajustes**. |
| **Archivo de audio no válido** | El archivo está dañado, truncado o en un formato no soportado. | Pulsa **`Elegir otro archivo`** y usa `WAV`, `FLAC`, `MP3`, `OGG` o `AIFF`. |
| **Modo no disponible para tu motor** | Intentaste descargar o activar un modo (`Normal` o `Estudio`) que tu configuración actual (por ejemplo, **CPU**) no soporta. | Usa **Modo Ligero**, que está optimizado para funcionar en CPU y cualquier equipo. |
| **Sin modo instalado** | Intentaste extraer audio sin ningún modo descargado. | Ve a **`Ir a Modelos`** y descarga un modo compatible con tu equipo. |
| **Modo incompleto** | Falta algún archivo del modo activo o está corrupto. | Pulsa **`Reparar modo`** en **Modelos y espacio**. |
| **Memoria insuficiente durante la extracción** | La GPU o la RAM se quedaron sin memoria durante el procesamiento. | Cierra otras aplicaciones pesadas (navegadores, juegos, editores) o cambia a un modo más ligero (**Normal** o **Ligero**). |

### Problemas específicos de controladores y aceleración GPU

* **Tarjeta NVIDIA antigua o controlador desactualizado** (`WARN_NVIDIA_DRIVER_OUTDATED`):
  * En Alchemix v0.1, la aceleración GPU NVIDIA (`cuda` `cu130`) requiere tarjetas **GTX 16xx / RTX 20–50** o posteriores y controladores actualizados.
  * **Solución:** si tienes una GPU compatible, actualiza tus drivers desde la web oficial de NVIDIA (o el gestor de paquetes de tu distribución en Linux). Si usas una **GTX 10xx / GTX 9xx** o prefieres no actualizar, Alchemix utiliza **CPU** de forma segura en **Modo Ligero**.
* **Linux AMD sin permisos en `/dev/kfd`** (`WARN_LINUX_KFD_PERMISSIONS`):
  * Tu usuario no tiene permisos de lectura/escritura sobre `/dev/kfd`, por lo que Alchemix degrada automáticamente a **CPU** (solo **Modo Ligero**).
  * **Solución:** añade tu usuario a los grupos `render` y `video`, cierra sesión y vuelve a entrar (o reinicia):
    ```bash
    sudo usermod -aG render,video $USER
    ```

> **Cierres inesperados:** si el ordenador se apaga o la aplicación se cierra de forma abrupta durante una tarea o descarga, Alchemix limpia automáticamente los restos temporales (`.tmp_*` en la carpeta de resultados y `*.part` en la carpeta de modelos) en el siguiente arranque.

---

## 11. Desinstalación limpia completa

Si quieres eliminar **Alchemix** de tu equipo, puedes desinstalarlo por completo **sin tocar jamás tus audios exportados (`output_dir`), tu Python global, tu `uv` global ni la variable `PATH` de tu sistema**.

### Qué se elimina y qué se conserva

* **Se elimina:**
  * La propia aplicación (`%LOCALAPPDATA%\Alchemix\app` + accesos directos + registro en Windows; `Alchemix.app` en macOS; `.AppImage` + accesos `.desktop`/iconos en Linux).
  * Entorno de motores de inferencia (`.venv/`).
  * Entorno Python y caché aislados de `uv` (`uv/` dentro de la carpeta de datos de Alchemix).
  * Todos los modelos descargados (`models/`).
  * Registros de diagnóstico (`logs/`).
  * Configuración persistente (`config.json`).
  * Cachés, preferencias y estado guardado explícitos del sistema operativo (macOS `~/Library/...` y Linux `~/.cache/alchemix`, `~/.local/state/alchemix`).
* **Se conserva siempre:**
  * **Todos tus audios exportados (`WAV`)** en tu carpeta de resultados (`output_dir`, por defecto `Music/Alchemix`).
  * Si por error configuraste `output_dir` dentro de una carpeta gestionada de Alchemix, el desinstalador **protege tu carpeta de audios**, elimina únicamente el resto de archivos gestionados y te muestra un aviso explícito.

### Resumen rápido por sistema operativo

| Sistema operativo | Vía recomendada | Qué incluye | Método manual / CLI alternativo |
| :--- | :--- | :--- | :--- |
| **Windows** | **Desde el SO:** *Configuración → Aplicaciones* → **Alchemix** → *Desinstalar* (accesible también desde *Ajustes*) | Elimina `%LOCALAPPDATA%\Alchemix` (`.venv/`, `models/`, `logs/`, `uv/`, `app/`), `%APPDATA%\Alchemix` (`config.json`), accesos directos y claves del registro. Conserva `output_dir`. | Panel de Control → *Programas y características* → `Uninstall.exe` *(o `python scripts/uninstall.py` para limpieza manual de datos)* |
| **macOS** | **Desde Ajustes:** *Ajustes → «Desinstalar Alchemix…»* | Elimina `Alchemix.app`, `~/Library/Application Support/Alchemix` (`.venv/`, `models/`, `logs/`, `uv/`, `config.json`) y todas las carpetas explícitas de `~/Library/` (ver abajo). Conserva `output_dir`. | Mover `Alchemix.app` a la Papelera y ejecutar `scripts/uninstall.py --include-os-traces` (o borrar manualmente las rutas de la lista inferior) |
| **Linux** | **Desde Ajustes:** *Ajustes → «Desinstalar Alchemix…»* | Elimina el archivo `.AppImage`, `~/.local/share/alchemix`, `~/.config/alchemix`, `~/.cache/alchemix`, `~/.local/state/alchemix`, `.desktop` e iconos `alchemix`. Conserva `output_dir`. | Borrar el `.AppImage` y ejecutar `scripts/uninstall.py --include-os-traces` (o borrar manualmente las rutas de la lista inferior) |

### Opción A — Windows (desde el sistema operativo)

En Windows la desinstalación se realiza con el desinstalador oficial **`Uninstall.exe`** para eliminar correctamente binarios, datos en `AppData`, accesos directos y entradas del registro:

1. Cierra Alchemix si está abierto (también puedes pulsar el botón de **Ajustes** para abrir directamente la pantalla del sistema).
2. Abre **Configuración → Aplicaciones → Aplicaciones instaladas** *(o **Panel de Control → Programas y características**)*.
3. Busca **Alchemix** y pulsa **Desinstalar**.
4. El desinstalador elimina por completo:
   * `%LOCALAPPDATA%\Alchemix` (incluyendo `.venv/`, `models/`, `logs/`, `uv/` y `app/`).
   * `%APPDATA%\Alchemix` (`config.json`).
   * Accesos directos del menú Inicio y del Escritorio.
   * Claves del registro `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix` y `HKCU\Software\Alchemix`.
5. Tu carpeta de audios (`output_dir`, por defecto `%USERPROFILE%\Music\Alchemix`) permanece intacta.

### Opción B — macOS y Linux (desde `Ajustes`, sin rastros)

1. Abre **Ajustes** (`06`) en la cabecera.
2. Pulsa **«Desinstalar Alchemix…»** *(en `CAT`: «Desinstal·lar Alchemix…»; en `EN`: «Uninstall Alchemix…»)*.
3. Revisa el diálogo de confirmación, que detalla qué se va a **eliminar** y qué se va a **conservar** (`output_dir`).
4. Al confirmar, Alchemix cancela cualquier operación activa, se cierra limpiamente y borra en diferido todos los rastros gestionados, incluido **`Alchemix.app`** (macOS) o el archivo **`.AppImage`** (Linux).

### Opción C — Rutas explícitas para revisión o borrado manual

* **Windows:**
  * `%LOCALAPPDATA%\Alchemix` *(datos: `.venv/`, `models/`, `logs/`, `uv/`, `app/`)*
  * `%APPDATA%\Alchemix` *(`config.json`)*
* **macOS:**
  * `Alchemix.app` *(normalmente en `/Applications/Alchemix.app`)*
  * `~/Library/Application Support/Alchemix` *(datos: `.venv/`, `models/`, `logs/`, `uv/`, `config.json`)*
  * `~/Library/Caches/Alchemix`
  * `~/Library/Caches/com.alchemix.desktop`
  * `~/Library/Logs/Alchemix`
  * `~/Library/Preferences/com.alchemix.desktop.plist`
  * `~/Library/Saved Application State/com.alchemix.desktop.savedState`
  * `~/Library/WebKit/com.alchemix.desktop`
  * `~/Library/HTTPStorages/com.alchemix.desktop`
* **Linux:**
  * El archivo `Alchemix-*.AppImage` donde lo hayas guardado
  * `$XDG_DATA_HOME/alchemix` *(o `~/.local/share/alchemix`)*
  * `$XDG_CONFIG_HOME/alchemix` *(o `~/.config/alchemix`)*
  * `$XDG_CACHE_HOME/alchemix` *(o `~/.cache/alchemix`)*
  * `$XDG_STATE_HOME/alchemix` *(o `~/.local/state/alchemix`)*
  * `~/.local/share/applications/alchemix*.desktop` *(si existen)*
  * Iconos `alchemix` en `~/.local/share/icons/` *(si existen)*

### Opción D — Desde la línea de comandos (`scripts/uninstall.py`)

También puedes ejecutar el script autónomo incluido con la aplicación (no requiere paquetes externos):

```bash
# Vista previa segura: muestra qué se borraría, el tamaño a liberar y la carpeta de audios protegida
python scripts/uninstall.py --dry-run

# Desinstalación real (solicita confirmación interactiva)
python scripts/uninstall.py

# Desinstalación sin pregunta interactiva
python scripts/uninstall.py --yes

# Incluir ruta explícita del .app (macOS) o .AppImage (Linux) y rastros explícitos del SO
python scripts/uninstall.py --yes --include-os-traces --app-path "/ruta/a/Alchemix.app"
```

> **Flags opcionales útiles:** `--data-dir <ruta>`, `--config-dir <ruta>`, `--output-dir <ruta>`, `--app-path <ruta>`, `--include-os-traces`, `--wait-pid <pid>` y `--remove-self`. Si pasas `--data-dir` sin `--config-dir`, el script no toca tu configuración global ni las rutas adicionales de SO (salvo que añadas `--include-os-traces`).
>
> **Entorno de desarrollo:** si ejecutas Alchemix directamente desde un repositorio `git` de desarrollo, la desinstalación automática se desactiva de forma segura para evitar eliminar archivos de código por error.
