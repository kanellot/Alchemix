---
doc_id: RES-MODELS
version: "0.1.0"
status: "active"
last_updated: "2026-12-17"
---

# Estudio de Modelos Open Source para Manipulación y Análisis de Audio Local

> **Objetivo del documento:** Evaluar de forma exhaustiva el estado del arte (SOTA) en modelos *open source* / *open weights* ejecutables en local para las cinco funcionalidades principales de la plataforma de audio, detallando características técnicas, calidad de resultados, licencias y requisitos de hardware para facilitar la toma de decisiones posterior.

---

## 1. Resumen Ejecutivo y Matriz Rápida

| Funcionalidad | Opción Óptima (Máxima Calidad / SOTA) | Opción Equilibrada / Alternativa | Notas Clave |
| :--- | :--- | :--- | :--- |
| **1. Voz → Acapella** | **BS-RoFormer** / **Mel-Band RoFormer** (+ *De-Reverb* opcional) | **SCNet (Large/XL)** o **HTDemucs-FT** | Los RoFormer lideran los rankings (MVSEP) con >12.5 dB SDR. Se puede encadenar *Karaoke* (Lead/Back) y *De-Reverb* para acapellas secas. |
| **2. Voz → Instrumental** | **Mel-Band RoFormer (Inst)** o *Ensemble* BS + Mel-Band | **SCNet (Large/XL)** / **MDX23C** / **HTDemucs-FT** | Usar checkpoints entrenados específicamente para instrumental evita artefactos de fase frente a la simple resta de la voz. |
| **3. Separación por Pistas** | **BS-RoFormer-SW (6-Stem)** o **SCNet XL (4-Stem)** | **HTDemucs v4** (`htdemucs_ft` 4p / `htdemucs_6s` 6p) | Para batería detallada se puede encadenar **DrumSep** (bombo, caja, hi-hat, platos, toms). |
| **4. Extracción por Texto** | **Meta SAM Audio** (Base/Large, 44.1–48 kHz) | **CLAPSep** (MIT, 44.1 kHz) / **AudioSep** (32 kHz) / **FlowSep** | **SAM Audio** ofrece fidelidad musical nativa y prompting multimodal (licencia *SAM License*). **CLAPSep** y **AudioSep** son más ligeros. |
| **5. Audio → MIDI** | **YourMT3+** (multipista) o **Pipeline Separación + Especialistas** | **Spotify Basic Pitch** (pistas aisladas, ligero, con *pitch bend*) | Para máxima calidad: separar pistas primero y aplicar **Transkun v2** (piano), **ROSVOT** (voz), **ADTOF** (batería) y **Basic Pitch** (guitarra/bajo/leads). |

---

## 2. Tarea 1: Extracción de Voz → Archivo "Acapella"

### Consideraciones Técnicas
En producción musical, "extraer una acapella" puede implicar tres niveles de limpieza que conviene distinguir en la app:
1. **Acapella completa:** Voz principal + coros/armonías con su reverberación original.
2. **Solo voz principal (*Lead Vocal*):** Requiere un modelo tipo *Karaoke* para separar coros de la voz líder.
3. **Acapella seca (*Dry Vocal*):** Requiere una segunda pasada con un modelo **De-Reverb / De-Echo** para eliminar colas de reverberación y ecos de sala.

### Opciones Recomendadas

#### Opción 1A: BS-RoFormer (*Band-Split RoPE Transformer*) — SOTA en Transparencia
* **Origen / Ecosistema:** Arquitectura original de ByteDance (arXiv:2309.02612); checkpoints comunitarios SOTA mantenidos por *Viperx* (ej. `model_bs_roformer_ep_317_sdr_12.9755.ckpt`), *MVSEP* y *ZFTurbo (MSST)*.
* **Cómo funciona:** Divide el espectrograma complejo en bandas de frecuencia discretas y aplica bloques Transformer con *Rotary Position Embeddings (RoPE)* para modelar relaciones intrabanda e interbanda.
* **Calidad / Benchmarks:** Referencia absoluta en MVSEP/Multisong con **11.3 – 12.9+ dB SDR** en voz. Prácticamente elimina el efecto "metálico" o "acuoso" y el sangrado de platillos/sintetizadores.
* **Frecuencia de muestreo:** 44.1 kHz estéreo nativo.
* **Licencia:** MIT (arquitectura base `lucidrains/BS-RoFormer` y pesos comunitarios principales).
* **Requisitos de Hardware:**
  * **Peso en disco:** ~300 – 400 MB (~72M – 100M parámetros).
  * **VRAM recomendada:** **6 – 12 GB** en FP16/FP32 (reducible a **< 4 GB** usando ONNX Runtime o cuantización GGUF/segmentos pequeños).
  * **RAM del sistema:** 8 – 16 GB.
  * **Velocidad:** Lenta en CPU; moderada en GPU dedicada (atención cuadrática pesada).

