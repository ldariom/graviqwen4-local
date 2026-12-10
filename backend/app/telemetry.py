"""Local telemetry collection: VRAM (nvidia-smi), RAM (psutil), and llama-server health."""

from __future__ import annotations

import asyncio
import subprocess

import psutil

from .config import Settings
from .llm_client import LlamaClient
from .models import TelemetryOut


def _query_nvidia_smi() -> tuple[int | None, int | None, int | None]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.free,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        used, free, total = [int(x.strip()) for x in out.splitlines()[0].split(",")]
        return used, free, total
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None, None, None


async def collect_telemetry(settings: Settings, llama_client: LlamaClient) -> TelemetryOut:
    """Return a snapshot of hardware and inference state."""
    health, slots, gpu_mem = await asyncio.gather(
        llama_client.health(),
        llama_client.slots_status(),
        asyncio.to_thread(_query_nvidia_smi),
    )
    vm = psutil.virtual_memory()
    gb = 1024**3
    vram_used, vram_free, vram_total = gpu_mem
    model_path = settings.profile.get("model_path")
    return TelemetryOut(
        llama_server_online=bool(health["online"]),
        llama_is_processing=bool(slots.get("is_processing", False)),
        llama_base_url=settings.llama_base_url,
        vram_used_mib=vram_used,
        vram_free_mib=vram_free,
        vram_total_mib=vram_total,
        ram_used_gb=round(vm.used / gb, 2),
        ram_available_gb=round(vm.available / gb, 2),
        ram_total_gb=round(vm.total / gb, 2),
        ctx_size=settings.ctx_size,
        last_gen_tps=llama_client.last_gen_tps,
        last_prompt_tps=llama_client.last_prompt_tps,
        active_model=model_path,
        n_cpu_moe=settings.profile.get("n_cpu_moe"),
        mtp_enabled=settings.profile.get("mtp_enabled"),
    )
