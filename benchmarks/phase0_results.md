# Phase 0 results — Qwen4-35B-A3B (`UD-IQ3_XXS`) on RTX 5070 Ti

- **Calibrated profile:** `--n-cpu-moe 28` · `-c 32768` · `-np 1` · `--lazy-mode on` · `-ot per_layer_token_embd=CPU`
- **Desktop baseline before loading the model:** VRAM used `3645 MiB` / `16303 MiB` (`12351 MiB` free) · Free RAM `18.86 GB` / `31.76 GB`

## 1. Acceptance criteria

| Criterion | Target | Measured result | Status |
| :--- | :--- | :--- | :---: |
| **Stable VRAM under load (`-c 32768` + multimodal)** | ≤ 14.5 GB (of ~15.9 GB) | Loaded: `13.22 GB` · Vision peak: `13.28 GB` | PASS |
| **Free RAM in the system** | ≥ 4.0 GB | Minimum free: `0.72 GB` | FAIL |
| **Generation speed (MTP ON)** | ≥ 15–20 tok/s | `58.86 tok/s` (prefill `568.0 tok/s`) | PASS |
| **Tool-call reliability (`--jinja`)** | ≥ 95 % (≥ 19/20) | `16/20 (80.0 %)` | FAIL |
| **Multimodal vision (4K → 1280 px)** | Accurate reading of UI and traceback | `True` (`{'file_path': True, 'line_142': True, 'value_error': True, 'button_retry_sync': True}`) | PASS |

## 2. MTP on versus off (`-c 32768`)

| Mode | Prompt tok/s | Generation tok/s | Time (s) |
| :--- | :---: | :---: | :---: |
| **MTP ON (`draft-mtp`, max 3)** | `568.0` | `58.86` | `12.88` |
| **MTP OFF** | `579.16` | `63.51` | `12.26` |

## 3. Control of `reasoning_effort`

| Mode | Time (s) | Output tokens | `reasoning_content` (chars) | `content` (chars) | `<think>` tag in content |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `off_enable_thinking_false` | `3.0` | `138` | `0` | `399` | `False` |
| `low_effort` | `4.08` | `215` | `200` | `368` | `False` |
| `high_effort` | `4.28` | `236` | `404` | `220` | `False` |

## 4. Context scaling (`-c 65536`)

- **Result:** `True` · `prompt_tokens=10585` · `prompt_tps=909.28`
- **VRAM used:** `14372 MiB` · **Free RAM:** `3.19 GB`