#### Opción 1B: Mel-Band RoFormer — SOTA en Naturalidad y Post-Procesado
* **Origen / Ecosistema:** Derivado de ByteDance (arXiv:2310.01809); checkpoints destacados de *Kimberley Jensen*, *Becruily*, *Unwa*, *Gabox* y *Sucial*.
* **Cómo funciona:** Similar a BS-RoFormer, pero divide el espectro en **bandas solapadas en escala Mel**, alineadas con la percepción auditiva humana.
* **Calidad / Benchmarks:** **11.1 – 12.5+ dB SDR** en voz. Destaca por conservar el "aire" natural en frecuencias altas (respiraciones, sibilancias) sin sonar robótico.
* **Ecosistema de refinado (ventaja clave):** Existen checkpoints específicos de esta misma arquitectura para:
  * **Lead vs. Backing Vocals (Karaoke):** `mel_band_roformer_karaoke` (*aufr33 / viperx*).
  * **De-Reverb / De-Echo:** `deverb_mel_band_roformer` / `de_big_reverb_mbr` (*Sucial / anvuew*) para obtener acapellas secas de estudio.
* **Frecuencia de muestreo:** 44.1 kHz estéreo nativo.
* **Licencia:** MIT.
* **Requisitos de Hardware:**
  * **Peso en disco:** ~350 – 550 MB (~80M – 135M parámetros).
  * **VRAM recomendada:** **6 – 12 GB** (optimizable con *chunking* / ONNX).
  * **RAM del sistema:** 8 – 16 GB.
  * **Velocidad:** Similar a BS-RoFormer (pesado en CPU; ágil en GPU NVIDIA RTX).

#### Opción 1C: SCNet (*Sparse Compression Network*, Large / XL) — Alternativa Sólida
* **Origen / Ecosistema:** Investigación académica (China), integrado en *MSST* y *MVSEP*.
* **Cómo funciona:** Red de compresión dispersa que divide bandas de frecuencia con distintas tasas de compresión para preservar tanto fundamentos graves como transitorios agudos.
* **Calidad / Benchmarks:** **~10.7 – 11.5 dB SDR** en voz. Muy buena integridad estructural; se usa frecuentemente en *ensembles* junto a RoFormers.
* **Licencia:** MIT / Open-Source Research (verificar checkpoint concreto).
* **Requisitos de Hardware:**
  * **Peso en disco:** ~400 – 800+ MB (~100M – 200M+ parámetros en XL).
  * **VRAM recomendada:** **8 – 16 GB** en precisión nativa.
  * **Velocidad:** Moderada a lenta.

#### Opción 1D: HTDemucs v4 (`htdemucs_ft`) — Opción Ligera / Fallback CPU
* **Origen / Ecosistema:** Meta AI (`facebookresearch/demucs`).
* **Cómo funciona:** Arquitectura híbrida que procesa simultáneamente la forma de onda (dominio temporal) y el espectrograma (dominio frecuencial) mediante Transformers.
* **Calidad / Benchmarks:** **~9.2 dB SDR** en voz. Queda por detrás de los RoFormer en limpieza extrema (puede dejar leves artefactos en voces con mucha reverb), pero es muy estable.
* **Licencia:** MIT.
* **Requisitos de Hardware:**
  * **Peso en disco:** ~300 MB (modelo base) hasta ~1.2 GB (`htdemucs_ft`, bolsa de 4 modelos).
  * **VRAM recomendada:** **3 – 6 GB** (excelente rendimiento también en **CPU** y Apple Silicon vía MLX/MPS).
  * **Velocidad:** Muy rápida (~0.3x – 0.5x tiempo real en GPU moderna).

### Tabla Comparativa — Extracción de Voz (Acapella)

| Modelo | SDR Voz (aprox.) | Calidad Percibida | VRAM Mín. / Rec. | Tamaño Peso | Velocidad (GPU) | Licencia |
| :--- | :---: | :--- | :---: | :---: | :---: | :--- |
| **BS-RoFormer (Viperx/MVSEP)** | **11.3 – 12.9+ dB** | Máxima transparencia | 6 GB / 10+ GB | ~350 MB | Media-Lenta | MIT |
| **Mel-Band RoFormer** | **11.1 – 12.5+ dB** | Máxima naturalidad + De-Reverb/Karaoke | 6 GB / 10+ GB | ~450 MB | Media-Lenta | MIT |
| **SCNet (Large/XL)** | 10.7 – 11.5 dB | Muy alta, ideal para *ensembles* | 8 GB / 12+ GB | 400–800 MB | Media-Lenta | MIT / Research |
| **HTDemucs-FT** | ~9.2 dB | Buena, ocasional artefacto en agudos | 3 GB / 6 GB (CPU ok) | ~1.2 GB | Muy Rápida | MIT |

