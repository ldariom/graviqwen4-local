"""Calibrate the optimal --n-cpu-moe value for Qwen4-35B-A3B using available local GPU VRAM.

Originally calibrated on RTX 5070 Ti (16 GB VRAM) with UD-IQ3_XXS; supports other quantizations
y tarjetas mediante --variant, --ctx-size y --profile-out.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import psutil

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
LOGS_DIR = ROOT_DIR / "logs"

LLAMA_SERVER_EXE = Path(r"C:\tools\llama.cpp\llama-server.exe")
MODELS_DIR = Path(r"C:\models\qwen4")
DEFAULT_VARIANT = "UD-IQ3_XXS"
MMPROJ_PATH = MODELS_DIR / "mmproj-F16.gguf"

HOST = "127.0.0.1"
PORT = 8080
CTX_SIZE = 32768
PREFERRED_FREE_VRAM_MIB = 1400
MIN_FREE_VRAM_MIB = 1200
MIN_FREE_RAM_GB = 4.0
# Estimated reserve for KV cache, MTP head, and CUDA buffers when deciding whether to test the full core on GPU.
FULL_GPU_OVERHEAD_MIB = 4096


def model_path_for(variant: str) -> Path:
    """Path to the first GGUF shard of a quantization downloaded with download_models.py."""
    return MODELS_DIR / variant / f"Qwen4-35B-A3B-{variant}-00001-of-00002.gguf"


def may_fit_fully_on_gpu(model_path: Path, free_vram_mib: int) -> bool:
    """Estimate whether the model core (shard 1; the PLE table in shard 2 stays on CPU) fits in free VRAM."""
    mib = 1024**2
    needed_mib = (
        (model_path.stat().st_size + MMPROJ_PATH.stat().st_size) / mib
        + FULL_GPU_OVERHEAD_MIB
        + PREFERRED_FREE_VRAM_MIB
    )
    return free_vram_mib >= needed_mib


def query_gpu_memory() -> dict[str, int]:
    """Query nvidia-smi and return memory.used, memory.free, and memory.total in MiB."""
    out = subprocess.check_output(
        [
            "nvidia-smi",
            "--query-gpu=memory.used,memory.free,memory.total",
            "--format=csv,noheader,nounits",
        ],
        text=True,
        timeout=10,
    ).strip()
    first_line = out.splitlines()[0]
    used, free, total = [int(x.strip()) for x in first_line.split(",")]
    return {"used_mib": used, "free_mib": free, "total_mib": total}


def query_system_ram() -> dict[str, float]:
    """Return total, used, and available RAM in GB."""
    vm = psutil.virtual_memory()
    gb = 1024**3
    return {
        "total_gb": round(vm.total / gb, 2),
        "used_gb": round(vm.used / gb, 2),
        "available_gb": round(vm.available / gb, 2),
    }


def build_llama_cmd(model_path: Path, n_cpu_moe: int, ctx_size: int = CTX_SIZE, mtp: bool = True) -> list[str]:
    """Build the verified command line for llama-server.exe b12977."""
    cmd = [
        str(LLAMA_SERVER_EXE),
        "-m",
        str(model_path),
        "--mmproj",
        str(MMPROJ_PATH),
        "-c",
        str(ctx_size),
        "-np",
        "1",
        "-ngl",
        "99",
        "--n-cpu-moe",
        str(n_cpu_moe),
        "--load-mode",
        "mmap",
        "--lazy-mode",
        "on",
        "-ot",
        "per_layer_token_embd=CPU",
        "--flash-attn",
        "on",
        "--jinja",
        "--reasoning-format",
        "deepseek",
        "--metrics",
        "--host",
        HOST,
        "--port",
        str(PORT),
    ]
    if mtp:
        cmd.extend(["--spec-type", "draft-mtp", "--spec-draft-n-max", "3"])
    return cmd


def stop_process(proc: subprocess.Popen[bytes] | None) -> None:
    """Cleanly stop any llama-server process started by the script."""
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def test_candidate(model_path: Path, n_cpu_moe: int, ctx_size: int = CTX_SIZE) -> dict[str, object]:
    """Start llama-server with a given --n-cpu-moe value and measure memory and speed."""
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / f"calibrate_ncmoe_{n_cpu_moe}.log"
    cmd = build_llama_cmd(model_path, n_cpu_moe=n_cpu_moe, ctx_size=ctx_size)
    url_base = f"http://{HOST}:{PORT}"

    print(f"\n[TEST] Testing --n-cpu-moe {n_cpu_moe}...", flush=True)
    proc: subprocess.Popen[bytes] | None = None
    peak_vram_used = 0
    min_vram_free = 999999
    min_ram_avail = 999.0

    with log_path.open("wb") as log_file:
        try:
            proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 180.0
            healthy = False

            with httpx.Client(timeout=10.0) as client:
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        return {
                            "n_cpu_moe": n_cpu_moe,
                            "ok": False,
                            "error": f"llama-server exited prematurely with code {proc.returncode}",
                            "log": str(log_path),
                        }
                    gpu = query_gpu_memory()
                    ram = query_system_ram()
                    peak_vram_used = max(peak_vram_used, gpu["used_mib"])
                    min_vram_free = min(min_vram_free, gpu["free_mib"])
                    min_ram_avail = min(min_ram_avail, ram["available_gb"])

                    try:
                        resp = client.get(f"{url_base}/health")
                        if resp.status_code == 200:
                            healthy = True
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(1.0)

                if not healthy:
                    return {
                        "n_cpu_moe": n_cpu_moe,
                        "ok": False,
                        "error": "Timed out waiting for /health (180s)",
                        "log": str(log_path),
                    }

                # Lightweight request to allocate CUDA buffers and KV cache
                t0 = time.monotonic()
                comp_resp = client.post(
                    f"{url_base}/v1/chat/completions",
                    json={
                        "model": "qwen4",
                        "messages": [
                            {
                                "role": "user",
                                "content": "Respond with exactly a four-line Python function that adds two numbers.",
                            }
                        ],
                        "max_tokens": 64,
                        "temperature": 0.1,
                        "chat_template_kwargs": {"enable_thinking": False},
                    },
                    timeout=120.0,
                )
                elapsed = time.monotonic() - t0
                gpu = query_gpu_memory()
                ram = query_system_ram()
                peak_vram_used = max(peak_vram_used, gpu["used_mib"])
                min_vram_free = min(min_vram_free, gpu["free_mib"])
                min_ram_avail = min(min_ram_avail, ram["available_gb"])

                if comp_resp.status_code != 200:
                    return {
                        "n_cpu_moe": n_cpu_moe,
                        "ok": False,
                        "error": f"HTTP {comp_resp.status_code}: {comp_resp.text[:300]}",
                        "log": str(log_path),
                    }

                data = comp_resp.json()
                timings = data.get("timings", {})
                pred_tps = timings.get("predicted_per_second")
                prompt_tps = timings.get("prompt_per_second")
                if pred_tps is None:
                    comp_tokens = data.get("usage", {}).get("completion_tokens", 0)
                    pred_tps = round(comp_tokens / max(elapsed, 0.01), 2)

                return {
                    "n_cpu_moe": n_cpu_moe,
                    "ok": True,
                    "peak_vram_used_mib": peak_vram_used,
                    "min_vram_free_mib": min_vram_free,
                    "min_ram_avail_gb": round(min_ram_avail, 2),
                    "prompt_tps": round(float(prompt_tps), 2) if prompt_tps else None,
                    "gen_tps": round(float(pred_tps), 2) if pred_tps else None,
                    "log": str(log_path),
                }
        finally:
            stop_process(proc)
            time.sleep(2.0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--variant",
        default=DEFAULT_VARIANT,
        help=f"Quantization folder inside {MODELS_DIR} (default {DEFAULT_VARIANT}).",
    )
    parser.add_argument("--ctx-size", type=int, default=CTX_SIZE, help=f"Context window to calibrate (default {CTX_SIZE}).")
    parser.add_argument(
        "--profile-out",
        type=Path,
        default=CONFIG_DIR / "llama_profile.json",
        help="Path to the resulting JSON profile (default config/llama_profile.json).",
    )
    args = parser.parse_args()
    model_path = model_path_for(args.variant)
    ctx_size: int = args.ctx_size

    if not LLAMA_SERVER_EXE.exists():
        print(f"ERROR: Does not exist: {LLAMA_SERVER_EXE}", file=sys.stderr)
        return 1
    if not model_path.exists() or not MMPROJ_PATH.exists():
        print(f"ERROR: Missing GGUF files ({model_path}) o mmproj ({MMPROJ_PATH}).", file=sys.stderr)
        return 1

    baseline_gpu = query_gpu_memory()
    baseline_ram = query_system_ram()
    print(f"Model: {model_path} (ctx={ctx_size})")
    print(f"Baseline GPU: {baseline_gpu}")
    print(f"Baseline RAM: {baseline_ram}")

    results: list[dict[str, object]] = []

    def run_candidate(cand: int) -> dict[str, object]:
        res = test_candidate(model_path, cand, ctx_size)
        results.append(res)
        print("Result:", res)
        return res

    def has_vram_margin(res: dict[str, object], threshold_mib: int) -> bool:
        return bool(res["ok"]) and int(res["min_vram_free_mib"]) >= threshold_mib

    if may_fit_fully_on_gpu(model_path, baseline_gpu["free_mib"]):
        # With ample VRAM, start with the whole core on GPU (0) and move MoE layers to CPU only if necessary.
        for cand in [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40]:
            if has_vram_margin(run_candidate(cand), PREFERRED_FREE_VRAM_MIB):
                break
    # Start at 24 (safe upper-midpoint). If it fails, increase toward 28..40; if it passes, decrease toward 0.
    elif has_vram_margin(run_candidate(24), MIN_FREE_VRAM_MIB):
        for cand in [20, 16, 14, 12, 10, 8, 6, 4, 2, 0]:
            if not has_vram_margin(run_candidate(cand), MIN_FREE_VRAM_MIB):
                break
    else:
        for cand in [28, 32, 36, 40]:
            if has_vram_margin(run_candidate(cand), PREFERRED_FREE_VRAM_MIB):
                break

    valid = [
        r
        for r in results
        if r.get("ok")
        and int(r["min_vram_free_mib"]) >= MIN_FREE_VRAM_MIB
        and float(r["min_ram_avail_gb"]) >= MIN_FREE_RAM_GB
    ]

    if not valid:
        print("ERROR: No candidate met the VRAM/RAM thresholds.", file=sys.stderr)
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        (CONFIG_DIR / "calibration_attempts.json").write_text(
            json.dumps({"baseline_gpu": baseline_gpu, "baseline_ram": baseline_ram, "results": results}, indent=2),
            encoding="utf-8",
        )
        return 2

    preferred = [r for r in valid if int(r["min_vram_free_mib"]) >= PREFERRED_FREE_VRAM_MIB]
    pool = preferred if preferred else valid
    chosen = min(pool, key=lambda r: int(r["n_cpu_moe"]))

    profile = {
        "llama_server_exe": str(LLAMA_SERVER_EXE),
        "model_path": str(model_path),
        "mmproj_path": str(MMPROJ_PATH),
        "host": HOST,
        "port": PORT,
        "ctx_size": ctx_size,
        "parallel": 1,
        "n_gpu_layers": 99,
        "n_cpu_moe": int(chosen["n_cpu_moe"]),
        "load_mode": "mmap",
        "lazy_mode": "on",
        "override_tensor": "per_layer_token_embd=CPU",
        "flash_attn": "on",
        "mtp_enabled": True,
        "spec_type": "draft-mtp",
        "spec_draft_n_max": 3,
        "reasoning_format": "deepseek",
        "jinja": True,
        "baseline_gpu": baseline_gpu,
        "baseline_ram": baseline_ram,
        "calibration_selected": chosen,
        "calibration_all": results,
    }

    out_path: Path = args.profile_out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(profile, indent=2), encoding="utf-8")
    print(f"\nPerfil calibrado guardado en: {out_path}")
    print(f"Seleccionado --n-cpu-moe {chosen['n_cpu_moe']} (free VRAM min: {chosen['min_vram_free_mib']} MiB, gen: {chosen['gen_tps']} tok/s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
