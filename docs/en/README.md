# GraviQwen 4: Local Agent

![GraviQwen 4: Local Agent](../../assets/graviqwen4_banner.webp)

A multimodal, **fully local coding-agent workspace with no per-token fees**, powered by **Qwen4-35B-A3B** (`UD-IQ3_XXS` plus `mmproj-F16.gguf`) on CUDA-enabled `llama.cpp` for Windows 11. It combines a FastAPI/WebSocket backend with a lightweight React + TypeScript interface.

This repository is a [fork](https://github.com/ldariom/graviqwen4-local) of the original [0utKast/graviqwen4-local](https://github.com/0utKast/graviqwen4-local). It retains the original MIT license and copyright notice.

**Security:** this local application does not authenticate access to its API or model server. The launch scripts bind to `127.0.0.1`; do not expose their ports to a network, tunnel, or proxy without adding appropriate access controls first.

**Language:** The [Spanish README](../../README.md) at the repository root is the primary version. This is its concise English counterpart. Additional documentation is available in [English](./) and [Spanish](../es/). Historical benchmark JSON and persistent-memory journals retain their original evidence.

- [Outkast Dispatch](https://0utkast.github.io/) — project portal
- [4K walkthrough and two real tests](https://youtu.be/FlAcvQ-Yep0)
- [Bilingual news summary](https://0utkast.github.io/posts/graviqwen4-agente-local.html)
- [Demo repository](https://github.com/0utKast/oreilly-pulse-webgpu)

## Why it exists

Project-integrated coding agents reduce copy-and-paste between an editor and a chat. This local setup aims to make daily use affordable: the mixture-of-experts model activates only about 3B parameters per token, and the marginal token cost is zero after local setup. It is not a one-click substitute for developer judgment: review diffs, run real tests, and iterate.

## Interface

The top bar selects a project, shows Git branch and dirty-file count, switches between read-only **Plan** and editable **Execute** modes, and chooses **Review** or **Auto** diff handling. The left panel contains files, sessions, and saved plans. The central chat streams reasoning, tool events, images, and short videos. The right panel handles command approvals, diffs, and file previews. The bottom bar shows VRAM, RAM, tokens/s, context use, GPU activity, model profile, and WebSocket state.

See the [technical architecture report](technical-report.md) for design rationale and limitations.

## Requirements

- Windows 11 x64, Python 3.12+, `uv`, Node.js 20+, Git, and GitHub CLI (`gh`)
- NVIDIA CUDA GPU recommended; the reference profile was calibrated on an RTX 5070 Ti with 16 GB VRAM and 32 GB RAM
- `ffmpeg` only for short-video analysis; image input uses Pillow

## Install

```powershell
git clone https://github.com/ldariom/graviqwen4-local.git
Set-Location .\graviqwen4-local

uv sync --directory .\backend
Push-Location .\frontend; npm install; Pop-Location

.\scripts\setup_env.ps1
```

The setup script installs `ripgrep` with `winget` if needed, downloads CUDA-enabled `llama.cpp` b12977 and its runtime to `C:\tools\llama.cpp`, then downloads the two `UD-IQ3_XXS` model shards and `mmproj-F16.gguf` to `C:\models\qwen4` with exact-size verification.

Optional desktop shortcut:

```powershell
.\scripts\create_shortcut.ps1
```

Double-click [Launch_GraviQwen4_Local.bat](../../Launch_GraviQwen4_Local.bat) to start the LLM, backend, and frontend in three Windows Terminal tabs and open `http://127.0.0.1:5173`. Alternatively, start each service separately:

```powershell
.\scripts\start_llama.ps1
.\scripts\start_backend.ps1
.\scripts\start_frontend.ps1
```

## Model profiles

| GPU | Suggested starting point | Command |
| --- | --- | --- |
| 32 GB VRAM (RTX 5090) | `UD-IQ4_XS`, all experts on GPU, up to 131,072 context tokens, MTP on | Calibrate a local profile below |
| 16 GB VRAM (RTX 4080 / 5070 Ti / 5080) | Reference profile: `--n-cpu-moe 28`, 32,768 context tokens, MTP off | `.\scripts\start_llama.ps1` |
| 12 GB VRAM (RTX 3060 / 4070) | Offload more experts, reduce context | `.\scripts\start_llama.ps1 -NCpuMoe 34 -ContextSize 16384` |
| 8 GB or less / laptops | Smaller context or GGUF; consider a hybrid workflow | `.\scripts\start_llama.ps1 -NCpuMoe 38 -ContextSize 8192` |

On the 16 GB reference machine, MTP **off** achieved **63.51 generation tok/s** and **579.16 prefill tok/s**, compared with 58.86 generation tok/s with MTP on; it also saved about 1.2 GB each of VRAM and RAM. See the [RTX 5070 Ti results](../../benchmarks/phase0_results.md). Enable MTP explicitly with `-EnableMtp`.

The tracked [reference profile](../../config/llama_profile.json) targets the RTX 5070 Ti. A machine-specific `config/llama_profile.local.json` is ignored by Git and, if present, is used by both the launcher and backend:

```powershell
uv run --with httpx python .\scripts\download_models.py --variant UD-IQ4_XS
uv run --with httpx --with psutil python .\scripts\calibrate_vram.py --variant UD-IQ4_XS --profile-out .\config\llama_profile.local.json
uv run --with httpx --with psutil --with pillow python .\scripts\benchmark_qwen4.py --profile .\config\llama_profile.local.json --tag rtx5090_ud-iq4_xs
```

Edit `ctx_size` in the local profile to change context length. On an RTX 5090 with `UD-IQ4_XS`, the model used 22.75 GB VRAM at 32,768 context tokens and about 26.4 GB at 131,072; MTP **on** improved generation to 210.62 tok/s versus 189.22 off. Valid tool calls were 20/20, but the expected tool was chosen on the first attempt only 15/20 times. See the [RTX 5090 results](../../benchmarks/phase0_results_rtx5090_ud-iq4_xs.md).

## Verify

```powershell
uv run --directory .\backend pytest -v
Push-Location .\frontend; npx tsc --noEmit; if ($LASTEXITCODE -eq 0) { npm run build }; Pop-Location
```

The live end-to-end test starts its own `llama-server` on port 8089. It requires the GGUF files, `llama.cpp`, and `pytest` in the clean system Python environment; otherwise it is skipped:

```powershell
$env:RUN_LIVE_QWEN4 = "1"
uv run --directory .\backend pytest .\tests\test_e2e_live_qwen4.py -v -s
```

## Repository layout

```text
assets/       Banner and icon
backend/      FastAPI, agent loop, tools, SQLite, tests
benchmarks/   Phase 0 reports and raw JSON measurements
config/       Reference model profile
docs/en/      English translation and technical documentation
docs/es/      Additional Spanish documentation
frontend/     React, Vite, TypeScript interface
memory/       Historical persistent-memory records
scripts/      Setup, calibration, benchmarks, launchers
```

## License

This fork uses the same **MIT License** as the [original project](https://github.com/0utKast/graviqwen4-local). The original 0utKast copyright and license notice remain in [LICENSE](../../LICENSE).