---

## 3. Tarea 2: Extracción de Voz → Archivo "Instrumental"

### Consideraciones Técnicas
Existen dos formas de obtener el instrumental de una canción:
1. **Inversión de fase (Resta):** `Instrumental = Mezcla Original - Acapella Extraída`. Es muy rápido (solo se ejecuta un modelo), pero cualquier sangrado instrumental que se coló en la acapella desaparece del instrumental (dejando "huecos" en frecuencias medias/batería) y cualquier resto de voz no capturado queda audible.
2. **Modelo entrenado específicamente para Instrumental (o *Ensemble*):** Modelos cuya función de pérdida prioriza la reconstrucción limpia del instrumental completo (conservando transitorios de caja, guitarras y *reverb* de la mezcla). **Ofrece la máxima calidad posible.**

### Opciones Recomendadas

#### Opción 2A: Mel-Band RoFormer (Checkpoints dedicados a Instrumental) — SOTA
* **Checkpoints destacados:** `mel_band_roformer_instrumental_becruily`, variantes *Gabox Inst* y *Unwa Inst v1e/v2*.
* **Fortalezas:** Entrenados específicamente para maximizar el SDR del instrumental (superando los **16.5 – 17.5+ dB SDR** en benchmarks MVSEP). Mantienen intactos los transitorios de percusión y las guitarras que comparten rango de frecuencias con la voz.
* **Requisitos de Hardware:** Idénticos a Mel-Band RoFormer (**6 – 12 GB VRAM**, ~450 MB disco, MIT).

#### Opción 2B: Ensemble BS-RoFormer + Mel-Band RoFormer — Máxima Calidad Absoluta
* **Cómo funciona:** Se ejecutan ambos modelos sobre la misma canción y se promedian sus salidas (con pesos ponderados o mezcla por bandas de frecuencia, por ejemplo usando graves/medios de uno y agudos del otro).
* **Fortalezas:** Reduce los errores no correlacionados de cada arquitectura; es la técnica ganadora en las tablas de MVSEP para calidad de estudio/mastering.
* **Contrapartida:** Duplica el tiempo de cómputo (aunque los modelos se pueden cargar secuencialmente en VRAM para no duplicar memoria).

#### Opción 2C: SCNet (Large / XL) & MDX23C — Alternativas de Alto Rendimiento
* **SCNet Large/XL:** Alcanza **~17.05 dB SDR** en instrumental en benchmarks MVSEP; excelente preservación de dinámicas de batería y bajo.
* **MDX23C (`MDX23C-8KFFT-InstVoc_HQ`):** Arquitectura híbrida TFC-TDF v3 que fue SOTA antes de los RoFormer. Sigue siendo muy valorada por su limpieza en instrumentales de pop/rock/electrónica y menor coste que los Transformers puros.
  * **Hardware MDX23C:** **4 – 8 GB VRAM**, peso ~300 MB, licencia MIT.

#### Opción 2D: HTDemucs-FT (Inversión o Suma de Stems No Vocales)
* **Cómo funciona:** Separar en 4 pistas y sumar `Drums + Bass + Other` (o usar el modo `--two-stems=vocals`).
* **Fortalezas:** Rápido, estable, ligero (**3 – 6 GB VRAM** o CPU), licencia MIT. Ideal como modo "Rápido" en la app.

### Tabla Comparativa — Extracción de Instrumental

| Modelo / Estrategia | SDR Instrumental (aprox.) | Preservación de Transitorios | VRAM Mín. / Rec. | Velocidad | Licencia |
| :--- | :---: | :--- | :---: | :---: | :--- |
| **Mel-Band RoFormer (Inst)** | **17.0 – 17.8+ dB** | Excelente | 6 GB / 10+ GB | Media-Lenta | MIT |
| **Ensemble BS + Mel-Band** | **17.5 – 18.2+ dB** | Excepcional (Estudio) | 6 GB / 12 GB (secuencial) | Lenta (2x) | MIT |
| **SCNet (Large/XL)** | ~17.05 dB | Muy alta | 8 GB / 16 GB | Media-Lenta | MIT / Research |
| **MDX23C InstVoc HQ** | ~15.5 – 16.5 dB | Muy buena | 4 GB / 8 GB | Media | MIT |
| **HTDemucs-FT** | ~14.5 – 15.5 dB | Buena | 3 GB / 6 GB (CPU ok) | Muy Rápida | MIT |

---

## 4. Tarea 3: Separación por Pistas (Multi-Stem) → "Audio por Pista"

### Niveles de Granularidad
* **4 Pistas (Estándar):** Voz (*Vocals*), Batería (*Drums*), Bajo (*Bass*), Otros (*Other*).
* **6 Pistas (Extendido):** Voz, Batería, Bajo, **Guitarra (*Guitar*)**, **Piano**, Otros.
* **Sub-pistas especializadas:** Separación interna de la batería (**DrumSep**: Bombo, Caja, Toms, Hi-Hat, Platos/Ride) o separación de voz en **Principal + Coros**.

