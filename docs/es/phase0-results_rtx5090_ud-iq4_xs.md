# Resultados Fase 0 — Qwen4-35B-A3B (`UD-IQ4_XS`) en RTX 5090

- **Perfil calibrado:** `--n-cpu-moe 0` · `-c 32768` · `-np 1` · `--lazy-mode on` · `-ot per_layer_token_embd=CPU`
- **Baseline escritorio antes de cargar modelo:** VRAM usada `1196 MiB` / `32607 MiB` (`30992 MiB` libres) · RAM libre `108.48 GB` / `127.71 GB`

## 1. Criterios de Aceptacion (Seccion 7.1 del Informe)

| Criterio | Objetivo | Resultado medido | Estado |
| :--- | :--- | :--- | :---: |
| **VRAM estable bajo carga (`-c 32768` + multimodal)** | ≤ 30.4 GB (de ~31.8 GB) | Carga: `22.75 GB` · Pico vision: `23.14 GB` | PASS |
| **RAM libre del sistema** | ≥ 4.0 GB | Minima libre: `86.66 GB` | PASS |
| **Velocidad de generacion (MTP ON)** | ≥ 15–20 tok/s | `210.62 tok/s` (prefill `4031.11 tok/s`) | PASS |
| **Tool calling: llamada valida (`--jinja`, JSON + esquema)** | ≥ 95 % (≥ 19/20) | `20/20 (100.0 %)` | PASS |
| **Tool calling: herramienta esperada al primer intento** | ≥ 95 % (≥ 19/20) | `15/20 (75.0 %)` | FAIL |
| **Vision multimodal (4K → 1280 px)** | Lectura exacta UI + traceback | `True` (`{'file_path': True, 'line_142': True, 'value_error': True, 'button_retry_sync': True}`) | PASS |

## 2. Comparativa MTP ON vs MTP OFF (`-c 32768`)

| Modo | Prompt tok/s | Generacion tok/s | Tiempo (s) |
| :--- | :---: | :---: | :---: |
| **MTP ON (`draft-mtp`, max 3)** | `4031.11` | `210.62` | `2.81` |
| **MTP OFF** | `4632.96` | `189.22` | `2.94` |

## 3. Control de `reasoning_effort`

| Modo | Tiempo (s) | Tokens salida | `reasoning_content` (chars) | `content` (chars) | Tag `<think>` en content |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `off_enable_thinking_false` | `0.92` | `169` | `0` | `449` | `False` |
| `low_effort` | `1.25` | `241` | `370` | `310` | `False` |
| `high_effort` | `1.06` | `197` | `287` | `283` | `False` |

## 4. Escalado de Contexto (`-c 65536`)

- **Resultado:** `True` · `prompt_tokens=10585` · `prompt_tps=6156.21`
- **VRAM usada:** `24523 MiB` · **RAM libre:** `88.27 GB`
