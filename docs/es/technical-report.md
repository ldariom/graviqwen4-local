# Informe Técnico de Viabilidad y Arquitectura: Agente Local Multimodal con Qwen 4 en Windows (RTX 5070 Ti)

> Informe original de viabilidad. Para el estado actual y las mediciones de Fase 0, consulta el [informe técnico en inglés](../en/technical-report.md).

> **Artículo original de referencia:** [Welcome Qwen 4: Cutting-edge intelligence on-device (Hugging Face Blog)](https://huggingface.co/blog/qwen4) *(diciembre de 2026)*  
> **Repositorio oficial del modelo:** [`Qwen/Qwen4-35B-A3B`](https://huggingface.co/Qwen/Qwen4-35B-A3B)  
> **Cuantizaciones GGUF dinámicas de referencia:** [`unsloth/Qwen4-35B-A3B-GGUF`](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF)

---

## 1. Resumen Ejecutivo y Objetivo del Proyecto

El presente informe analiza la viabilidad técnica y define la arquitectura de referencia para construir en **Windows 11** una **interfaz local de desarrollo agéntico (estilo Antigravity)** impulsada íntegramente en local por **`Qwen4-35B-A3B`**.

### Alcance funcional definido
- **Modo de ejecución:** **1 único agente activo a la vez (`-np 1`)**, evitando la competencia por VRAM entre múltiples hilos de inferencia simultáneos.
- **Ámbito de trabajo:** **1 único proyecto / carpeta local** por sesión, con acceso controlado al sistema de archivos, terminal y control de versiones Git.
- **Capacidades multimodales nativas:** procesamiento de **texto, imágenes** (capturas de pantalla, mockups, diagramas, páginas de PDF) **y vídeo** (grabaciones de pantalla o clips mediante extracción de fotogramas).
- **Flujo agéntico completo 100 % offline:** lectura, búsqueda, edición quirúrgica mediante *diffs* revisables, ejecución de comandos con aprobación explícita del usuario y control dinámico del nivel de razonamiento.

### Veredicto de viabilidad
**Viabilidad muy alta.** La combinación de una **NVIDIA GeForce RTX 5070 Ti (16 GB VRAM GDDR7, arquitectura Blackwell)**, un **Intel Core i7-14700KF**, **32 GB de RAM** y **1.8 TB de SSD NVMe** permite ejecutar `Qwen4-35B-A3B` con soporte visual (`mmproj`) de forma estable y productiva bajo un esquema de **carga híbrida GPU + RAM + *lazy-loading* en SSD**. Acotar el diseño a **un único agente sobre un único proyecto** elimina el cuello de botella de la concurrencia y concentra toda la VRAM útil y el ancho de banda de la GPU en el contexto activo.

---

## 2. Especificaciones del Equipo Windows (Entorno de Ejecución)

| Componente | Especificación confirmada | Implicación técnica para el proyecto |
| :--- | :--- | :--- |
| **Sistema Operativo** | Microsoft Windows 11 Pro (Versión `10.0.26300`) | Compatible con compilaciones CUDA nativas para Blackwell, WSL2 y Python/Node recientes. |
| **GPU** | **NVIDIA GeForce RTX 5070 Ti (16 GB VRAM GDDR7)** · Arquitectura Blackwell (~896 GB/s, Tensor Cores FP4/BF16) · Controlador Studio `621.47` (1 dic. 2026) | Excelente velocidad de cómputo y *prefill* al leer repositorios, logs e imágenes. |
| **Pantalla** | Samsung 4K (`3840 × 2160` @ 60 Hz, 32 bits) | El compositor de Windows (DWM) y la salida 4K reservan típicamente **~1–1.5 GB de VRAM**, dejando **~14–14.5 GB VRAM efectivos** para inferencia. |
| **CPU** | Intel Core i7-14700KF (20 núcleos: 8P + 12E / 28 hilos) | Muy favorable para mover los expertos MoE que desborden a RAM del sistema sin desplomar la experiencia de uso. |
| **Memoria RAM** | **32.0 GB** | Windows 11 y aplicaciones ligeras consumen ~7–10 GB; quedan **~20–24 GB libres reales**, logrando **~36–38 GB combinados efectivos** (VRAM + RAM usable). Exige mantener la UI ligera. |
| **Almacenamiento** | SSD NVMe interno de **1.8 TB** | Capacidad amplia para múltiples variantes GGUF (~29–36 GB cada una), repositorios y lectura rápida *lazy* desde disco. |

---

## 3. Análisis Técnico de `Qwen4-35B-A3B`

Publicado bajo licencia abierta **Apache-2.0**, `Qwen4-35B-A3B` introduce un diseño arquitectónico pensado específicamente para llevar razonamiento largo, capacidades agénticas y multimodalidad nativa a hardware local.

### 3.1 Desglose de parámetros (~56–57B totales)
Aunque su nombre hace referencia al bloque principal de 35B, el checkpoint completo integra tres bloques diferenciados:
1. **Backbone MoE (~35B parámetros):** arquitectura *Mixture-of-Experts* con **256 expertos enrutados** (se activan **8 expertos enrutados + 1 experto compartido** por token), lo que supone solo **~3.8B parámetros activos por token**. Esto explica su alta velocidad de generación una vez ubicados los pesos activos.
2. **Tabla PLE (*Per-Layer N-gram Embeddings* / `per_layer_token_embd`, ~20.5B):** tabla masiva de embeddings n-gram por capa que aporta memoria léxica y estructural. **Ventaja clave en local:** no necesita residir íntegramente en VRAM; puede mantenerse en RAM del sistema o leerse bajo demanda desde SSD (*lazy-loading*).
3. **Cabezal MTP (*Multi-Token Prediction*, ~2B):** módulo integrado de predicción multitoken que habilita **decodificación especulativa nativa** sin cargar un segundo modelo borrador.

### 3.2 Atención híbrida y ventana de 1 millón de tokens
El decodificador cuenta con **40 capas** organizadas en **10 bloques repetidos** de:
- **3 × *Gated DeltaNet*** (atención lineal con estado de memoria fijo).
- **1 × *Qwen Sparse Attention* (QSA)** (atención dispersa con un indexador ligero por bloques de claves para recuperar tokens precisos a larga distancia).

**Impacto directo en la RTX 5070 Ti:** solo 1 de cada 4 capas (10 capas en total) mantiene una KV-cache tradicional, reduciendo drásticamente el crecimiento de VRAM al trabajar con historiales largos y permitiendo una ventana nativa de **1.048.576 tokens (1M)**. En la práctica local, trabajar cómodamente en rangos de **32K a 128K tokens** resulta perfectamente asumible dentro de los 14–14.5 GB VRAM útiles.

### 3.3 Multimodalidad y control de razonamiento
- **Multimodalidad nativa:** admite entradas de **texto, imagen y vídeo** para producir respuestas textuales y llamadas a herramientas. Su proyector visual en GGUF (`mmproj-F16.gguf`) pesa apenas **~903 MB**.
- **Esfuerzo de razonamiento configurable (`reasoning_effort`):** el mismo modelo cargado en memoria permite ajustar la profundidad del pensamiento interno entre **`off`**, **`low`**, **`high`** *(por defecto)* y **`xhigh`**. Esto permite alternar entre respuestas inmediatas (p. ej. renombrados o dudas simples) y depuración profunda sin descargar ni recargar pesos.

### 3.4 Rendimiento reportado en benchmarks relevantes
De acuerdo con la publicación y ficha técnica del modelo, destaca especialmente en tareas de ingeniería de software, agentes y visión:
- **DeepSWE v1.1 (Agente de Ingeniería de Software):** `61.8`
- **NL2Repo (Construcción de Repositorios):** `51.7`
- **APEX Agents v1.1:** `59.0`
- **AutomationBench-AA:** `57.9`
- **GPQA Diamond (Razonamiento científico):** `86.9%`
- **VideoIndex (Comprensión de vídeo):** `52.9`
- **Terminal-Bench 4.1:** `21.2`

---

## 4. Estrategia de Inferencia Local en RTX 5070 Ti (16 GB VRAM + 32 GB RAM)

### 4.1 Motor elegido: `llama.cpp` (`llama-server` con CUDA)
Para la configuración específica de **16 GB VRAM + 32 GB RAM** en Windows, el motor óptimo es **`llama.cpp` (`llama-server`) compilado con CUDA para Blackwell**:
- Soporta **reparto híbrido GPU + CPU RAM** por capas y tensores (`-ngl`, `-ot`, `-ncmoe`).
- Integra **`--lazy-mode on` / `auto`** y mapeo `mmap` para que la tabla PLE (`per_layer_token_embd`) no sature la VRAM ni la RAM.
- Soporta de forma nativa el proyector visual **`--mmproj`**, **Flash Attention (`--flash-attn on`)**, **MTP (`--spec-type draft-mtp`)** y *tool calling* estructurado vía plantilla **`--jinja`** sobre una API compatible con OpenAI (`/v1/chat/completions`).

> **Por qué no usar `vLLM` como primera opción aquí:** `vLLM` ofrece un rendimiento excelente cuando el modelo completo (o su versión FP8/NVFP4) cabe íntegramente dentro de la VRAM de la GPU; sin embargo, cuando se ve forzado a desbordar pesos hacia la RAM del sistema en tarjetas de 16 GB, pierde su ventaja y resulta mucho menos flexible que `llama.cpp` para orquestar *offload* parcial + *lazy-loading* del PLE. *(Opcionalmente, solo si en el futuro se valida una variante NVFP4 pura que quepa holgadamente junto con `mmproj` y KV-cache dentro de los ~14.5 GB útiles, podría evaluarse como alternativa).*

### 4.2 Cuantizaciones recomendadas (y qué evitar)
Para un agente de desarrollo es **imprescindible evitar cuantizaciones de 2 bits (`IQ2`)** aunque quepan por completo en VRAM: a 2 bits se degradan notablemente la generación de JSON estricto para *tool calling* y la precisión en reemplazos exactos de código.

| Variante recomendada | Tamaño en disco | Núcleo residente sin PLE (aprox.) | Perfil en RTX 5070 Ti + 32 GB RAM | Velocidad estimada (orientativa) |
| :--- | :---: | :---: | :--- | :--- |
| **`UD-IQ3_XXS`** *(Punto dulce velocidad)* | ~28.7 GB | ~17–19 GB | Casi todo el núcleo crítico cabe en los ~14.5 GB VRAM útiles; desborde mínimo a RAM + PLE *lazy*. | **~20–35 tok/s** generación · **200–400+ tok/s** *prefill* |
| **`UD-IQ4_XS`** *(Punto dulce calidad)* | ~32.0 GB | ~21–24 GB | Máxima fiabilidad en código y llamadas a herramientas; requiere mayor *offload* de expertos MoE a los 32 GB RAM (i7-14700KF). | **~15–25 tok/s** generación · *prefill* muy ágil |
| **`mmproj-F16.gguf`** *(Obligatorio)* | ~903 MB | ~0.9 GB (en VRAM) | Codificador visual para imágenes y fotogramas de vídeo. | Impacto mínimo en memoria |

### 4.3 Presupuesto objetivo de memoria con `-np 1` (un solo agente)
Al fijar un único slot concurrente (`-np 1`), toda la memoria se dedica exclusivamente a la sesión activa:
- **VRAM (~14–14.5 GB útiles descontando Windows + pantalla 4K):**
  - `mmproj-F16.gguf`: **~0.9 GB**
  - Capas de atención (DeltaNet + QSA), embeddings base y expertos compartidos: **~1.5–2.0 GB**
  - KV-cache para contexto de **32K–64K tokens** (muy ligera gracias a Gated DeltaNet): **~1.0–2.0 GB**
  - Máximo número de expertos MoE enrutados que quepan con margen de seguridad: **~9.5–10.5 GB**
- **RAM del sistema (32 GB totales):**
  - Expertos MoE restantes no alojados en VRAM + caché del SO para lectura *lazy* de `per_layer_token_embd`: **~8–14 GB**
  - Windows 11 + backend FastAPI + frontend web ligero + procesos del proyecto: **~9–12 GB**
  - Margen libre recomendado para evitar paginación agresiva: **≥ 4 GB**

### 4.4 Comando de referencia de `llama-server` para Windows (PowerShell)

```powershell
.\llama-server.exe `
  -m "C:\models\qwen4\Qwen4-35B-A3B-UD-IQ3_XXS.gguf" `
  --mmproj "C:\models\qwen4\mmproj-Qwen4-35B-A3B-F16.gguf" `
  -c 32768 `
  -np 1 `
  -ngl 99 `
  --load-mode mmap `
  --lazy-mode on `
  -ot "per_layer_token_embd=CPU" `
  --flash-attn on `
  --spec-type draft-mtp `
  --jinja `
  --host 127.0.0.1 `
  --port 8080
```

**Explicación de los parámetros clave:**
- `-m` / `--mmproj`: cargan el modelo principal y el proyector multimodal (~903 MB).
- `-c 32768`: ventana inicial segura de **32K tokens** (ampliable a `65536` tras validar la holgura de VRAM real en Fase 0).
- `-np 1`: **un único slot paralelo**, reservando toda la KV-cache y *prefix cache* para el agente activo.
- `-ngl 99`: intenta situar las capas en GPU.
- `--load-mode mmap --lazy-mode on -ot "per_layer_token_embd=CPU"`: mantiene la tabla PLE (~20.5B) fuera de la VRAM y la carga bajo demanda desde RAM/NVMe.
- `--flash-attn on`: reduce el consumo de VRAM de la atención y acelera el *prefill*.
- `--spec-type draft-mtp`: activa la decodificación especulativa con el cabezal MTP integrado en Qwen 4.
- `--jinja`: habilita la plantilla oficial para parseo nativo de *tool calling* y bloque de razonamiento.
- `--host 127.0.0.1 --port 8080`: expone la API OpenAI-compatible únicamente en `localhost`.

> **Nota de ajuste fino para `UD-IQ4_XS` o picos de VRAM:** si al probar `UD-IQ4_XS` (o al subir contexto a 64K) `llama-server` supera los ~14.5 GB VRAM disponibles o falla la asignación CUDA, se debe limitar el número de capas MoE en GPU ajustando `-ncmoe <N>` (por ejemplo, empezar bajando progresivamente desde `40` hacia `28`–`32` o usando reglas `-ot` específicas para tensores `.ffn_.*_exps.`) hasta estabilizar la VRAM con ~1 GB de margen libre. Asimismo, si una build concreta de `llama.cpp` usa nombres de flags ligeramente distintos (por ejemplo `-fa` frente a `--flash-attn on`, o `--lazy-mode auto`), la Fase 0 deberá verificar `.\llama-server.exe --help` antes de fijar los scripts de arranque.

### 4.5 Pipeline multimodal práctico (Imágenes y Vídeo)
1. **Imágenes (capturas de errores, interfaces, diagramas, páginas de PDF renderizadas):**
   - El backend codifica la imagen y la envía en el array `content` del endpoint `/v1/chat/completions` usando el formato estándar `image_url` (`data:image/jpeg;base64,...` o PNG).
   - **Regla de optimización:** antes de enviar una captura 4K (`3840 × 2160`), redimensionarla automáticamente en el backend a un máximo de **1280–1600 px** en su lado mayor (conservando relación de aspecto). Esto evita picos de VRAM en el Vision Transformer y ahorra miles de tokens visuales innecesarios, manteniendo botón opcional de «enviar a resolución original» para textos diminutos.
2. **Vídeo (grabaciones de pantalla de bugs o flujos de UI):**
   - El backend usa **`ffmpeg`** localmente para extraer fotogramas clave (p. ej. **1 fps** o detección de cambio de escena, con un **tope configurable de 8–16 fotogramas** por clip) y los adjunta como secuencia ordenada de imágenes con su marca de tiempo en el mismo mensaje. Esto garantiza compatibilidad estable con `llama-server` y control estricto del presupuesto de tokens.

---

## 5. Arquitectura Propuesta de la Interfaz Local (Tipo Antigravity)

### 5.1 Principio de diseño: interfaz ultraligera en RAM
Con **32 GB de RAM total** compartidos entre Windows, el *offload* de `Qwen4-35B-A3B` y las herramientas del proyecto del usuario (compiladores, servidores dev, etc.), **debe evitarse Electron** u otros shells pesados.

La combinación recomendada es:
- **Frontend:** aplicación web local en **React + Vite + TypeScript** (servida en navegador o empaquetable más adelante con **Tauri** si se desea ventana nativa ligera).
- **Backend / Orquestador:** servicio local en **Python (`FastAPI` + `uvicorn`)** (alternativa válida: Node/TypeScript), comunicándose por **HTTP + WebSocket / SSE** con el frontend y mediante el cliente estándar compatible con OpenAI hacia `llama-server` (`http://127.0.0.1:8080/v1`).

### 5.2 Diagrama de arquitectura (3 capas)

```text
┌───────────────────────────────────────────────────────────────────────────┐
│  CAPA 1: FRONTEND LIGERO (React + Vite + TypeScript / opcional Tauri)     │
│  • Selector de Proyecto (carpeta única) y árbol de archivos               │
│  • Chat multimodal (drag & drop / Ctrl+V de capturas y vídeos)            │
│  • Bloque colapsable de pensamiento + selector reasoning_effort           │
│  • Visor visual de Diffs (Aceptar / Revertir) + Aprobación de terminal    │
│  • Barra de telemetría en vivo: VRAM, RAM, tok/s y ocupación de contexto  │
└───────────────────────────────────────┬───────────────────────────────────┘
                                        │ HTTP REST + WebSocket / SSE
┌───────────────────────────────────────▼───────────────────────────────────┐
│  CAPA 2: ORQUESTADOR MONO-AGENTE (Python FastAPI + uvicorn)               │
│  • Gestor de Workspace: confinamiento estricto de rutas + Git checkpoints │
│  • Loop Agéntico Único: razonar → tool call → validar → observar          │
│  • Compactación automática de historial al superar umbral (ej. 75% de -c) │
│  • Ingesta multimodal: resize de imágenes (Pillow) + frames vídeo (ffmpeg)│
│  • Herramientas nativas: FS, ripgrep, edición por diff, terminal (PS/WSL2)│
│  • Persistencia local (SQLite): proyecto activo, sesiones, logs, diffs    │
│  • Extensibilidad opcional: cliente MCP (Model Context Protocol)          │
└───────────────────────────────────────┬───────────────────────────────────┘
                                        │ API OpenAI-compatible (127.0.0.1)
┌───────────────────────────────────────▼───────────────────────────────────┐
│  CAPA 3: MOTOR DE INFERENCIA — llama-server (CUDA Blackwell)              │
│  • Modelo único: Qwen4-35B-A3B (UD-IQ3_XXS o UD-IQ4_XS) + mmproj-F16      │
│  • -np 1 · --lazy-mode on · -ot per_layer_token_embd=CPU · draft-mtp      │
│  • Flash Attention + Prefix Caching automático entre turnos del agente    │
└───────────────────────────────────────────────────────────────────────────┘
```

### 5.3 Detalle de componentes del Backend

1. **Gestor de Proyecto Único y Seguridad de Rutas:**
   - Permite elegir o abrir una carpeta raíz local como proyecto activo.
   - Todas las operaciones de lectura, escritura o búsqueda validan la ruta canónica (`Path.resolve()`) contra la raíz del proyecto para impedir cualquier acceso fuera de la carpeta (*path traversal*).
   - **Persistencia en SQLite:** almacena configuración del proyecto, sesiones de chat, llamadas a herramientas, *diffs* propuestos/aplicados y métricas de rendimiento.

2. **Motor del Agente Único (Loop + Contexto):**
   - Ejecuta un bucle secuencial estricto (`max_iterations` configurable para evitar bucles infinitos): envía sistema + historial + herramientas → recibe respuesta en *streaming* (separando razonamiento y texto/tool calls) → ejecuta herramienta o pide aprobación → devuelve resultado.
   - **Aprovechamiento de *Prefix Caching*:** mantiene inmutable el *system prompt*, las definiciones de herramientas y el prefijo de la conversación para que `llama-server` reutilice la KV-cache en cada paso del bucle agéntico, acelerando drásticamente los turnos consecutivos.
   - **Control de `reasoning_effort`:** selector por mensaje o por defecto (`off`, `low`, `high`, `xhigh`) enviado en el payload a `llama-server`.
   - **Compactación de contexto:** cuando los tokens del hilo alcanzan ~75 % del `-c` configurado, dispara un resumen estructurado del progreso y decisiones clave para liberar contexto sin perder el hilo del proyecto.

3. **Catálogo de Herramientas Base del Agente:**
   - `list_dir(path)`: listado rápido de estructura evitando carpetas ruidosas (`node_modules`, `.git`, `.venv`, `dist`, `target`).
   - `find_files(pattern)`: localización por patrón glob.
   - `grep_search(query, path)`: búsqueda de texto/regex apoyada en **`ripgrep` (`rg`)**.
   - `read_file(path, start_line, end_line)`: lectura acotada por líneas para no inundar la ventana de contexto.
   - `edit_file(path, target, replacement)`: reemplazo exacto que genera previamente un **diff unificado** y permite modo «revisión previa» o «aplicación automática con backup».
   - `write_file(path, content)`: creación/sobreescritura controlada con registro de estado previo.
   - `run_command(command, cwd)`: ejecución en **PowerShell** o **WSL2 (recomendado como opción para proyectos web/Python/CLI)** con *timeout*, captura de `stdout`/`stderr` en tiempo real y **aprobación humana obligatoria** para comandos no incluidos en una *allowlist* de solo lectura.

4. **Checkpoints Git y Extensibilidad MCP:**
   - **Checkpoints Git:** si el proyecto es un repo Git (o tras inicializarlo con permiso del usuario), el backend puede crear automáticamente una rama/tag o `git stash create` / commit de respaldo antes de lotes de edición, permitiendo revertir en 1 clic.
   - **Cliente MCP (Fase posterior):** conexión opcional a servidores *Model Context Protocol* locales para añadir capacidades sin reescribir el núcleo.

### 5.4 Detalle de componentes del Frontend
- **Cabecera / Barra de Proyecto:** carpeta activa, rama Git actual, botón de «Crear checkpoint / Revertir» y estado de salud de `llama-server` (arrancar/detener/reiniciar).
- **Panel izquierdo (Explorador ligero):** árbol de archivos del proyecto activo e historial de sesiones de ese proyecto.
- **Panel central (Chat Agéntico Multimodal):**
  - *Streaming* en vivo de la respuesta, tarjetas colapsables de **Pensamiento (`thinking`)** y bloques por cada **llamada a herramienta**.
  - Zona de **arrastrar y soltar / pegar (`Ctrl+V`)** capturas de pantalla, imágenes o vídeos cortos (con vista previa y badge del número de fotogramas extraídos).
  - Selector rápido de esfuerzo de razonamiento (`off` · `low` · `high` · `xhigh`).
- **Panel derecho / Modal contextual:**
  - **Visor de Diffs** lado a lado o unificado con botones *Aplicar* / *Descartar*.
  - **Panel de Aprobación de Comandos** con el comando exacto, directorio de trabajo y salida de consola en tiempo real.
- **Barra inferior de Telemetría en vivo:** consulta periódica (`nvidia-smi` + `psutil` + métricas de respuesta de `llama-server`) mostrando **VRAM usada / 16 GB**, **RAM usada / 32 GB**, **velocidad (`tok/s`)** y **ocupación de contexto (`tokens / límite`)**.

---

## 6. Plan de Ejecución por Fases (Guía para Antigravity en Windows)

### Fase 0 — Validación del Motor y Benchmarks en la RTX 5070 Ti *(Obligatoria antes de programar la UI)*
1. Comprobar entorno Windows: versión de CUDA/driver NVIDIA, `nvidia-smi`, Python 3.11+, Node.js, `git`, `rg` (`ripgrep`), `ffmpeg` y disponibilidad de `winget` / WSL2.
2. Descargar o compilar la última release oficial de **`llama.cpp` para Windows con soporte CUDA** compatible con Blackwell (RTX 50xx) y verificar flags reales con `.\llama-server.exe --help`.
3. Descargar desde Hugging Face (`unsloth/Qwen4-35B-A3B-GGUF`) al SSD NVMe interno:
   - **`Qwen4-35B-A3B-UD-IQ3_XXS.gguf`** (~28.7 GB)
   - **`mmproj-Qwen4-35B-A3B-F16.gguf`** (~903 MB)
   - *(Opcional para comparativa directa)* **`Qwen4-35B-A3B-UD-IQ4_XS.gguf`** (~32.0 GB)
4. Arrancar `llama-server` con `-np 1 -c 32768` y ejecutar un script Python de *smoke test* que mida y registre:
   - Consumo real de VRAM (con el escritorio 4K activo) y RAM del sistema en reposo y bajo carga.
   - Velocidad real de *prefill* (`tok/s`) y generación (`tok/s`) con y sin `--spec-type draft-mtp`.
   - Prueba de **tool calling** en formato OpenAI JSON (`--jinja`) con varias llamadas encadenadas.
   - Prueba **multimodal** enviando una captura de pantalla de código/UI redimensionada a 1280 px.
   - Prueba de escalado de contexto a `65536` tokens para confirmar margen de VRAM.

### Fase 1 — Backend MVP + Loop Agéntico
1. Inicializar proyecto con estructura limpia (`backend/`, `frontend/`, `scripts/`).
2. Implementar `backend/` en FastAPI:
   - Gestor de ciclo de vida / conexión con `llama-server`.
   - Confinamiento de rutas al workspace único + almacenamiento SQLite.
   - Herramientas de archivos (`list_dir`, `find_files`, `grep_search`, `read_file`, `edit_file`, `write_file`).
   - Ejecutor de terminal (`run_command`) con cola de aprobación vía WebSocket.
   - Preprocesador multimodal (redimensionado de imágenes + extracción de frames con `ffmpeg`).
3. Verificar con tests automatizados y una sesión CLI/API end-to-end que el agente lee un proyecto real, propone un *diff*, ejecuta tests y analiza una captura de error.

### Fase 2 — Frontend Ligero + Diffs + Multimodal
1. Crear `frontend/` con React + Vite + TypeScript.
2. Implementar flujo completo en UI:
   - Selector de carpeta de proyecto y árbol de archivos.
   - Chat en *streaming* con bloques colapsables de pensamiento y *tool calls*.
   - Pegado (`Ctrl+V`) y arrastre de imágenes/vídeos.
   - Visor de *diffs* y diálogo de aprobación de comandos.
   - Selector de `reasoning_effort` y barra de telemetría VRAM/RAM/`tok/s`.
3. Medir consumo total de RAM de todo el conjunto funcionando simultáneamente durante una sesión de 15–20 minutos.

### Fase 3 — Endurecimiento y Ergonomía
1. Checkpoints Git automáticos antes de modificaciones y botón de reversión.
2. Conmutador de terminal **PowerShell / WSL2** por proyecto.
3. Compactación automática de contexto al superar el umbral configurado.
4. *(Opcional)* Integración de cliente MCP y empaquetado ligero en Tauri si se prefiere ventana de escritorio dedicada.

---

## 7. Criterios de Aceptación, Riesgos y Mitigaciones

### 7.1 Criterios mínimos de aceptación (Checkpoints)
- [ ] **VRAM estable ≤ 14.5 GB** durante inferencia multimodal con `-c 32768` y pantalla 4K activa (sin errores `CUDA out of memory`).
- [ ] **RAM libre del sistema ≥ 4.0 GB** con `llama-server`, backend, frontend y navegador abiertos.
- [ ] **Velocidad de generación ≥ 15–20 tok/s** sostenidos en `UD-IQ3_XXS` o `UD-IQ4_XS` con MTP activo.
- [ ] **Fiabilidad de *tool calling*:** ≥ 95 % de llamadas a herramientas válidas al primer intento sobre 20 tareas de lectura/edición en un proyecto real.
- [ ] **Visión operativa:** el agente identifica texto, errores de consola y elementos de UI en capturas de pantalla redimensionadas y secuencias de fotogramas.

### 7.2 Riesgos técnicos en Windows y su mitigación

| Riesgo | Impacto | Mitigación concreta |
| :--- | :--- | :--- |
| **Pico de VRAM al enviar capturas 4K sin escalar** | OOM en el Vision Transformer o caída de velocidad. | Redimensionado obligatorio en el backend a máx. 1280–1600 px antes de codificar en base64. |
| **Desborde de VRAM con `UD-IQ4_XS` o `-c 65536`** | Error CUDA al arrancar o al crecer el contexto. | Usar `UD-IQ3_XXS` como perfil base de alta velocidad, o ajustar `-ncmoe` / `-ot` para descargar más expertos MoE a los 32 GB de RAM. |
| **Fricción de comandos PowerShell generados por el LLM** | Errores en tuberías Unix (`&&`, `grep`, `cat`, rutas). | Habilitar opción de ejecutar `run_command` dentro de **WSL2** (conservando `llama-server` en Windows CUDA) y especificar el shell activo en el *system prompt*. |
| **Competencia por RAM (32 GB) con navegadores pesados** | *Swapping* a disco y caída fuerte de `tok/s` al usar *offload*. | Frontend mínimo en Vite/React (o Tauri), cerrar pestañas innecesarias y mantener `UD-IQ3_XXS` como perfil por defecto. |
| **Variaciones de CLI entre builds de `llama.cpp`** | Fallo de arranque de `llama-server` por nombre de flag. | Inspeccionar `llama-server.exe --help` en Fase 0 y encapsular la detección de flags en el script lanzador del backend. |

---

## 8. Nota de Arranque Rápido para Antigravity en Windows

> **Instrucción operativa al abrir este documento en Windows:**  
> 1. **No empieces escribiendo la interfaz gráfica.** Ejecuta primero una auditoría rápida del entorno local (GPU/CUDA con `nvidia-smi`, Python, Node, Git, `ripgrep`, `ffmpeg`, WSL2 y carpeta destino de modelos en el SSD NVMe).  
> 2. **Completa la Fase 0 al 100 %:** instala/compila `llama.cpp` CUDA para Blackwell, descarga `UD-IQ3_XXS` + `mmproj-F16.gguf`, levanta `llama-server` con `-np 1` y valida con un *smoke test* automatizado la VRAM/RAM real, `tok/s` con MTP, *tool calling* JSON y lectura de una imagen.  
> 3. Solo cuando la Fase 0 cumpla los **Criterios de Aceptación (Sección 7.1)**, decide junto al usuario entre `UD-IQ3_XXS` o `UD-IQ4_XS` como perfil por defecto y procede con la **Fase 1 (Backend FastAPI)** y la **Fase 2 (Frontend ligero)**.