### Opciones Recomendadas

#### Opción 3A: BS-RoFormer-SW (6-Stem) — SOTA en 6 Pistas
* **Origen / Ecosistema:** Variantes comunitarias multi-stem de BS-RoFormer publicadas en MVSEP y Hugging Face.
* **Pistas:** 6 pistas (Vocals, Drums, Bass, Guitar, Piano, Other).
* **Calidad:** Referencia actual en separación de 6 pistas. Resuelve mucho mejor que HTDemucs el clásico problema de solapamiento en frecuencias medias entre **guitarras distorsionadas, pianos y sintetizadores**, con mínimos artefactos de fase.
* **Licencia:** MIT / Open Weights comunitarios.
* **Requisitos de Hardware:**
  * **Peso en disco:** ~350 – 500 MB.
  * **VRAM recomendada:** **8 – 12+ GB** (alta carga computacional al generar 6 máscaras complejas).
  * **Velocidad:** Lenta en comparación con Demucs; requiere GPU dedicada para tiempos razonables.

#### Opción 3B: HTDemucs v4 (`htdemucs_ft` y `htdemucs_6s`) — Estándar Industrial Equilibrado
* **Origen:** Meta AI (`facebookresearch/demucs`).
* **Variantes:**
  * `htdemucs_ft` (**4 pistas**): Versión *fine-tuned* (4 modelos en conjunto). Extremadamente fiable en batería y bajo.
  * `htdemucs_6s` (**6 pistas**): Añade **Guitarra** y **Piano** de forma nativa.
* **Calidad:** Muy buena en 4 pistas; en 6 pistas la guitarra es muy aprovechable, mientras que el piano puede sufrir algo de sangrado hacia *Other* en mezclas muy densas.
* **Licencia:** MIT.
* **Requisitos de Hardware:**
  * **Peso en disco:** ~300 MB (`htdemucs_6s`) a ~1.2 GB (`htdemucs_ft`).
  * **VRAM recomendada:** **4 – 6 GB** (corre sin problemas en CPU y Apple Silicon).
  * **Velocidad:** Muy rápida (las 4 o 6 pistas en una sola pasada).

#### Opción 3C: SCNet XL (4-Stem) y BS-RoFormer (4-Stem) — SOTA en 4 Pistas
* **Uso ideal:** Cuando el usuario solo necesita las 4 pistas clásicas (Vocals, Drums, Bass, Other) con la máxima fidelidad posible para remezclas o *mastering*.
* **Calidad:** Superan consistentemente a `htdemucs_ft` en SDR promedio de 4 pistas (especialmente en *Vocals* y *Other*).
* **Requisitos de Hardware:** **8 – 16 GB VRAM**, velocidad media-lenta.

#### Opción 3D: Modelos Complementarios para Sub-Pistas (Modularidad Avanzada)
* **DrumSep (basado en MDX23C / Demucs / RoFormer):** Toma la pista de *Drums* ya extraída y la divide en **Kick, Snare, Toms, Hi-Hat, Crash/Ride** (4 a 6 sub-pistas).
  * **Hardware:** **4 – 8 GB VRAM**, ~300 MB en disco.
* **Pipeline Híbrido Recomendado (Máxima Calidad):** Extraer primero *Vocals* con BS-RoFormer/Mel-Band RoFormer, luego separar el instrumental resultante con BS-RoFormer-SW (6-stem) o SCNet/HTDemucs, garantizando que no haya sangrado vocal en las pistas instrumentales.

### Tabla Comparativa — Separación Multi-Stem

| Modelo | N.º Pistas | Calidad Guitarra/Piano | Calidad Batería/Bajo | VRAM Mín. / Rec. | Velocidad | Licencia |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **BS-RoFormer-SW** | 6 | **Excelente (SOTA)** | Excelente | 8 GB / 12+ GB | Lenta | MIT |
| **HTDemucs (`htdemucs_6s`)** | 6 | Buena (algo de sangrado) | Muy buena | 4 GB / 6 GB | Muy Rápida | MIT |
| **HTDemucs (`htdemucs_ft`)** | 4 | N/A (en *Other*) | Excelente | 4 GB / 6 GB | Rápida | MIT |
| **SCNet XL / BS-RoFormer 4s** | 4 | N/A (en *Other*) | **Excelente (SOTA)** | 8 GB / 16 GB | Media-Lenta | MIT / Research |
| **DrumSep** *(encadenado)* | 4–6 (Batería) | N/A | Especialista percusión | 4 GB / 8 GB | Media | Open Source |

---

## 5. Tarea 4: Extracción Guiada por Texto → "Audio Descrito Aislado"

