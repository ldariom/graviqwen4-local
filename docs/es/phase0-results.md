# Resultados Fase 0 — Qwen4-35B-A3B (`UD-IQ3_XXS`) en RTX 5070 Ti

- **Perfil calibrado:** `--n-cpu-moe 28` · `-c 32768` · `-np 1` · `--lazy-mode on` · `-ot per_layer_token_embd=CPU`
- **Baseline escritorio antes de cargar modelo:** VRAM usada `3645 MiB` / `16303 MiB` (`12351 MiB` libres) · RAM libre `18.86 GB` / `31.76 GB`

## 1. Criterios de Aceptacion (Seccion 7.1 del Informe)

| Criterio | Objetivo | Resultado medido | Estado |
| :--- | :--- | :--- | :---: |
| **VRAM estable bajo carga (`-c 32768` + multimodal)** | ≤ 14.5 GB (de ~15.9 GB) | Carga: `13.22 GB` · Pico vision: `13.28 GB` | PASS |
| **RAM libre del sistema** | ≥ 4.0 GB | Minima libre: `0.72 GB` | FAIL |
| **Velocidad de generacion (MTP ON)** | ≥ 15–20 tok/s | `58.86 tok/s` (prefill `568.0 tok/s`) | PASS |
| **Fiabilidad tool calling (`--jinja`)** | ≥ 95 % (≥ 19/20) | `16/20 (80.0 %)` | FAIL |
| **Vision multimodal (4K → 1280 px)** | Lectura exacta UI + traceback | `True` (`{'file_path': True, 'line_142': True, 'value_error': True, 'button_retry_sync': True}`) | PASS |

## 2. Comparativa MTP ON vs MTP OFF (`-c 32768`)

| Modo | Prompt tok/s | Generacion tok/s | Tiempo (s) |
| :--- | :---: | :---: | :---: |
| **MTP ON (`draft-mtp`, max 3)** | `568.0` | `58.86` | `12.88` |
| **MTP OFF** | `579.16` | `63.51` | `12.26` |

## 3. Control de `reasoning_effort`

| Modo | Tiempo (s) | Tokens salida | `reasoning_content` (chars) | `content` (chars) | Tag `<think>` en content |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `off_enable_thinking_false` | `3.0` | `138` | `0` | `399` | `False` |
| `low_effort` | `4.08` | `215` | `200` | `368` | `False` |
| `high_effort` | `4.28` | `236` | `404` | `220` | `False` |

## 4. Escalado de Contexto (`-c 65536`)

- **Resultado:** `True` · `prompt_tokens=10585` · `prompt_tps=909.28`
- **VRAM usada:** `14372 MiB` · **RAM libre:** `3.19 GB`
