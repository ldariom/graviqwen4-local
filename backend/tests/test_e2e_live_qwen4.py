"""Live E2E test with llama-server (active Qwen4-35B-A3B profile, MTP off) and the FastAPI backend."""

from __future__ import annotations

import asyncio
import functools
import io
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont

from app.config import Settings, resolve_profile_path
from app.main import create_app
from app.tools import execute_powershell_command


pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_QWEN4") != "1",
    reason="Set RUN_LIVE_QWEN4=1 to validate real inference with llama-server.",
)

ROOT_DIR = Path(__file__).resolve().parents[2]
LIVE_PORT = 8089


def start_live_llama_server(profile: dict) -> tuple[subprocess.Popen[bytes], object]:
    logs_dir = ROOT_DIR / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = (logs_dir / "phase1_e2e_llama.log").open("wb")
    cmd = [
        profile["llama_server_exe"],
        "-m",
        profile["model_path"],
        "--mmproj",
        profile["mmproj_path"],
        "-c",
        str(profile.get("ctx_size", 32768)),
        "-np",
        "1",
        "-ngl",
        str(profile.get("n_gpu_layers", 99)),
        "--n-cpu-moe",
        str(profile.get("n_cpu_moe", 28)),
        "--load-mode",
        profile.get("load_mode", "mmap"),
        "--lazy-mode",
        profile.get("lazy_mode", "on"),
        "-ot",
        profile.get("override_tensor", "per_layer_token_embd=CPU"),
        "--flash-attn",
        profile.get("flash_attn", "on"),
        "--jinja",
        "--reasoning-format",
        profile.get("reasoning_format", "deepseek"),
        "--host",
        "127.0.0.1",
        "--port",
        str(LIVE_PORT),
    ]
    proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 180.0
    with httpx.Client(timeout=5.0) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                log_file.close()
                raise RuntimeError(f"llama-server exited with code {proc.returncode}")
            try:
                if client.get(f"http://127.0.0.1:{LIVE_PORT}/health").status_code == 200:
                    return proc, log_file
            except httpx.HTTPError:
                pass
            time.sleep(1.0)
    proc.terminate()
    proc.wait(timeout=8)
    log_file.close()
    raise TimeoutError("Timed out waiting for /health in llama-server E2E")


def make_4k_traceback_png() -> bytes:
    img = Image.new("RGB", (3840, 2160), (20, 24, 30))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 56)
    except OSError:
        font = ImageFont.load_default()
    lines = [
        'Traceback (most recent call last):',
        '  File "src/payments.py", line 87, in charge_card',
        '    raise RuntimeError("Gateway timeout 504")',
        'RuntimeError: Gateway timeout 504',
    ]
    y = 300
    for ln in lines:
        draw.text((160, y), ln, fill=(255, 120, 120), font=font)
        y += 130
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def test_live_qwen4_agent_fixes_bug_runs_pytest_and_reads_4k_image(tmp_path: Path) -> None:
    # The agent runs `python -m pytest` in the user environment, not the backend .venv.
    code, _out, _err = execute_powershell_command(tmp_path, ".", "python -m pytest --version", timeout_s=30)
    if code != 0:
        pytest.skip("The PATH Python lacks pytest (python -m pip install pytest), so the agent cannot validate its fix.")

    profile = json.loads(resolve_profile_path().read_text(encoding="utf-8"))
    proc, log_file = start_live_llama_server(profile)
    try:
        ws = tmp_path / "mini_repo"
        ws.mkdir()
        (ws / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
        (ws / "test_calc.py").write_text(
            "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
            encoding="utf-8",
        )

        cfg = Settings(
            repo_root=tmp_path,
            llama_base_url=f"http://127.0.0.1:{LIVE_PORT}",
            db_path=tmp_path / "e2e.sqlite",
            uploads_dir=tmp_path / "uploads",
            ctx_size=int(profile.get("ctx_size", 32768)),
            compaction_threshold=0.75,
            max_iterations=12,
            default_image_max_px=1280,
            default_video_max_frames=8,
            command_timeout_s=60,
            profile=profile,
        )
        app = create_app(settings=cfg)
        # No one approves manually here: a command outside the allowlist should fail in seconds, not after 10 minutes.
        approvals = app.state.approvals
        approvals.wait_for_command = functools.partial(approvals.wait_for_command, timeout_s=15.0)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=240.0) as client:
            proj = (await client.post("/api/projects", json={"root_path": str(ws)})).json()
            sess = (await client.post(f"/api/projects/{proj['id']}/sessions", json={"title": "e2e"})).json()

            # Turn 1: fix calc.py and validate with pytest
            turn1 = await client.post(
                f"/api/sessions/{sess['id']}/messages",
                json={
                    "content": (
                        "Inspect the project and find the bug in `calc.py` so that `test_calc.py` passes; "
                        "fix `calc.py` with `edit_file` and run `python -m pytest` with `run_command` to confirm it passes."
                    ),
                    "mode": "execute",
                    "reasoning_effort": "low",
                    "diff_policy": "auto",
                    "auto_approve_readonly_cmds": True,
                },
            )
            assert turn1.status_code == 200, turn1.text
            fixed_code = (ws / "calc.py").read_text(encoding="utf-8")
            assert "a + b" in fixed_code, f"calc.py no fue corregido: {fixed_code}"

            # Verify that python -m pytest actually passed in the session
            detail = (await client.get(f"/api/sessions/{sess['id']}")).json()
            assert any(
                c["exit_code"] == 0 and "pytest" in c["command"]
                for c in detail["command_approvals"]
            )

            # Turn 2: upload a 4K screenshot and verify multimodal reading through the backend
            png_bytes = make_4k_traceback_png()
            upload = await client.post(
                "/api/uploads/media",
                data={"project_id": proj["id"], "keep_original": "false"},
                files={"file": ("error_4k.png", png_bytes, "image/png")},
            )
            assert upload.status_code == 200, upload.text
            att = upload.json()
            assert att["metadata"]["width"] == 1280

            turn2 = await client.post(
                f"/api/sessions/{sess['id']}/messages",
                json={
                    "content": "Read the attached screenshot and identify the exact file, line, and error.",
                    "mode": "execute",
                    "reasoning_effort": "low",
                    "attachments": [att["id"]],
                },
            )
            assert turn2.status_code == 200, turn2.text
            ans = (turn2.json()["message"]["content"] or "").lower()
            assert "payments.py" in ans
            assert "87" in ans
            assert "gateway timeout 504" in ans
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        log_file.close()
        await asyncio.sleep(1.0)