### Consideraciones Técnicas (LASS — *Language-Queried Audio Source Separation*)
A diferencia de la separación por pistas fijas, aquí el usuario escribe una descripción libre (ej. *"saxofón solista"*, *"palmas"*, *"sintetizador arpegiado"*, *"voz femenina susurrando"*).
En este campo hay **dos factores críticos** al aplicarlo a canciones:
1. **Paradigma:** Los modelos **discriminativos** (enmascaramiento tiempo-frecuencia) son rápidos y fieles a la fase original, pero dejan "agujeros" cuando los sonidos se solapan mucho. Los modelos **generativos** (*Flow Matching* / Difusión en espacio latente) reconstruyen el sonido limpio sin agujeros, aunque son más pesados.
2. **Frecuencia de muestreo nativa:** Muchos modelos académicos operan a **16 kHz** (calidad telefónica/radio, corta por encima de 8 kHz) o **32 kHz**, lo cual limita la fidelidad musical frente a **44.1 / 48 kHz**.

### Opciones Recomendadas

#### Opción 4A: Meta SAM Audio (*Segment Anything for Audio*) — SOTA Alta Fidelidad
* **Origen:** Meta AI (familia *Segment Anything* extendida a audio).
* **Arquitectura:** *Flow-Matching Diffusion Transformer* operando en el espacio latente de un **DAC-VAE** (*Descript Audio Codec* + VAE).
* **Capacidades:** Soporta **prompts de texto libre**, prompts temporales (*time-span anchors*, indicar en qué segundos suena el objetivo) y prompts visuales (en vídeo). Devuelve tanto el audio aislado (*target*) como el residuo (*residual*).
* **Calidad y Fidelidad:** **44.1 kHz / 48 kHz nativos**, lo que lo convierte en el primer modelo fundacional abierto de separación por texto verdaderamente apto para producción musical de alta fidelidad. Disponible en tamaños **Small, Base y Large**.
* **Licencia:** **SAM License** (pesos abiertos pero *gated* en Hugging Face; requiere aceptar términos). Permite uso comercial y despliegue local, pero incluye restricciones de uso prohibido y requisitos de atribución/redistribución (no es MIT/Apache pura).
* **Requisitos de Hardware:**
  * **VRAM recomendada:** **~13 – 14 GB** para el modelo **Base** en FP16 (ideal GPU de 16–24 GB como RTX 4080/4090/3090; la variante **Small** requiere menos, y activar *reranking* de candidatos o el modelo **Large** requiere >16–24 GB).
  * **RAM del sistema:** 16 – 32 GB.
  * **Velocidad:** Moderada-Lenta (muestreo iterativo de *Flow Matching*).

#### Opción 4B: CLAPSep — Mejor Opción Permissive Open Source (MIT) a 44.1 kHz
* **Origen:** Investigación académica open source (`CLAPSep`, basada en LAION-CLAP / HTS-AT).
* **Arquitectura:** Condicionamiento multimodal mediante embeddings **CLAP** (*Contrastive Language-Audio Pretraining*) + decodificador ligero de separación.
* **Capacidades:** Acepta tanto **descripciones de texto** como **ejemplos de audio** (y combinaciones positivo/negativo: "extraer X, excluir Y").
* **Frecuencia de muestreo:** Variantes hasta **44.1 kHz**.
* **Licencia:** **MIT License** (dependencias MIT / CC0-1.0 — máxima libertad comercial).
* **Requisitos de Hardware:**
  * **VRAM recomendada:** **6 – 12 GB** (inferencia rápida en una sola pasada).
  * **RAM del sistema:** 8 – 16 GB.

#### Opción 4C: AudioSep — Estándar Open Source Discriminativo
* **Origen:** Audio-AGI (Universidad de Surrey & ByteDance — `Audio-AGI/AudioSep`).
* **Arquitectura:** Red de separación ResUNet condicionada por codificador de texto CLAP/Flan-T5 mediante enmascaramiento tiempo-frecuencia.
* **Capacidades:** Excelente generalización *zero-shot* para instrumentos musicales, efectos de sonido y voz. Gran adopción comunitaria y pipelines muy probados.
* **Frecuencia de muestreo:** **32 kHz nativos** (frecuencias hasta 16 kHz: aceptable para muchos instrumentos, pero pierde brillo en platillos y agudos extremos).
* **Licencia:** Open source (revisar términos específicos del repositorio/pesos de ByteDance para uso comercial).
* **Requisitos de Hardware:**
  * **VRAM recomendada:** **6 – 10 GB** (inferencia rápida *single-pass*).
  * **RAM del sistema:** 8 – 16 GB.

