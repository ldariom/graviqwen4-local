# Technical architecture and feasibility

This document is the current English overview of the Windows-local GraviQwen 4 architecture. The [original Spanish feasibility report](../es/technical-report.md) records the initial proposal in greater detail; some estimates and proposed flags in that report predate the measured Phase 0 results. Use the actual launch scripts, profile, and benchmark reports for current settings.

## Scope and hardware

The system runs one active agent (`-np 1`) against one local project at a time. It supports text, images, and short videos; file search and editing; reviewable diffs; terminal approvals; reasoning-effort selection; and local SQLite persistence. The original reference machine was Windows 11 Pro, an RTX 5070 Ti (16 GB VRAM), Intel Core i7-14700KF, 32 GB RAM, and NVMe storage. A separate RTX 5090 (32 GB VRAM) profile has also been measured.

The Qwen4-35B-A3B checkpoint combines a mixture-of-experts backbone, per-layer n-gram embeddings (PLE), and a multi-token-prediction head (MTP). PLE can stay outside VRAM, and MoE experts can be offloaded to system RAM. The vision projector is `mmproj-F16.gguf`. This layout makes a GPU/RAM hybrid viable on a 16 GB card, though available system RAM remains a constraint.

## Architecture

```text
Browser UI (React + Vite + TypeScript)
  | REST and WebSocket
FastAPI backend (workspace confinement, agent loop, tools, SQLite)
  | OpenAI-compatible local API
llama-server (CUDA, Qwen4 GGUF + mmproj)
```

The browser UI avoids the memory overhead of a desktop shell. The backend confines project file operations to the resolved project root, stores sessions and proposed/applied diffs in SQLite, and streams agent events to the UI. The agent's tool catalog covers listing, glob search, ripgrep, bounded reading, exact replacement, file creation, PowerShell execution, and Markdown artifacts. Plan mode limits tools to read-only work and artifacts; Execute mode permits controlled mutations.

The agent loop keeps stable system and tool prefixes for `llama-server` prefix caching. It separates reasoning, assistant output, and tool calls; compacts long conversation history; and persists a final assistant summary when iteration or duplicate-call limits end a turn. Commands and diffs can require human review. See the [English README](README.md) for user-facing operation.

## Inference profile

The reference 16 GB profile uses `UD-IQ3_XXS`, `--n-cpu-moe 28`, 32,768 context tokens, and MTP off. The RTX 5090 profile uses `UD-IQ4_XS`, keeps the core on GPU, and benefits from MTP on. The tracked [reference profile](../../config/llama_profile.json) and machine-specific local override are the source of truth; launch with [start_llama.ps1](../../scripts/start_llama.ps1). Avoid assuming that a 2-bit quantization preserves strict JSON tool calling or exact code replacements.

On the reference machine, MTP off measured 63.51 generation tok/s and 579.16 prefill tok/s; minimum free system RAM fell to 0.72 GB under the tested 32K multimodal workload. The initial expected-tool reliability criterion was not met (16/20). On the RTX 5090, MTP on measured 210.62 generation tok/s; 20/20 calls were schema-valid, but the expected tool was selected first only 15/20 times. These are measurements, not general guarantees. Read the [5070 Ti report](../../benchmarks/phase0_results.md) and [5090 report](../../benchmarks/phase0_results_rtx5090_ud-iq4_xs.md) alongside the raw JSON evidence.

## Multimodal path

Images are sent to the local chat API as image content. Screenshots are resized before inference, with an original-resolution option for small text. Short videos are processed locally with `ffmpeg` into timestamped frames. Keeping a bounded frame count controls visual-token usage and VRAM spikes.

## Risks and verification

- **System RAM pressure:** CPU-offloaded experts and OS caches can leave little memory for other workloads. Check live telemetry before increasing context or quantization size.
- **Tool-call choice:** Valid JSON does not imply the first chosen tool matches the task. Review tool actions and test against real projects.
- **Windows subprocess behavior:** The backend uses thread-wrapped synchronous PowerShell execution to avoid the Windows SelectorEventLoop limitation observed under `uvicorn --reload`.
- **Approval and recovery:** The backend persists pending actions and supports decisions after a reconnect or restart; the UI also reconnects WebSocket sessions.
- **Local access:** The model API is bound to `127.0.0.1`; file tools validate paths against the active project root. Human review remains essential for edits and commands.

Run the backend tests and frontend type-check/build commands in the [verification section](README.md#verify). The live Qwen4 end-to-end test needs the model files and a working local CUDA build.
