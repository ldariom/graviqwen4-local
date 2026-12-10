# Phase 0 results — Qwen4-35B-A3B (`UD-IQ4_XS`) on RTX 5090

- **Calibrated profile:** `--n-cpu-moe 0` · `-c 32768` · `-np 1` · `--lazy-mode on` · `-ot per_layer_token_embd=CPU`
- **Desktop baseline before loading the model:** VRAM used `1196 MiB` / `32607 MiB` (`30992 MiB` free) · Free RAM `108.48 GB` / `127.71 GB`

## 1. Acceptance criteria

| Criterion | Target | Measured result | Status |
| :--- | :--- | :--- | :---: |
| **Stable VRAM under load (`-c 32768` + multimodal)** | ≤ 30.4 GB (of ~31.8 GB) | Loaded: `22.75 GB` · Vision peak: `23.14 GB` | PASS |
| **Free RAM in the system** | ≥ 4.0 GB | Minimum free: `86.66 GB` | PASS |
| **Generation speed (MTP ON)** | ≥ 15–20 tok/s | `210.62 tok/s` (prefill `4031.11 tok/s`) | PASS |
| **Tool calling: valid call (`--jinja`, JSON + esquema)** | ≥ 95 % (≥ 19/20) | `20/20 (100.0 %)` | PASS |
| **Tool calling: expected tool on first attempt** | ≥ 95 % (≥ 19/20) | `15/20 (75.0 %)` | FAIL |
| **Multimodal vision (4K → 1280 px)** | Accurate reading of UI and traceback | `True` (`{'file_path': True, 'line_142': True, 'value_error': True, 'button_retry_sync': True}`) | PASS |

## 2. MTP on versus off (`-c 32768`)

| Mode | Prompt tok/s | Generation tok/s | Time (s) |
| :--- | :---: | :---: | :---: |
| **MTP ON (`draft-mtp`, max 3)** | `4031.11` | `210.62` | `2.81` |
| **MTP OFF** | `4632.96` | `189.22` | `2.94` |

## 3. Control of `reasoning_effort`

| Mode | Time (s) | Output tokens | `reasoning_content` (chars) | `content` (chars) | `<think>` tag in content |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `off_enable_thinking_false` | `0.92` | `169` | `0` | `449` | `False` |
| `low_effort` | `1.25` | `241` | `370` | `310` | `False` |
| `high_effort` | `1.06` | `197` | `287` | `283` | `False` |

## 4. Context scaling (`-c 65536`)

- **Result:** `True` · `prompt_tokens=10585` · `prompt_tps=6156.21`
- **VRAM used:** `24523 MiB` · **Free RAM:** `88.27 GB`