#### Opción 4D: FlowSep — SOTA Académico Generativo (*Rectified Flow Matching*)
* **Origen:** Audio-AGI / Universidad de Surrey (`Audio-AGI/FlowSep`, ICASSP).
* **Arquitectura:** **Rectified Flow Matching (RFM)** en el espacio latente de un VAE (estilo AudioLDM) condicionado por **Flan-T5-Large**.
* **Calidad:** Supera a los modelos de enmascaramiento (como AudioSep) en calidad perceptual cuando hay **solapamientos muy densos**, ya que reconstruye el espectrograma de forma continua sin huecos espectrales.
* **Limitación crítica para música:** Opera internamente a **16 kHz** (reconstruido mediante vocoder), lo que lo hace excelente para diseño sonoro, diálogo o muestras *lo-fi*, pero insuficiente para *mastering* musical Hi-Fi.
* **Licencia:** Open-source académico (variantes comunitarias como *FlowSep-hive* bajo **Apache 2.0**).
* **Requisitos de Hardware:**
  * **VRAM recomendada:** **10 – 16 GB** (carga simultánea de Flan-T5 + VAE + Vocoder + ~10 pasos de ODE solver).

*(Nota: También están emergiendo arquitecturas académicas recientes como **HybridSep** y **HSM-TSS** que combinan SSL + CLAP + entrenamiento adversarial, aunque aún con menor madurez de ecosistema para integración directa en apps de escritorio).*

### Tabla Comparativa — Extracción Guiada por Texto

| Modelo | Paradigma | Sample Rate Nativo | Calidad en Música | VRAM Mín. / Rec. | Velocidad | Licencia |
| :--- | :--- | :---: | :--- | :---: | :---: | :--- |
| **Meta SAM Audio** | Generativo (Flow-Matching + DAC-VAE) | **44.1 / 48 kHz** | **Excelente (SOTA)** | ~10 GB (Small) / **14+ GB (Base)** | Media-Lenta | SAM License *(gated)* |
| **CLAPSep** | Discriminativo (CLAP Multimodal) | **Hasta 44.1 kHz** | Buena – Muy buena | 6 GB / 8–12 GB | Rápida | **MIT** |
| **AudioSep** | Discriminativo (ResUNet + CLAP) | 32 kHz | Buena (huecos en solapes) | 6 GB / 8–10 GB | Rápida | Open Source Research |
| **FlowSep** | Generativo (RFM + Flan-T5 + VAE) | 16 kHz | Limitada en agudos (excelente en solapes) | 10 GB / 16 GB | Media-Lenta | Research / Apache 2.0 |

---

## 6. Tarea 5: Transcripción de Audio a MIDI (AMT) → Archivo "MIDI"

### Consideración Arquitectónica Clave
Existen dos enfoques para transcribir un fragmento de audio a MIDI:
1. **Transcripción directa de mezcla completa (*End-to-End Multi-Track*):** Un único modelo intenta identificar todos los instrumentos y sus notas a la vez. Es cómodo, pero su precisión cae en mezclas muy densas.
2. **Pipeline "Separar primero → Transcribir con Especialistas":** Dado que nuestra plataforma ya dispondrá de modelos SOTA de separación (Tareas 1–3), **separar el fragmento en pistas aisladas y pasar cada pista por el transcriptor especialista óptimo ofrece la máxima precisión MIDI posible**.

### Opciones Recomendadas

#### Opción 5A: YourMT3 / YourMT3+ — SOTA Multipista y Polifónico Directo
* **Origen:** Queen Mary University of London (`mimbres/YourMT3`), evolución avanzada del **MT3** de Google Research.
* **Arquitectura:** Modelo *Sequence-to-Sequence* con encoder Transformer jerárquico en tiempo-frecuencia (YPTF) + capas **Mixture of Experts (MoE)**.
* **Capacidades:**
  * Transcribe **múltiples instrumentos simultáneamente** (piano, guitarra, bajo, cuerdas, vientos, sintetizadores, batería) **y voz** directamente desde una mezcla completa, asignando cada uno a su canal/programa General MIDI.
  * Supera al MT3 original logrando **~88.4% – 88.7% Onset F1** en benchmarks de piano/ensembles.
* **Licencia:** **Apache-2.0** (código y pesos principales muy permisivos).
* **Requisitos de Hardware:**
  * **VRAM recomendada:** **6 – 12 GB** en GPU para inferencia fluida.
  * **Modo CPU:** Soportado, consume alrededor de **15 GB de RAM** del sistema (más lento).

#### Opción 5B: Spotify Basic Pitch — SOTA Ligero para Pistas Aisladas con Expresividad
* **Origen:** Spotify (`spotify/basic-pitch`).
* **Arquitectura:** Red neuronal convolucional (CNN) ultraligera optimizada para baja latencia.
* **Capacidades:**
  * **Polifónico**, diseñado específicamente para **un instrumento aislado a la vez** (guitarra, bajo, piano, sintetizador, voz).
  * **Ventaja única:** Excelente detección nativa de **pitch bends, slides y vibrato**, algo que los modelos basados en tokens discretos (como MT3) cuantizan o pierden.
  * No recomendado sobre mezclas completas densas (genera notas solapadas ruidosas).
