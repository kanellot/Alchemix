---
doc_id: RES-DEPLOY
version: "0.1.0"
status: "active"
last_updated: "2026-12-17"
---

# Estudio de Despliegue, CI/CD, Instalación Multiplataforma y Gestión de Modelos

> **Objetivo del documento:** Definir las estrategias técnicas más óptimas para estructurar el repositorio, automatizar el *building* de *releases* mediante CI/CD, detectar automáticamente el hardware del usuario final antes de instalar los motores de inferencia ([inference_engines.md](file:///c:/Users/kanel/kAduio_Studio/Research/inference_engines.md)) y gestionar de forma robusta la descarga y verificación de los modelos de IA ([models.md](file:///c:/Users/kanel/kAduio_Studio/Research/models.md)).

---

## 1. Resumen Ejecutivo y Estrategia de Distribución

Empaquetar una aplicación de IA en Python con soporte para **Windows (CUDA / GPU sin CUDA / CPU)**, **Linux** y **macOS** presenta tres restricciones físicas críticas:
1. **Tamaño de los *wheels* de GPU:** Solo `torch` con CUDA + cuDNN supera los **2.5 GB**; empaquetar múltiples backends juntos es inviable.
2. **Límite de GitHub Releases:** GitHub impone un límite estricto de **2 GiB (2,147,483,648 bytes) por archivo adjunto (*asset*)** en un *release*.
3. **Tamaño de los pesos de modelos:** La colección completa de [models.md](file:///c:/Users/kanel/kAduio_Studio/Research/models.md) suma entre **10 y 25+ GB** e incluye modelos con acceso *gated* (Meta SAM Audio).

### Comparativa de Estrategias de Distribución

| Estrategia | Tamaño del Instalador | Cumple límite 2 GiB GitHub | Experiencia de Usuario | Complejidad CI/CD | Recomendación |
| :--- | :---: | :---: | :--- | :---: | :--- |
| **Opción A: Thin Installer (Bootstrapper) + `uv` Runtime** | **30 – 80 MB** | **Sí (sobradamente)** | Excelente: 1 solo instalador por SO, detecta GPU y descarga solo su backend exacto. | Baja – Media | **Óptima (Recomendada)** |
| **Opción B: Fat Portable Bundles por Backend** *(PyInstaller / Nuitka + wheels preinstalados)* | 1.5 – 4+ GB por variante | **No** *(obliga a partir en `.z01/.z02` o usar S3/R2 externo)* | El usuario debe saber qué versión bajar (`win-cuda`, `win-dml`, `win-xpu`, `win-cpu`…). | Muy Alta (6+ builds gigantes) | Solo si se exige uso 100% *air-gapped* offline |
| **Opción C: Distribución Python Pura (`uv tool` / `pip` / Docker)** | < 5 MB (código) | Sí | Ideal para desarrolladores y Linux, pero hostil para usuarios finales no técnicos. | Muy Baja | **Complemento ideal** a la Opción A |

> **Arquitectura ganadora:** **Opción A (Thin Bootstrapper + `uv` + `python-build-standalone`)** para usuarios de escritorio (el mismo patrón consolidado por apps como *ComfyUI Desktop*) **+ Opción C (paquete PyPI/Wheel)** para desarrolladores y usuarios avanzados de Linux.

---

## 2. Estructura de Repositorio y Gestión de Dependencias Multi-Motor

### 2.1. Estructura de Carpetas Recomendada

```text
kAudio_Studio/
├── .github/
│   └── workflows/
│       ├── ci.yml                 # Linting, tests unitarios y validación de lockfiles
│       └── release.yml            # Build multiplataforma de instaladores ligeros + checksums
├── manifests/
│   └── models_manifest.json       # Catálogo versionado de modelos (URLs, SHA-256, licencias, modos)
├── launcher/                      # Bootstrapper ligero (sin PyTorch): detección HW + setup uv + GUI progreso
│   ├── detect_hardware.py         # Detección OS/GPU/VRAM/RAM con stdlib + ctypes (cero deps pesadas)
│   └── bootstrap.py               # Crea .venv aislado con uv e instala el extra exacto
├── src/
│   └── kaudio/
│       ├── core/                  # Lógica de negocio, pipelines encadenados, gestión de archivos audio/MIDI
│       ├── engines/               # Abstracción InferenceBackend (pytorch_backend, ort_backend, mlx_backend, ov_backend)
│       ├── models/                # Descargador (huggingface_hub/HTTP), verificador SHA-256, gestor de caché
│       ├── tasks/                 # Implementación de las 5 tareas (acapella, inst, stems, text_sep, midi)
│       └── ui/                    # Interfaz de usuario (Web UI local FastAPI+React / Qt / Tauri)
├── tests/
│   ├── unit/                      # Tests sin GPU (mocks + contratos de backends)
│   └── smoke/                     # Tests reales con modelos ultraligeros (Basic Pitch ONNX)
├── pyproject.toml                 # Definición de extras mutuamente excluyentes e índices explícitos uv
└── uv.lock                        # Lockfile multiplataforma reproducible
```

### 2.2. Gestión de Wheels Mutuamente Excluyentes con `uv`
En Python, `onnxruntime-gpu`, `onnxruntime-directml` y `onnxruntime-openvino` **no deben coexistir** en el mismo entorno virtual, y `torch` requiere índices de descarga distintos según el acelerador (`cu126`, `rocm6.2`, `xpu`, `cpu`).

La herramienta open source más óptima en 2026 para resolver esto es **`uv`** (Astral, licencia MIT/Apache-2.0):
* Instala *wheels* multi-gigabyte **10x–50x más rápido** que `pip`.
* Permite gestionar un **Python embebido portátil** (`python-build-standalone`) sin requerir que el usuario tenga Python instalado en su sistema.
* Soporta **índices explícitos** (`explicit = true`), evitando que `uv` sobreescriba silenciosamente PyTorch GPU con PyTorch CPU.

#### Ejemplo de `pyproject.toml` Multi-Backend

```toml
[project]
name = "kaudio-studio"
version = "0.1.0"
requires-python = ">=3.11,<3.13"
dependencies = [
    "numpy>=1.26",
    "scipy>=1.13",
    "soundfile>=0.12",
    "huggingface-hub>=0.27",
    "platformdirs>=4.3",
    "keyring>=25.0",
    "httpx>=0.27",
]

[project.optional-dependencies]
cuda = [
    "torch>=2.5.0",
    "torchaudio>=2.5.0",
    "onnxruntime-gpu>=1.20",
]
rocm = [
    "torch>=2.5.0",
    "torchaudio>=2.5.0",
]
xpu = [
    "torch>=2.5.0",
    "torchaudio>=2.5.0",
    "openvino>=2025.0",
    "onnxruntime-openvino>=1.20",
]
directml = [
    "torch>=2.5.0",          # Fallback CPU para modelos sin ONNX
    "torchaudio>=2.5.0",
    "onnxruntime-directml>=1.20",
]
macos = [
    "torch>=2.5.0",          # MPS para MIDI / modelos sin MLX
    "torchaudio>=2.5.0",
    "mlx>=0.22; sys_platform == 'darwin' and platform_machine == 'arm64'",
    "mlx-audio-separator; sys_platform == 'darwin' and platform_machine == 'arm64'",
    "demucs-mlx; sys_platform == 'darwin' and platform_machine == 'arm64'",
    "onnxruntime>=1.20",     # Incluye CoreMLExecutionProvider en macOS
]
cpu = [
    "torch>=2.5.0",
    "torchaudio>=2.5.0",
    "onnxruntime>=1.20",
    "openvino>=2025.0",
]

# Declaración de grupos incompatibles para evitar colisiones en uv.lock
[tool.uv]
conflicts = [
    [
        { extra = "cuda" },
        { extra = "rocm" },
        { extra = "xpu" },
        { extra = "directml" },
        { extra = "macos" },
        { extra = "cpu" },
    ]
]

# Índices explícitos de PyTorch
[[tool.uv.index]]
name = "pytorch-cu126"
url = "https://download.pytorch.org/whl/cu126"
explicit = true

[[tool.uv.index]]
name = "pytorch-rocm"
url = "https://download.pytorch.org/whl/rocm6.2"
explicit = true

[[tool.uv.index]]
name = "pytorch-xpu"
url = "https://download.pytorch.org/whl/xpu"
explicit = true

[[tool.uv.index]]
name = "pytorch-cpu"
url = "https://download.pytorch.org/whl/cpu"
explicit = true

[tool.uv.sources]
torch = [
    { index = "pytorch-cu126", extra = "cuda" },
    { index = "pytorch-rocm", extra = "rocm" },
    { index = "pytorch-xpu", extra = "xpu" },
    { index = "pytorch-cpu", extra = "directml" },
    { index = "pytorch-cpu", extra = "cpu" },
]
torchaudio = [
    { index = "pytorch-cu126", extra = "cuda" },
    { index = "pytorch-rocm", extra = "rocm" },
    { index = "pytorch-xpu", extra = "xpu" },
    { index = "pytorch-cpu", extra = "directml" },
    { index = "pytorch-cpu", extra = "cpu" },
]
```

*(Nota: Para **Windows AMD ROCm RDNA 3/4**, el bootstrapper puede apuntar al índice oficial de wheels de AMD Windows mediante `uv pip install --extra-index-url` si AMD mantiene un índice separado del de Linux).*

---

## 3. CI/CD y Building de Releases Multiplataforma (GitHub Actions)

### 3.1. Qué se compila en CI vs. Qué se instala en el equipo del usuario
Al usar el patrón **Thin Installer (Bootstrapper)**, el pipeline de CI/CD **no necesita runners GPU caros** para construir los releases y genera artefactos ligeros (< 80 MB) muy por debajo del límite de 2 GiB de GitHub:

| Plataforma | Runner GitHub Actions | Artefacto de Release | Contenido del Artefacto |
| :--- | :--- | :--- | :--- |
| **Windows (x64)** | `windows-latest` | `kAudioStudio-Setup-x64.exe` *(Inno Setup / NSIS)* + `.zip` portable | Lanzador ligero (PyInstaller/Tauri/Rust) + binario `uv.exe` + código fuente `kaudio` + `pyproject.toml` + `uv.lock` + `models_manifest.json` |
| **macOS (Apple Silicon)** | `macos-14` / `macos-15` | `kAudioStudio-arm64.dmg` | App bundle `.app` + binario `uv` (arm64) + código + lockfile + manifiesto |
| **macOS (Intel, opcional)** | `macos-13` *(o cross-build)* | `kAudioStudio-x64.dmg` | App bundle `.app` + binario `uv` (x64) + código + lockfile |
| **Linux (x64)** | `ubuntu-latest` | `kAudioStudio-x86_64.AppImage` + `.tar.gz` | AppImage autocontenida con `uv` + código + lockfile + manifiesto |
| **Universal (Python)** | `ubuntu-latest` | `kaudio_studio-x.y.z-py3-none-any.whl` | Paquete wheel puro en PyPI / GitHub Releases |

### 3.2. Estrategia de Testing en CI
1. **En cada Pull Request (`ci.yml`):**
   * Linting y tipado (`ruff`, `mypy`/`pyright`).
   * Verificación de `uv lock --check` (asegura que el lockfile multi-backend no tiene conflictos).
   * Tests unitarios del **detector de hardware** (simulando salidas de `nvidia-smi`, DXGI, `/sys/class/kfd`, `sysctl` en los 5 entornos).
   * Tests de contrato del **Inference Router** y verificación del esquema de `models_manifest.json` (validación de URLs y formato SHA-256).
   * Test de humo (*smoke test*) en CPU con un clip sintético de 2 segundos usando **Basic Pitch ONNX**.
2. **En Releases (`release.yml`, al publicar un tag `v*.*.*`):**
   * Build paralelo en matriz (`windows-latest`, `ubuntu-latest`, `macos-15`).
   * Generación automática de **`SHA256SUMS.txt`** y **SBOM** (*Software Bill of Materials*, formato CycloneDX/SPDX).
   * Publicación automática en GitHub Releases con notas generadas por *conventional commits*.
3. **Pruebas GPU (opcional / nocturno):**
   * Un workflow manual (`workflow_dispatch`) o nocturno en *self-hosted runners* (con RTX / AMD / Mac Studio) para validar inferencia real de los modelos pesados antes de una *major release*.

### 3.3. Firma de Código y Notarización (Seguridad de Escritorio)
* **Windows:** Sin firma Authenticode, Windows Defender SmartScreen muestra una advertencia azul al usuario. Para proyectos open source, existen programas gratuitos como **SignPath.io (Open Source Plan)** que firman binarios directamente desde GitHub Actions.
* **macOS:** Sin firma + *Apple Notarization* (`xcrun notarytool`), Gatekeeper bloquea la app. Requiere cuenta Apple Developer (\$99/año); si el proyecto empieza sin ella, debe documentarse la instalación vía Homebrew Cask o instrucción de desbloqueo.
* **Linux:** Firmar los `SHA256SUMS` con GPG / Sigstore (`cosign`).

---

## 4. Instalación del Usuario Final y Detección Automática de Hardware

### 4.1. El Problema del "Huevo y la Gallina"
No se puede usar `torch.cuda.is_available()` ni `onnxruntime.get_available_providers()` para decidir qué instalar, porque **todavía no se ha instalado PyTorch ni ONNX Runtime**. La detección debe ejecutarse en el **Bootstrapper** usando únicamente la librería estándar de Python (`platform`, `subprocess`, `ctypes`, `os`, `pathlib`) o llamadas nativas del sistema operativo.

### 4.2. Sondeo de Hardware por Sistema Operativo (Cero Dependencias Pesadas)

| Plataforma | Qué se inspecciona (sin PyTorch) | Datos Extraídos | Decisión de Backend |
| :--- | :--- | :--- | :--- |
| **Windows — NVIDIA** | 1. Cargar `nvml.dll` vía `ctypes` (o ejecutar `nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader`). | Modelo RTX/GTX, VRAM (MB), versión de driver (ej. ≥ 550 para CUDA 12.x). | Si driver compatible y VRAM ≥ 4 GB → **`cuda`** (`torch+cu126` + `onnxruntime-gpu`). |
| **Windows — Intel / AMD / DX12** | Consultar **DXGI (`dxgi.dll` vía `ctypes`)** o `powershell Get-CimInstance Win32_VideoController` (filtrando adaptadores virtuales como *Microsoft Basic Render Driver*). | `VendorId`:<br>• `0x10DE` (NVIDIA)<br>• `0x1002` (AMD)<br>• `0x8086` (Intel)<br>+ `DeviceId` + VRAM dedicada. | • **Intel Arc / Core Ultra** → **`xpu`** (`torch+xpu` + OpenVINO).<br>• **AMD RDNA 3/4 (RX 7000/9000, Ryzen AI 300)** en Win 11 → **`rocm`** (o **`directml`** si falta driver).<br>• **AMD RDNA 2 / Intel UHD / Genérica DX12** → **`directml`** (`onnxruntime-directml`). |
| **Linux** | • NVIDIA: `/dev/nvidia0` + `nvidia-smi`.<br>• AMD: `/dev/kfd` + `lspci -nn` (`1002:`) + comprobar permisos de lectura/escritura en `/dev/kfd` y `/dev/dri/renderD*`.<br>• Intel: `/dev/dri/renderD*` + `lspci -nn` (`8086:`). | GPU, VRAM, driver y **permisos del usuario** (ej. grupos `render`/`video`). | • NVIDIA → **`cuda`**.<br>• AMD con `/dev/kfd` accesible → **`rocm`**.<br>• Intel Arc/Ultra → **`xpu`**.<br>• Sin permisos `/dev/kfd` → mostrar aviso accionable (`sudo usermod -aG render,video $USER`) + fallback **`cpu`**. |
| **macOS** | • `platform.machine()` (`arm64` vs `x86_64`).<br>• `sysctl -n hw.memsize` (RAM unificada total).<br>• `sw_vers -productVersion`. | Arquitectura, memoria unificada (8 / 16 / 24 / 32+ GB), versión macOS. | • `arm64` + macOS ≥ 14.0 → **`macos`** (**Apple MLX** + PyTorch MPS + CoreML EP).<br>• `x86_64` (Intel Mac) → **`cpu`** (ONNX Runtime / OpenVINO). |
| **Fallback Universal (CPU)** | `os.cpu_count()`, RAM total (`/proc/meminfo`, `GlobalMemoryStatusEx`), flags AVX2/AVX-512. | Núcleos físicos, RAM disponible. | **`cpu`** (ONNX Runtime CPU + OpenVINO + PyTorch CPU). |

### 4.3. Árbol de Decisión del Instalador (Hardware → Backend + Modo)

```mermaid
flowchart TD
    START["Inicio del Instalador / Primer Arranque"] --> OS{"¿Sistema Operativo?"}

    OS -->|"macOS"| MAC_ARCH{"¿Apple Silicon (arm64)?"}
    MAC_ARCH -->|"Sí (macOS >= 14)"| B_MLX["Backend: macos (MLX + MPS + CoreML)"]
    MAC_ARCH -->|"No (Intel)"| B_CPU["Backend: cpu (ONNX + OpenVINO)"]

    OS -->|"Windows / Linux"| NV{"¿NVIDIA + Driver CUDA 12.x?"}
    NV -->|"Sí"| B_CUDA["Backend: cuda (PyTorch CUDA + ORT-GPU)"]
    NV -->|"No"| INTEL{"¿Intel Arc / Core Ultra?"}
    INTEL -->|"Sí"| B_XPU["Backend: xpu (PyTorch XPU + OpenVINO)"]
    INTEL -->|"No"| AMD{"¿AMD Radeon?"}

    AMD -->|"Linux + /dev/kfd o Win11 RDNA 3/4"| B_ROCM["Backend: rocm (PyTorch ROCm)"]
    AMD -->|"Windows RDNA 2 / Otra DX12"| B_DML["Backend: directml (ONNX Runtime DirectML)"]
    AMD -->|"No / Sin GPU compatible"| B_CPU

    B_CUDA --> MODE["Asignar Modo por Defecto según VRAM/RAM"]
    B_MLX --> MODE
    B_ROCM --> MODE
    B_XPU --> MODE
    B_DML --> MODE
    B_CPU --> MODE

    MODE -->|"VRAM >= 12 GB o Mac >= 24 GB"| M3["Modo Estudio (SOTA)"]
    MODE -->|"VRAM 6-11 GB o Mac 16 GB"| M2["Modo Equilibrado"]
    MODE -->|"CPU o VRAM < 6 GB"| M1["Modo Ligero"]

    M1 & M2 & M3 --> UV["uv venv + uv sync --extra <backend>"]
    UV --> SMOKE{"Smoke Test GPU (tensor check)"}
    SMOKE -->|"OK"| READY["App Lista → Asistente de Modelos"]
    SMOKE -->|"Fallo driver/memoria"| FALLBACK["Aviso + Degradación Segura (DirectML / CPU)"]
```

### 4.4. Detalles de Robustez en la Instalación
* **Portátiles con doble GPU (Optimus / Switchable Graphics):** El detector debe enumerar **todos** los adaptadores y elegir el de mayor puntuación (`NVIDIA RTX > AMD Dedicada > Intel Arc > iGPU`), nunca quedarse con el índice `0` (que en muchos portátiles Windows es la Intel UHD integrada).
* **Override manual:** Antes de pulsar "Instalar", el asistente muestra el hardware detectado (*"Detectada NVIDIA RTX 4070 (12 GB VRAM) → Backend CUDA / Modo Estudio"*) y permite al usuario cambiarlo manualmente en un desplegable si lo desea.
* **Instalación aislada y desinstalación limpia:** Todo el entorno Python (`.venv` + `python-build-standalone`) vive dentro del directorio de datos de la app. Nunca modifica el Python global del usuario ni variables `PATH` del sistema.

---

## 5. Descarga, Almacenamiento y Gestión de Modelos en el Equipo del Usuario

### 5.1. Manifiesto Centralizado de Modelos (`models_manifest.json`)
La aplicación gestiona todos los pesos a través de un archivo manifiesto versionado (incluido en el release y actualizable de forma remota sin reinstalar la app):

```json
{
  "manifest_version": "1.0.0",
  "models": [
    {
      "id": "bs_roformer_viperx_1297",
      "name": "BS-RoFormer Vocals (Viperx 1297)",
      "task": "acapella",
      "mode": "studio",
      "engine": "pytorch",
      "format": "ckpt",
      "license": "MIT",
      "gated": false,
      "size_bytes": 374512640,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb924...",
      "sources": [
        { "type": "huggingface", "repo_id": "pcunwa/BS-RoFormer-Vocals", "filename": "model_bs_roformer_ep_317_sdr_12.9755.ckpt" },
        { "type": "http", "url": "https://mirror.example.org/models/model_bs_roformer_ep_317.ckpt" }
      ]
    },
    {
      "id": "meta_sam_audio_base",
      "name": "Meta SAM Audio (Base 48kHz)",
      "task": "text_separation",
      "mode": "studio",
      "engine": "pytorch_or_mlx",
      "license": "SAM-License",
      "gated": true,
      "gated_url": "https://huggingface.co/facebook/sam-audio-base",
      "fallback_model_id": "clapsep_mit_44k",
      "size_bytes": 4200000000
    }
  ]
}
```

### 5.2. Flujo de Descarga para el Usuario Final (3 Estrategias Combinadas)

1. **Onboarding en el Primer Arranque (Packs por Perfil):**
   Tras terminar la instalación del motor con `uv`, el asistente muestra el espacio disponible en disco y ofrece 4 opciones claras:
   * **Pack Ligero (~1.5 GB):** HTDemucs + MDX23C ONNX + CLAPSep + Basic Pitch ONNX + ADTOF. *(Ideal para empezar rápido o equipos CPU).*
   * **Pack Equilibrado (~4.5 GB):** Mel-Band RoFormer + HTDemucs-FT + CLAPSep + YourMT3+ + Basic Pitch.
   * **Pack Estudio (~14+ GB):** BS-RoFormer + Mel-Band (Inst/Karaoke/De-Reverb) + BS-RoFormer-SW 6s + DrumSep + SAM Audio + Transkun v2 + ROSVOT + ADTOF + YourMT3+.
   * **Bajo Demanda (0 GB iniciales):** No descarga ningún modelo ahora; cada modelo se descarga automáticamente la primera vez que el usuario ejecuta esa función.
2. **Descarga Bajo Demanda (*Lazy Download*):**
   Si el usuario intenta usar una herramienta cuyo modelo aún no está descargado, la app muestra un diálogo transparente con el tamaño, licencia y progreso antes de ejecutar la inferencia.
3. **Gestor de Modelos Integrado (*Model Manager*):**
   Una pestaña dedicada en la app (inspirada en el *Download Center* de UVR) que permite:
   * Ver modelos instalados, tamaño en disco y compatibilidad con el hardware actual.
   * Descargar, pausar/reanudar, verificar integridad (SHA-256) o eliminar modelos individuales para liberar espacio.

### 5.3. Motor de Descarga Resiliente
Los archivos pesan entre 20 MB y 4+ GB, por lo que una descarga simple (`requests.get`) es insuficiente. Se recomienda implementar un gestor con las siguientes garantías:
* **Integración con `huggingface_hub` + `hf_xet`:** Aprovecha el almacenamiento basado en *chunks* deduplicados de Hugging Face para máxima velocidad y reanudación nativa.
* **Fallback automático HTTP Range:** Si el entorno de red del usuario provoca bloqueos en Xet (firewalls corporativos o redes inestables), reintentar automáticamente con `HF_HUB_DISABLE_XET=1` (descarga HTTP estándar con cabecera `Range: bytes=...` para reanudar tras cortes).
* **Escritura Atómica y Verificación Criptográfica:**
  1. Comprobar espacio libre en disco antes de empezar (exigir al menos `1.5 × size_bytes`).
  2. Descargar siempre a un archivo temporal `*.part`.
  3. Calcular **SHA-256** en *streaming* al finalizar; si coincide con el manifiesto, renombrar atómicamente al nombre final. Si no coincide, borrar el `.part` y reintentar contra un *mirror* secundario.
* **Límite de concurrencia:** Máximo 1–2 descargas simultáneas para no saturar conexiones domésticas ni llenar el disco temporal.

### 5.4. Flujo Especial para Modelos *Gated* (Meta SAM Audio)
Dado que **Meta SAM Audio** requiere aceptar la *SAM License* en Hugging Face:
1. La app detecta `"gated": true` en el manifiesto.
2. Muestra un modal guiado en 2 pasos:
   * **Paso 1:** Botón que abre `gated_url` en el navegador para que el usuario acepte la licencia en Hugging Face.
   * **Paso 2:** Campo para pegar su *Hugging Face Read Token* (`hf_...`).
3. El token **nunca se guarda en texto plano**: se almacena en el gestor de credenciales seguro del SO mediante la librería **`keyring`** (Windows Credential Manager, macOS Keychain, Linux Secret Service).
4. **Alternativa sin cuenta:** El modal ofrece siempre un botón directo *"Usar CLAPSep (MIT, sin cuenta)"* para no bloquear al usuario.

### 5.5. Rutas de Almacenamiento, Disco Secundario y Caché Compartida
Usar **`platformdirs`** para respetar las convenciones de cada sistema operativo:
* **Windows:** `%LOCALAPPDATA%\kAudioStudio\models`
* **Linux:** `~/.local/share/kaudio-studio/models` (`$XDG_DATA_HOME`)
* **macOS:** `~/Library/Application Support/kAudioStudio/models`

**Funcionalidades clave de almacenamiento:**
* **Directorio configurable por el usuario:** Fundamental en Windows, donde el disco `C:\` suele tener poco espacio y el usuario prefiere guardar 15–25 GB de modelos en `D:\AudioModels`.
* **Reutilización de caché existente:** Permitir configurar opcionalmente la lectura de `~/.cache/huggingface/hub` (para no duplicar modelos que el usuario ya descargó en otras herramientas) o importar manualmente archivos `.ckpt`/`.safetensors`/`.onnx` en modo **offline** (validando su SHA-256).

---

## 6. Ciclo de Vida y Actualizaciones Independientes

Desacoplar la plataforma en **3 capas con ritmos de actualización independientes** evita que el usuario tenga que volver a descargar gigabytes en cada actualización menor:

| Capa | Qué actualiza | Mecanismo | Frecuencia |
| :--- | :--- | :--- | :--- |
| **1. Código de la App** | UI, lógica de pipelines, corrección de bugs | Actualización ligera (delta / wheel / instalador < 80 MB) | Frecuente (semanal/mensual) |
| **2. Entorno / Motores** | Versiones de PyTorch, ONNX Runtime, MLX, OpenVINO | `uv sync --extra <backend>` solo cuando cambia `uv.lock` | Esporádica (trimestral) |
| **3. Catálogo de Modelos** | Nuevos checkpoints SOTA (ej. nuevo BS-RoFormer) | Descarga de `models_manifest.json` (unos pocos KB) desde el repositorio | Continua, sin tocar la app |

---

## 7. Puntos Clave para Discutir en la Siguiente Fase

1. **Tipo de Interfaz de Usuario (UI) del Instalador y la App:**
   * Definir si el *frontend* será una **Web UI local** (FastAPI + React/Svelte abierta en navegador o envuelta en **Tauri / pywebview**) o una app nativa **Qt (PySide6)**. Esto determina si el *Thin Installer* lleva un pequeño binario Rust (Tauri, ~15 MB) o un lanzador Python embebido (~40 MB).
2. **Hosting de Mirrors de Modelos Propios (ONNX exportados):**
   * Los checkpoints PyTorch ya están alojados en Hugging Face / GitHub de sus autores, pero si exportamos versiones `.onnx` optimizadas (para **Windows DirectML / CPU**), conviene alojarlas en una organización propia de **Hugging Face** (gratuita, con Xet y SHA-256 nativo) en lugar de GitHub Releases.
3. **Política de Modelos *Gated*:**
   * Decidir si merece la pena implementar el flujo de token de Hugging Face para **Meta SAM Audio** desde la v1.0, o lanzar la v1.0 con modelos 100% libres de registro (**CLAPSep MIT** + **BS/Mel-Band RoFormer** + **HTDemucs** + **YourMT3+** + **Basic Pitch**) y añadir SAM Audio como módulo opcional avanzado.
