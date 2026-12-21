---
doc_id: RES-ENGINES
version: "0.1.0"
status: "active"
last_updated: "2026-12-17"
---

# Estudio de Motores de Inferencia Open Source (Multiplataforma en Python)

> **Objetivo del documento:** Evaluar los motores de inferencia *open source* más óptimos para ejecutar en local los modelos seleccionados en [models.md](file:///c:/Users/kanel/Alchemix/Research/models.md), garantizando compatibilidad con **Windows (NVIDIA CUDA RTX, GPU sin CUDA, CPU)**, **Linux** y **macOS**, implementación preferente en **Python**, cumplimiento estricto de **licencias Open Source (OSI)** y soporte para múltiples modos de rendimiento (ligero vs. máxima calidad).

---

## 1. Resumen Ejecutivo y Matriz Global

Ningún motor único es óptimo en solitario para los 5 entornos y todas las familias de modelos de audio. La arquitectura más sólida en Python combina **dos motores troncales** (**PyTorch** + **ONNX Runtime**) complementados con **dos aceleradores especializados opcionales** (**Apple MLX** en macOS y **OpenVINO** en CPU/Intel):

| Entorno / Hardware | Opción Principal (Máxima Compatibilidad / Calidad) | Opción Optimizada / Ligera | Licencia del Motor |
| :--- | :--- | :--- | :--- |
| **Windows — NVIDIA CUDA RTX** | **PyTorch (CUDA + FP16 / `torch.compile`)** | **ONNX Runtime (`CUDAExecutionProvider`)** | BSD-3-Clause / MIT |
| **Windows — GPU sin CUDA (AMD)** | **PyTorch ROCm Windows** *(RDNA 3/4)* o **ONNX Runtime DirectML** *(todas las DX12)* | **ONNX Runtime (`DirectMLExecutionProvider`)** | BSD-3-Clause / MIT |
| **Windows — GPU sin CUDA (Intel)** | **PyTorch XPU nativo (`torch.device("xpu")`)** | **OpenVINO** / **ONNX Runtime (`OpenVINO` o `DirectML`)** | BSD-3-Clause / Apache-2.0 / MIT |
| **Windows — Solo CPU** | **ONNX Runtime (`CPUExecutionProvider` / `OpenVINO EP`)** | **OpenVINO IR** / **PyTorch CPU (oneDNN)** | MIT / Apache-2.0 / BSD-3-Clause |
| **Linux (NVIDIA / AMD / Intel / CPU)** | **PyTorch** (CUDA / ROCm / XPU / CPU + `torch.compile` Triton) | **ONNX Runtime** (CUDA / ROCm / MIGraphX / OpenVINO / CPU) | BSD-3-Clause / MIT / Apache-2.0 |
| **macOS (Apple Silicon M1–M4+)** | **Apple MLX** *(separación + SAM Audio)* + **PyTorch MPS** *(MIDI/resto)* | **ONNX Runtime (`CoreMLExecutionProvider`)** *(Basic Pitch / ligeros)* | MIT / BSD-3-Clause |
| **macOS (Intel CPU)** | **ONNX Runtime CPU** / **OpenVINO CPU** | **PyTorch CPU** | MIT / Apache-2.0 |

> **Nota estricta sobre licencias:** **NVIDIA TensorRT** queda **descartado** como motor principal porque su runtime es **propietario** (EULA cerrado de NVIDIA, aunque sus plugins OSS sean Apache-2.0). Todos los motores recomendados en este documento poseen licencias **Open Source aprobadas por la OSI** (**MIT**, **Apache-2.0** o **BSD-3-Clause**).

---

## 2. Catálogo de Motores de Inferencia Open Source Evaluados

### 2.1. PyTorch (2.x + `torch.compile` / TorchInductor)
* **Licencia:** **BSD-3-Clause** (Open Source permisiva).
* **Rol en la plataforma:** **Motor universal de referencia (100% de cobertura de modelos)**.
* **Por qué es imprescindible:** Todos los modelos SOTA de `models.md` (**BS-RoFormer**, **Mel-Band RoFormer**, **SCNet**, **HTDemucs**, **Meta SAM Audio**, **CLAPSep**, **AudioSep**, **FlowSep**, **YourMT3+**, **Transkun v2**, **ROSVOT**, **ADTOF**) nacen en PyTorch. Permite ejecutar pesos `.ckpt` / `.pth` / `.safetensors` de forma directa sin conversiones propensas a error.
* **Soporte de operaciones de audio:** Soporte nativo e íntegro para `torch.stft` / `torch.istft`, tensores complejos (`torch.complex64`), atención Flash/SDPA (*Scaled Dot-Product Attention*) y control de flujo autorregresivo (esencial para **YourMT3+** y **Flow Matching** en **SAM Audio**).
* **Backends modernos (2025–2026):**
  * `cuda`: NVIDIA RTX en Windows y Linux (con `torch.amp.autocast` FP16/BF16 y `torch.compile`).
  * `rocm`: Nativo en Linux y **ahora también en Windows** para AMD Radeon RX 7000/9000 (RDNA 3/4) y Ryzen AI 300 vía wheels oficiales de AMD.
  * `xpu`: **Integrado nativamente en PyTorch** (sustituyendo al antiguo IPEX, ya EOL) para Intel Arc (A/B-Series) e Intel Core Ultra en **Windows y Linux**, con soporte para `torch.compile`.
  * `mps`: Apple Silicon en macOS (funcional, aunque con limitaciones históricas en tensores complejos/STFT que hacen fallback parcial a CPU).
  * `cpu`: Acelerado por oneDNN / OpenMP.
* **Contrapartida:** Instalación pesada (~2–3 GB con librerías GPU) y mayor consumo de RAM/VRAM que motores compilados dedicados.

### 2.2. ONNX Runtime (ORT)
* **Licencia:** **MIT** (Open Source altamente permisiva).
* **Rol en la plataforma:** **Motor ligero, portable y acelerador universal para GPUs sin CUDA (DirectML) y CPU**.
* **Por qué es clave:** Permite ejecutar un mismo archivo `.onnx` en cualquier sistema operativo cambiando únicamente el *Execution Provider (EP)*:
  * `CUDAExecutionProvider` (Windows/Linux NVIDIA).
  * `DirectMLExecutionProvider` (Windows con **cualquier GPU DirectX 12**: AMD Radeon antiguas y nuevas, Intel Arc/iGPU, NVIDIA).
  * `ROCmExecutionProvider` / `MIGraphXExecutionProvider` (Linux AMD).
  * `OpenVINOExecutionProvider` (Windows/Linux CPU/Intel GPU/NPU).
  * `CoreMLExecutionProvider` (macOS Apple Silicon).
  * `CPUExecutionProvider` (fallback universal rápido en CPU).
* **Consideración técnica crítica en Audio (STFT/iSTFT):**
  * Los modelos espectrales (BS-RoFormer, Mel-Band RoFormer, HTDemucs) usan STFT complejo. Para evitar fallos o caídas a CPU al exportar a ONNX, existen dos soluciones probadas en el ecosistema (`ZFTurbo/MSS_ONNX_TensorRT`, `python-audio-separator`):
    1. Exportar con **Opset 18–22+** (soporte nativo de operadores de señal).
    2. **Patrón recomendado (más portable):** Mantener el **STFT / iSTFT en NumPy/SciPy (o PyTorch ligero)** fuera del grafo ONNX y ejecutar únicamente la red neuronal (espectrograma real/imaginario → máscara) dentro de ONNX Runtime. Esto garantiza compatibilidad total con DirectML, CoreML y OpenVINO.
* **Contrapartida:** Exportar modelos generativos o autorregresivos complejos (**YourMT3+**, **FlowSep**, **SAM Audio**) a ONNX requiere grafos divididos (encoder / decoder / vocoder) y mayor esfuerzo de mantenimiento que usarlos en PyTorch.

### 2.3. Apple MLX (`mlx` + `mlx-audio-separator` + `demucs-mlx` + `mlx-audio`)
* **Licencia:** **MIT** (Open Source por Apple).
* **Rol en la plataforma:** **Motor estrella exclusivo para macOS Apple Silicon (M1 / M2 / M3 / M4+)**.
* **Por qué marca la diferencia:** PyTorch MPS sufre penalizaciones en modelos de audio con STFT complejo y transferencias CPU↔GPU. **MLX** aprovecha directamente la **memoria unificada** de Apple Silicon sin copias redundantes.
* **Ecosistema Python maduro para nuestros modelos:**
  * `demucs-mlx`: Puerto nativo de **HTDemucs** que alcanza hasta **~34x tiempo real** en M4 Max (una canción de 7 min en ~12 segundos) con precisión numérica equivalente a PyTorch (< 1 ppm).
  * `mlx-audio-separator`: Puerto de `python-audio-separator` con soporte nativo para **BS-RoFormer**, **Mel-Band RoFormer**, **MDX23C**, **MDX-Net** y **HTDemucs** usando `.safetensors`.
  * `mlx-audio`: Incluye soporte comunitario nativo para **Meta SAM Audio** (`mlx-community/sam-audio-*`) aprovechando la memoria unificada (donde un Mac con 24–32 GB ejecuta SAM Audio Base/Large sin errores OOM).
* **Contrapartida:** Solo funciona en macOS con Apple Silicon (no sirve para Windows, Linux ni Macs Intel).

### 2.4. OpenVINO (Intel OpenVINO Toolkit)
* **Licencia:** **Apache-2.0** (Open Source permisiva).
* **Rol en la plataforma:** **Acelerador de alto rendimiento para Modo CPU (Windows/Linux) y GPUs/NPUs Intel**.
* **Fortalezas:**
  * Compila modelos ONNX o PyTorch a su *Intermediate Representation (IR)* aplicando fusión de capas y cuantización **FP16 / INT8 (NNCF)**.
  * En **Windows CPU** y **Linux CPU** (especialmente procesadores Intel con AVX2/AVX-512/AMX, pero también funcional en CPUs AMD x86_64), suele superar claramente a PyTorch CPU puro.
  * Integrable directamente como Execution Provider dentro de ONNX Runtime (`onnxruntime-openvino`) o desde PyTorch (`torch.compile(model, backend="openvino")`), lo que minimiza código duplicado.

### 2.5. Motores Descartados o Secundarios (Justificación)

| Motor | Estado | Motivo Técnico / Legal |
| :--- | :--- | :--- |
| **NVIDIA TensorRT** | **Descartado** | **Licencia propietaria (EULA cerrado)**. Incumple el requisito estricto open source. |
| **`torch-directml`** | **Secundario / No recomendado** | Sufre un retraso crónico respecto a las versiones actuales de PyTorch, provocando incompatibilidades con modelos modernos (RoFormer, SAM Audio, Transformers recientes). **ONNX Runtime DirectML** es superior para DX12 en Windows. |
| **GGML / GGUF (`llama.cpp`)** | **Solo nicho (MIDI vocal)** | Excelente para LLMs autorregresivos y variantes cuantizadas de **ROSVOT**, pero **inadecuado** para separación musical (RoFormer/Demucs) por sus operaciones espectrales complejas. |
| **CoreML puro (`.mlpackage`)** | **Secundario** | El SDK nativo es propietario de Apple (aunque `coremltools` es BSD-3-Clause). En Python en macOS, **MLX (MIT)** es más rápido, flexible y 100% open source; CoreML tiene sentido solo vía `onnxruntime` (CoreML EP) para modelos ligeros como Basic Pitch. |

---

## 3. Recomendaciones Óptimas por Plataforma Objetivo

### 3.1. Windows — NVIDIA CUDA RTX
* **Opción 1 (Óptima — Modo Estudio / SOTA):** **PyTorch CUDA** (`torch` + CUDA 12.x) con **FP16/BF16 (`autocast`)** y **SDPA / FlashAttention**.
  * *Por qué:* Ejecuta el 100% de los modelos de `models.md` sin conversiones (BS-RoFormer, Mel-Band RoFormer, SCNet XL, SAM Audio, YourMT3+, Transkun v2) con máximo rendimiento en Tensor Cores RTX.
* **Opción 2 (Óptima — Modo Ligero / Menor VRAM):** **ONNX Runtime (`CUDAExecutionProvider`)**.
  * *Por qué:* Menor sobrecarga de memoria y arranque más rápido para modelos exportados (MDX23C, Basic Pitch, RoFormer ONNX, HTDemucs ONNX).

### 3.2. Windows — GPU sin CUDA (AMD Radeon / Intel Arc / iGPU)
Este es históricamente el escenario más fragmentado; en 2026 conviene dividirlo según el fabricante de la GPU detectada:
* **Si el usuario tiene GPU Intel Arc (A/B-Series) o Intel Core Ultra (iGPU):**
  * **Opción 1:** **PyTorch XPU nativo** (`torch.device("xpu")`) — soporte de primera clase en Windows, incluye `torch.compile`, ejecuta todos los modelos PyTorch de `models.md`.
  * **Opción 2:** **OpenVINO** / **ONNX Runtime (`OpenVINOExecutionProvider`)** — máximo rendimiento en modelos ligeros y medianos (HTDemucs, Basic Pitch, MDX23C).
* **Si el usuario tiene GPU AMD Radeon moderna (RX 7000 RDNA 3 / RX 9000 RDNA 4 / Ryzen AI 300):**
  * **Opción 1:** **PyTorch ROCm para Windows** (wheels oficiales de AMD) — permite ejecutar los modelos pesados (RoFormer, SAM Audio, YourMT3+) de forma nativa en GPU AMD bajo Windows 11.
  * **Opción 2:** **ONNX Runtime (`DirectMLExecutionProvider`)** — alternativa sin depender de drivers/wheels específicos de ROCm Windows.
* **Si el usuario tiene GPU AMD anterior (RX 6000 / RDNA 2 o previa) o GPU genérica DirectX 12:**
  * **Opción 1 (Única fiable):** **ONNX Runtime (`DirectMLExecutionProvider`)** — acelera cualquier modelo exportado a ONNX (MDX23C, BS/Mel-Band RoFormer ONNX, HTDemucs ONNX, Basic Pitch, SAM Audio ONNX) sobre DirectX 12.
  * *Fallback:* Para modelos PyTorch no exportados (ej. YourMT3+ o FlowSep), caer a **CPU optimizado (ONNX/OpenVINO/PyTorch CPU)**.

### 3.3. Windows — Solo CPU
* **Opción 1 (Óptima en velocidad):** **ONNX Runtime (`CPUExecutionProvider` / `OpenVINOExecutionProvider`)**.
  * *Por qué:* Reduce drásticamente los tiempos frente a PyTorch eager en CPU gracias a grafos estáticos, fusión de operadores y optimizaciones AVX2/AVX-512. Ideal para **Basic Pitch**, **HTDemucs ONNX**, **MDX23C ONNX**, **ADTOF** y **RoFormer ONNX (FP32/INT8)**.
* **Opción 2 (Fallback universal):** **PyTorch CPU** (con `torch.set_num_threads` ajustado a núcleos físicos y `oneDNN`). Necesario para modelos sin exportación ONNX lista (ej. **YourMT3+**, **Transkun v2**).

### 3.4. Linux (NVIDIA, AMD, Intel, CPU)
Linux ofrece el soporte open-source más limpio y de mayor rendimiento en todas las marcas:
* **NVIDIA:** **PyTorch CUDA + `torch.compile` (TorchInductor + Triton)** — aquí `torch.compile` madura al máximo, acelerando Transformers (BS-RoFormer, SAM Audio, YourMT3+) entre un 15% y un 40% con código 100% open source. Complemento: **ONNX Runtime CUDA**.
* **AMD:** **PyTorch ROCm nativo** (soporte amplio en Linux) + **ONNX Runtime (`ROCmExecutionProvider` / `MIGraphX`)**.
* **Intel:** **PyTorch XPU nativo** + **OpenVINO**.
* **CPU:** **ONNX Runtime + OpenVINO EP** o **PyTorch CPU (`torch.compile` Inductor C++/OpenMP)**.

### 3.5. macOS (Apple Silicon M1/M2/M3/M4+ e Intel)
* **Apple Silicon — Opción 1 (Óptima en Separación y SAM Audio):** **Apple MLX** (`mlx-audio-separator`, `demucs-mlx`, `mlx-audio`).
  * *Por qué:* Evita los cuellos de botella de PyTorch MPS con STFT y aprovecha toda la memoria unificada del Mac. Permite correr **BS-RoFormer**, **Mel-Band RoFormer**, **HTDemucs** y **SAM Audio** a velocidades excelentes.
* **Apple Silicon — Opción 2 (Cobertura total / MIDI):** **PyTorch MPS** (`torch.device("mps")` con `PYTORCH_ENABLE_MPS_FALLBACK=1`) para **YourMT3+**, **Transkun v2**, **ROSVOT**, **CLAPSep**, **AudioSep**.
* **Apple Silicon — Opción 3 (Modelos ligeros):** **ONNX Runtime (`CoreMLExecutionProvider`)** para **Basic Pitch** y modelos MDX-Net/ONNX ligeros (aprovecha el Neural Engine ANE).
* **macOS Intel:** **ONNX Runtime CPU** / **OpenVINO CPU** (MLX no soporta Macs Intel).

---

## 4. Matriz de Compatibilidad: Modelos (`models.md`) × Motores de Inferencia

| Categoría | Modelo (`models.md`) | PyTorch (CUDA/ROCm/XPU/MPS/CPU) | ONNX Runtime (CUDA/DML/OpenVINO/CoreML/CPU) | Apple MLX (macOS Silicon) | OpenVINO (Intel/CPU) | Notas Técnicas de Despliegue |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Voz / Inst.** | **BS-RoFormer** | Nativo (Óptimo) | Sí *(export comunitario)* | **Sí (`mlx-audio-separator`)** | Sí (vía ONNX) | Mantener STFT/iSTFT fuera del grafo ONNX para DirectML/OpenVINO. |
| **Voz / Inst.** | **Mel-Band RoFormer** *(+ Karaoke / De-Reverb)* | Nativo (Óptimo) | Sí *(export comunitario)* | **Sí (`mlx-audio-separator`)** | Sí (vía ONNX) | Misma arquitectura base; excelente cobertura vía `python-audio-separator`. |
| **Voz / Inst.** | **SCNet (Large/XL)** | Nativo (Óptimo) | Parcial *(export manual)* | En desarrollo | Parcial | Mejor ejecutarlo en PyTorch (Modo Estudio). |
| **Voz / Inst.** | **MDX23C** | Nativo | **Nativo (`.onnx` oficial)** | **Sí (`mlx-audio-separator`)** | Sí (vía ONNX) | Gran candidato para **Windows DirectML** y **CPU**. |
| **Multi-Stem** | **BS-RoFormer-SW (6s)** | Nativo (Óptimo) | Sí *(export comunitario)* | **Sí (`mlx-audio-separator`)** | Sí (vía ONNX) | Pesado en VRAM; usar *chunking* configurable. |
| **Multi-Stem** | **HTDemucs v4 (`ft`/`6s`)** | Nativo (Óptimo) | Sí *(export comunitario)* | **Sí (`demucs-mlx`, 34x RT)** | Sí (vía ONNX) | El mejor candidato multiplataforma para **Modo Equilibrado/Ligero**. |
| **Multi-Stem** | **DrumSep** | Nativo | Sí (variantes MDX/ONNX) | Parcial | Sí (vía ONNX) | Encadenable tras extraer el stem de batería. |
| **Por Texto** | **Meta SAM Audio** | Nativo (Óptimo) | Sí *(exports HF comunitarios)* | **Sí (`mlx-audio`)** | Complejo | DiT + T5 + DAC-VAE; muy pesado en CPU/DirectML. Ideal CUDA/ROCm/MLX. |
| **Por Texto** | **CLAPSep (MIT)** | Nativo (Óptimo) | Sí *(exportable)* | Parcial | Sí (vía ONNX) | Single-pass; mucho más viable en DirectML/XPU/CPU que modelos generativos. |
| **Por Texto** | **AudioSep** | Nativo (Óptimo) | Sí *(exportable)* | Parcial | Sí (vía ONNX) | ResUNet + CLAP; buena portabilidad a ONNX. |
| **Por Texto** | **FlowSep** | Nativo (Óptimo) | Complejo *(multi-grafo)* | No | Complejo | Requiere Flan-T5 + VAE + Vocoder + ODE solver; mantener en PyTorch. |
| **Audio→MIDI** | **YourMT3+** | Nativo (Óptimo) | Complejo *(autorregresivo)* | Parcial | Complejo | Decodificación autorregresiva de tokens; ejecutar en PyTorch (GPU o CPU 15 GB RAM). |
| **Audio→MIDI** | **Spotify Basic Pitch** | Sí (port PyTorch) | **Nativo (`.onnx` oficial)** | CoreML / CPU ok | **Sí (Óptimo)** | Ultraligero (<20 MB); **ONNX Runtime CPU/CoreML** es ideal en todas las plataformas. |
| **Audio→MIDI** | **Transkun v2** | Nativo (Óptimo) | Parcial *(capa semi-CRF)* | CPU / MPS ok | Parcial | La capa semi-CRF es más simple y fiable en PyTorch. |
| **Audio→MIDI** | **ByteDance Piano** | Nativo (Óptimo) | Sí *(exportable)* | MPS / CPU ok | Sí (vía ONNX) | CNN/CRNN estándar, fácil de ejecutar en PyTorch u ONNX. |
| **Audio→MIDI** | **ROSVOT** | Nativo (Óptimo) | Sí / GGUF disponible | MPS / CPU ok | Sí | Muy ligero; incluso utilizable en CPU. |
| **Audio→MIDI** | **ADTOF-PyTorch** | Nativo (Óptimo) | **Sí (CRNN muy ligera)** | MPS / CPU ok | **Sí (Óptimo)** | Corre casi instantáneamente en cualquier CPU o GPU. |

---

## 5. Estrategia de Modos de Funcionamiento (Modelos + Motores)

Para cumplir el requisito de ofrecer **modos de funcionamiento adaptables** según la potencia del equipo del usuario, la app puede exponer 3 perfiles (seleccionables manualmente o sugeridos automáticamente tras detectar el hardware):

| Modo de la App | Hardware Objetivo | Motores Preferidos | Modelos Asignados por Categoría |
| :--- | :--- | :--- | :--- |
| **1. Modo Ligero / Rápido** | Windows/Linux/macOS **Solo CPU**, GPUs integradas o VRAM < 6 GB | **ONNX Runtime** (CPU / OpenVINO / DirectML / CoreML) | • Acapella/Inst: **MDX23C (ONNX)** o **HTDemucs**<br>• Pistas: **HTDemucs (`htdemucs_6s` / `4s`)**<br>• Texto: **CLAPSep / AudioSep (ONNX)**<br>• MIDI: **Basic Pitch (ONNX)** + **ADTOF (ONNX)** |
| **2. Modo Equilibrado** | Windows **DirectML / Intel XPU / AMD ROCm**, NVIDIA 6–8 GB VRAM, **Apple Silicon (16 GB)** | **Apple MLX** (macOS) / **PyTorch XPU-ROCm-CUDA** / **ONNX Runtime DirectML** | • Acapella/Inst: **Mel-Band RoFormer** (FP16)<br>• Pistas: **HTDemucs-FT** o **BS-RoFormer-SW** (chunks pequeños)<br>• Texto: **CLAPSep** o **SAM Audio Small**<br>• MIDI: **YourMT3+** o **Basic Pitch + ROSVOT + ADTOF** |
| **3. Modo Estudio (Máxima Calidad)** | **NVIDIA RTX (12–24+ GB)**, **Linux ROCm**, **Apple Silicon Pro/Max (32+ GB)** | **PyTorch** (CUDA/ROCm + `torch.compile` + FP16) / **Apple MLX** (macOS) | • Acapella: **BS-RoFormer + Mel-Band Karaoke + De-Reverb**<br>• Inst: **Ensemble BS-RoFormer + Mel-Band Inst**<br>• Pistas: **BS-RoFormer-SW (6s) + DrumSep**<br>• Texto: **Meta SAM Audio (Base/Large)**<br>• MIDI: **Pipeline Separación + Transkun v2 + ROSVOT + ADTOF + Basic Pitch / YourMT3+** |

---

## 6. Arquitectura de Abstracción Recomendada en Python

Para mantener el código limpio y multiplataforma, la aplicación **no debe acoplarse directamente a PyTorch ni a ONNX en su lógica de negocio**, sino implementar un **Runtime Router** basado en un protocolo común (`InferenceBackend`):

```mermaid
flowchart TD
    UI["Interfaz / API de la Plataforma (Python)"] --> DET["Detector de Hardware (OS + GPU + VRAM + RAM)"]
    DET --> ROUTER["Inference Router (Selección de Modo y Motor)"]

    ROUTER -->|"NVIDIA CUDA / Linux ROCm / Intel XPU / Win ROCm"| PT["PyTorch Backend (BSD-3-Clause)"]
    ROUTER -->|"Win DirectML / CPU / Fallback Ligero"| ORT["ONNX Runtime Backend (MIT)"]
    ROUTER -->|"macOS Apple Silicon (Separación + SAM)"| MLX["Apple MLX Backend (MIT)"]
    ROUTER -->|"Intel CPU / iGPU / NPU"| OV["OpenVINO Backend (Apache-2.0)"]

    PT --> MODELS["Modelos: RoFormer, SCNet, Demucs, SAM Audio, YourMT3+, Transkun, ROSVOT"]
    ORT --> ONNX_M["Modelos ONNX: MDX23C, Basic Pitch, HTDemucs, RoFormer ONNX, CLAPSep"]
    MLX --> MLX_M["Modelos MLX: mlx-audio-separator, demucs-mlx, mlx-audio (SAM)"]
    OV --> OV_M["Modelos IR/ONNX: Basic Pitch, HTDemucs, MDX23C, ADTOF"]
```

### Estrategia de Empaquetado en Python (`pyproject.toml` / Extras)
Dado que los *wheels* de GPU son incompatibles entre sí (por ejemplo, `onnxruntime-gpu` y `onnxruntime-directml` no deben coexistir en el mismo entorno virtual), se recomienda definir **extras de instalación por plataforma**, siguiendo el patrón probado de `python-audio-separator`:

* `pip install alchemix[cuda]` → `torch` (CUDA) + `onnxruntime-gpu`
* `pip install alchemix[directml]` → `torch` (CPU) + `onnxruntime-directml`
* `pip install alchemix[xpu]` → `torch` (XPU) + `onnxruntime-openvino` + `openvino`
* `pip install alchemix[rocm]` → `torch` (ROCm Linux/Win) + `onnxruntime-rocm` *(en Linux)*
* `pip install alchemix[macos]` → `mlx` + `mlx-audio-separator` + `demucs-mlx` + `torch` (MPS) + `onnxruntime` (CoreML EP)
* `pip install alchemix[cpu]` → `torch` (CPU) + `onnxruntime` + `openvino`

---

## 7. Auditoría Estricta de Licencias Open Source

| Componente | Licencia | Aprobada OSI | Compatible Comercial / OSS | Observaciones |
| :--- | :--- | :---: | :---: | :--- |
| **PyTorch** | BSD-3-Clause (Mod.) | Sí | Sí | Incluye cláusula de concesión de patentes. |
| **ONNX Runtime** | MIT | Sí | Sí | Permite distribución libre en proyectos MIT/Apache/GPL/comerciales. |
| **Apple MLX** | MIT | Sí | Sí | 100% open source; `demucs-mlx` / `mlx-audio-separator` también MIT (revisar forks puntuales). |
| **OpenVINO** | Apache-2.0 | Sí | Sí | Totalmente libre para uso comercial y privado. |
| **`python-audio-separator`** | MIT | Sí | Sí | Wrapper de referencia para integrar modelos de separación en Python. |
| **NVIDIA TensorRT** | Propietaria (EULA) | **No** | Con restricciones | **Excluido** por incumplir el requisito estricto open source. |

> **Aclaración importante sobre drivers del sistema operativo:** Aunque el motor de inferencia sea 100% open source (PyTorch BSD-3, ONNX Runtime MIT, MLX MIT), al ejecutar en GPU el motor delega en las librerías/drivers del sistema del usuario (**CUDA** de NVIDIA, **DirectX 12 / DirectML** de Microsoft, **Metal** de Apple, **ROCm** de AMD). Esto es estándar en todo software open source acelerado por GPU y **no compromete la licencia open source del código de la plataforma**, siempre que no se redistribuyan binarios propietarios sin permiso (es decir, el usuario instala los drivers oficiales de su GPU o usa wheels estándar).

---

## 8. Puntos Clave para Discutir en la Siguiente Fase

1. **Distribución del entorno Python al usuario final:**
   * ¿La plataforma será una app instalable con entorno gestionado automáticamente (ej. instalador con `uv` / `conda` que detecta la GPU e instala el extra `[cuda]`, `[directml]`, `[xpu]`, `[rocm]`, `[macos]` o `[cpu]`), o un paquete/CLI para desarrolladores?
2. **Mantenimiento de modelos ONNX propios vs. comunidad:**
   * Para dar soporte fluido a **Windows sin CUDA (DirectML)** y **CPU**, conviene decidir si usaremos exclusivamente modelos que ya tienen `.onnx` publicados por la comunidad (`MDX23C`, `Basic Pitch`, `HTDemucs ONNX`, `RoFormer ONNX`) o si mantendremos scripts propios de exportación ONNX con STFT externo.
3. **Alcance del soporte de modelos pesados en CPU / DirectML:**
   * Modelos como **Meta SAM Audio** y **YourMT3+** son muy exigentes fuera de CUDA/ROCm/MLX. Conviene definir si en el *Modo Ligero (CPU/DirectML)* esos modelos se deshabilitan/ocultan o se muestran con una advertencia clara de tiempo de ejecución.