* **Licencia:** **Apache-2.0**.
* **Requisitos de Hardware:**
  * **Peso en disco:** < 20 MB.
  * **VRAM / CPU:** **No requiere GPU** (corre en tiempo real o más rápido en cualquier CPU estándar con < 2 GB RAM; compatible con ONNX, TensorFlow, CoreML).

#### Opción 5C: Especialistas de Máxima Precisión por Instrumento (Para Pipeline Híbrido)
Si el usuario busca la **máxima calidad absoluta** tras separar las pistas, se recomienda enrutar cada pista a su modelo especialista:

1. **Piano → Transkun v2** (`yujia-yan/transkun`) o **ByteDance Piano Transcription** (`bytedance/piano_transcription`):
   * **Transkun v2:** Transformer + capa neuronal *semi-CRF*. Estado del arte absoluto en piano clásico/jazz (precisión extrema en *onsets*, *offsets* y *velocity*). Licencia **MIT**. Requiere **4 – 8 GB VRAM** (o CPU moderada).
   * **ByteDance High-Res Piano:** Captura con gran precisión el **pedal de sustain (CC64)** y dinámicas de velocidad. Requiere **4 – 6 GB VRAM**.
2. **Voz (Acapella) → ROSVOT** (`RickyL-2000/ROSVOT`):
   * **ROSVOT (*Robust Singing Voice Transcription*):** Modelo especializado en transcripción de voz cantada a notas MIDI. Muy robusto frente al vibrato, glissandos y respiraciones; detecta inicios, finales y límites de sílabas mucho mejor que transcriptores genéricos. Disponible incluso en formatos cuantizados (GGUF). Requiere **4 – 6 GB VRAM** (o CPU).
3. **Batería → ADTOF / ADTOF-PyTorch** (`MZehren/ADTOF`):
   * **ADTOF:** Red CRNN entrenada sobre anotaciones reales de batería acústica (no solo sintética). Transcribe con alta precisión golpes y velocidades de bombo, caja, hi-hat, toms y platos. Ideal combinado con la pista de batería separada (o con DrumSep). Muy ligero (**2 – 4 GB VRAM** o CPU).
4. **Suite Todo-en-Uno Alternativa → Omnizart** (`Music-and-Culture-Technology-Lab/omnizart`):
   * Framework modular en Python con submodelos para *music*, *drum*, *vocal* y *chord*. Útil como referencia académica, aunque individualmente superado hoy por YourMT3+ y los especialistas anteriores.

### Tabla Comparativa — Transcripción Audio a MIDI

| Modelo | Especialidad | Polifónico | Pitch Bends | VRAM Mín. / Rec. | Velocidad | Licencia |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **YourMT3+** | Mezcla completa / Multipista + Voz | Sí (Multipista) | No (cuantizado) | 6 GB / 12 GB (CPU ~15 GB RAM) | Media | **Apache-2.0** |
| **Spotify Basic Pitch** | Pista aislada (Guitarra, Bajo, Voz, Lead) | Sí (1 pista) | **Sí (Excelente)** | **CPU ok** (< 2 GB RAM) | Muy Rápida | **Apache-2.0** |
| **Transkun v2** | Solo Piano (SOTA) | Sí | No (pedales/vel.) | 4 GB / 8 GB (CPU ok) | Rápida | **MIT** |
| **ByteDance Piano** | Solo Piano + Sustain Pedal | Sí | No (CC64 pedal) | 4 GB / 6 GB | Rápida | MIT / Research |
| **ROSVOT** | Solo Voz Cantada (SOTA) | Monofónico | Robusto a vibrato | 4 GB / 6 GB (CPU ok) | Rápida | Open Source |
| **ADTOF-PyTorch** | Solo Batería (SOTA) | Percusión | N/A (Velocity) | 2 GB / 4 GB (CPU ok) | Muy Rápida | Open Source |

---

## 7. Ecosistema de Integración Local y Arquitectura Sugerida

### Librerías y Runtimes Clave
Para evitar mantener cinco motores de inferencia completamente dispares en la aplicación, el ecosistema actual ofrece capas de unificación muy maduras:
* **`python-audio-separator` (CLI / Python API):** Unifica bajo una sola interfaz los modelos **BS-RoFormer**, **Mel-Band RoFormer** (incluidos Karaoke y De-Reverb), **MDX23C**, **SCNet** y **HTDemucs**. Soporta PyTorch (CUDA/MPS) y **ONNX Runtime** (aceleración GPU en Windows vía DirectML para AMD/Intel y CUDA para NVIDIA).
* **PyTorch + Hugging Face `transformers` / `diffusers`:** Necesario para ejecutar **Meta SAM Audio**, **AudioSep / CLAPSep / FlowSep** y **YourMT3+**.
* **ONNX Runtime / CoreML:** Ideal para **Basic Pitch** y variantes exportadas de RoFormer/Demucs, reduciendo drásticamente el consumo de VRAM y eliminando dependencias pesadas.

### Flujo de Pipeline Encadenado (Sinergia entre Módulos)

```mermaid
flowchart LR
    A["Archivo de Audio Original"] --> B{"Modo de Operación"}

    B -->|"1. Acapella"| C1["BS-RoFormer / Mel-Band RoFormer"]
    C1 -->|"Opcional"| C2["Mel-Band Karaoke / De-Reverb"]
    C2 --> OUT1["Acapella WAV/FLAC"]

    B -->|"2. Instrumental"| D1["Mel-Band RoFormer Inst / Ensemble"]
    D1 --> OUT2["Instrumental WAV/FLAC"]

    B -->|"3. Por Pistas"| E1["BS-RoFormer-SW 6s / HTDemucs"]
    E1 -->|"Opcional"| E2["DrumSep (Sub-batería)"]
    E2 --> OUT3["Stems por Pista WAV/FLAC"]

    B -->|"4. Por Texto"| F1["Meta SAM Audio / CLAPSep / AudioSep"]
    F1 --> OUT4["Audio Descrito Aislado WAV"]

    B -->|"5. Audio a MIDI"| G1{"¿Mezcla o Pista?"}
    G1 -->|"Mezcla Directa"| G2["YourMT3+"]
    G1 -->|"Máxima Calidad"| E1
    E1 --> G3["Especialistas: Transkun / ROSVOT / ADTOF / Basic Pitch"]
    G2 --> OUT5["Archivo MIDI (.mid)"]
    G3 --> OUT5
```

### Perfiles de Hardware Local (Estimación Global)

| Perfil de Equipo | Hardware Típico | Modelos Ejecutables con Fluidez | Almacenamiento de Pesos |
| :--- | :--- | :--- | :--- |
| **Nivel Básico (Solo CPU / GPU Integrada)** | CPU moderna (8+ cores), 16 GB RAM | HTDemucs, Basic Pitch, ADTOF, ROSVOT (GGUF), Transkun (lento). RoFormers solo en ONNX/GGUF con espera alta. | ~2 – 4 GB |
| **Nivel Recomendado (GPU Gama Media)** | NVIDIA RTX 3060 / 4060 / 4070 (8–12 GB VRAM) o Apple Silicon M2/M3 Pro (16–18 GB RAM unificada) | **BS-RoFormer**, **Mel-Band RoFormer**, **HTDemucs**, **CLAPSep**, **AudioSep**, **YourMT3+** y todos los especialistas MIDI. | ~5 – 10 GB |
| **Nivel Estudio / Máxima Calidad** | NVIDIA RTX 3090 / 4080 / 4090 / 5090 (16–24+ GB VRAM) o Mac Studio (32+ GB) | **Todos los modelos SOTA sin restricciones**: **Meta SAM Audio (Base/Large)**, **Ensembles RoFormer + SCNet XL**, **BS-RoFormer-SW 6-Stem** y pipelines encadenados rápidos. | ~15 – 25 GB (colección completa) |

---

## 8. Puntos Clave para Discutir Antes de Elegir el Stack Definitivo

1. **Licenciamiento Comercial vs. Uso Personal/Open Source:**
   * Si la plataforma va a distribuirse comercialmente, conviene priorizar modelos **MIT / Apache-2.0** (BS-RoFormer, Mel-Band RoFormer, HTDemucs, CLAPSep, YourMT3+, Basic Pitch, Transkun v2) y revisar cuidadosamente las cláusulas de la **SAM License** (y su requisito *gated* en Hugging Face) si se integra Meta SAM Audio.
2. **Gestión de Descarga de Modelos:**
   * Los pesos completos de todos los modelos pueden sumar entre **10 y 25 GB**. Lo más práctico en una app de escritorio es implementar un **gestor de descarga bajo demanda** por módulo (similar al *Download Center* de UVR).
3. **Perfiles de Calidad en la UI ("Rápido" vs. "Estudio"):**
   * Se puede ofrecer al usuario elegir por tarea entre un perfil **Rápido/Ligero** (ej. HTDemucs + Basic Pitch + CLAPSep) y un perfil **Máxima Calidad** (ej. BS/Mel-Band RoFormer + BS-RoFormer-SW + SAM Audio + Pipeline MIDI con especialistas).
4. **Soporte Multiplataforma de GPU:**
   * Definir si el objetivo principal es **Windows + NVIDIA (CUDA)**, o si también se requiere soporte de primera clase para **Apple Silicon (MPS/MLX)** y **AMD/Intel (DirectML / ROCm / ONNX)**.
