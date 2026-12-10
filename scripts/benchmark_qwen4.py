"""Complete Phase 0 benchmark suite and acceptance criteria for Qwen4-35B-A3B."""

from __future__ import annotations

import argparse
import base64
import io
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import psutil
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
PROFILE_PATH = ROOT_DIR / "config" / "llama_profile.json"
BENCH_DIR = ROOT_DIR / "benchmarks"
LOGS_DIR = ROOT_DIR / "logs"

TOOLS_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List files and subdirectories at a project-relative path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path within the project, e.g. '.' or 'backend/app'."}
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_files",
            "description": "Find file paths matching a glob pattern.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Patron glob, ej. '**/*.py'."}
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_search",
            "description": "Search project code for text or a regular expression using ripgrep.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Texto o regex a buscar."},
                    "path": {"type": "string", "description": "Subfolder or file to search."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a bounded line range from a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "start_line": {"type": "integer", "description": "Linea inicial (1-based)."},
                    "end_line": {"type": "integer", "description": "Linea final (inclusiva)."},
                },
                "required": ["path", "start_line", "end_line"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact text block in a file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "target": {"type": "string", "description": "Fragmento exacto actual."},
                    "replacement": {"type": "string", "description": "Replacement fragment."},
                },
                "required": ["path", "target", "replacement"],
            },
        },
    },
]


def query_gpu_memory() -> dict[str, int]:
    out = subprocess.check_output(
        [
            "nvidia-smi",
            "--query-gpu=memory.used,memory.free,memory.total",
            "--format=csv,noheader,nounits",
        ],
        text=True,
        timeout=10,
    ).strip()
    used, free, total = [int(x.strip()) for x in out.splitlines()[0].split(",")]
    return {"used_mib": used, "free_mib": free, "total_mib": total}


def query_gpu_name() -> str:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            text=True,
            timeout=10,
        ).strip()
        return out.splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError, IndexError):
        return "GPU desconocida"


def query_system_ram() -> dict[str, float]:
    vm = psutil.virtual_memory()
    gb = 1024**3
    return {
        "total_gb": round(vm.total / gb, 2),
        "used_gb": round(vm.used / gb, 2),
        "available_gb": round(vm.available / gb, 2),
    }


def stop_process(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def start_llama(profile: dict[str, Any], ctx_size: int, mtp: bool, log_name: str) -> subprocess.Popen[bytes]:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / log_name
    cmd = [
        profile["llama_server_exe"],
        "-m",
        profile["model_path"],
        "--mmproj",
        profile["mmproj_path"],
        "-c",
        str(ctx_size),
        "-np",
        str(profile.get("parallel", 1)),
        "-ngl",
        str(profile.get("n_gpu_layers", 99)),
        "--n-cpu-moe",
        str(profile["n_cpu_moe"]),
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
        "--metrics",
        "--host",
        profile["host"],
        "--port",
        str(profile["port"]),
    ]
    if mtp:
        cmd.extend(["--spec-type", "draft-mtp", "--spec-draft-n-max", str(profile.get("spec_draft_n_max", 3))])

    log_file = log_path.open("wb")
    proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT)
    proc._bench_log_file = log_file  # type: ignore[attr-defined]
    url = f"http://{profile['host']}:{profile['port']}/health"
    deadline = time.monotonic() + 180.0
    with httpx.Client(timeout=10.0) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                log_file.close()
                raise RuntimeError(f"llama-server fallo al arrancar ({log_name}), codigo {proc.returncode}")
            try:
                r = client.get(url)
                if r.status_code == 200:
                    return proc
            except httpx.HTTPError:
                pass
            time.sleep(1.0)
    stop_process(proc)
    log_file.close()
    raise TimeoutError(f"Timed out waiting for /health in {log_name}")


def close_llama(proc: subprocess.Popen[bytes] | None) -> None:
    stop_process(proc)
    log_file = getattr(proc, "_bench_log_file", None)
    if log_file is not None:
        log_file.close()
    time.sleep(2.0)


def run_speed_test(client: httpx.Client, base_url: str, label: str) -> dict[str, Any]:
    # Build a realistic long prompt (~2000 tokens of Python code)
    code_chunk = (
        "class OrderProcessor:\n"
        "    def __init__(self, repo, notifier, tax_rate=0.21):\n"
        "        self.repo = repo\n"
        "        self.notifier = notifier\n"
        "        self.tax_rate = tax_rate\n\n"
        "    def process(self, order_id: str, items: list[dict]) -> dict:\n"
        "        subtotal = sum(i['price'] * i['qty'] for i in items)\n"
        "        total = round(subtotal * (1 + self.tax_rate), 2)\n"
        "        self.repo.save(order_id, total)\n"
        "        self.notifier.send(order_id, total)\n"
        "        return {'order_id': order_id, 'total': total}\n\n"
    )
    long_code = "\n".join(f"# Modulo {idx}\n" + code_chunk for idx in range(22))
    prompt = (
        "Analyze the following Python code block and write a detailed technical list of "
        "5 improvements to architecture, error handling, typing, and concurrency with concrete examples.\n\n"
        f"```python\n{long_code}\n```"
    )
    t0 = time.monotonic()
    resp = client.post(
        f"{base_url}/v1/chat/completions",
        json={
            "model": "qwen4",
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 420,
            "temperature": 0.2,
            "chat_template_kwargs": {"enable_thinking": False},
        },
        timeout=180.0,
    )
    elapsed = time.monotonic() - t0
    resp.raise_for_status()
    data = resp.json()
    timings = data.get("timings", {})
    usage = data.get("usage", {})
    prompt_tps = timings.get("prompt_per_second")
    gen_tps = timings.get("predicted_per_second")
    if gen_tps is None and usage.get("completion_tokens"):
        gen_tps = usage["completion_tokens"] / max(elapsed, 0.01)
    return {
        "label": label,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "elapsed_s": round(elapsed, 2),
        "prompt_tps": round(float(prompt_tps), 2) if prompt_tps else None,
        "gen_tps": round(float(gen_tps), 2) if gen_tps else None,
        "gpu_after": query_gpu_memory(),
        "ram_after": query_system_ram(),
    }


def run_reasoning_test(client: httpx.Client, base_url: str) -> list[dict[str, Any]]:
    cases = [
        {"name": "off_enable_thinking_false", "kwargs": {"enable_thinking": False}},
        {"name": "low_effort", "kwargs": {"enable_thinking": True, "reasoning_effort": "low"}},
        {"name": "high_effort", "kwargs": {"enable_thinking": True, "reasoning_effort": "high"}},
    ]
    results = []
    for c in cases:
        t0 = time.monotonic()
        resp = client.post(
            f"{base_url}/v1/chat/completions",
            json={
                "model": "qwen4",
                "messages": [
                    {
                        "role": "user",
                        "content": "A server has 3 workers and each request takes 40 ms of CPU and 60 ms of IO. What theoretical RPS can it handle synchronously? Answer briefly.",
                    }
                ],
                "max_tokens": 1024,
                "temperature": 0.2,
                "chat_template_kwargs": c["kwargs"],
            },
            timeout=120.0,
        )
        elapsed = time.monotonic() - t0
        resp.raise_for_status()
        data = resp.json()
        msg = data["choices"][0]["message"]
        content = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or ""
        has_inline_think = "<think>" in content
        results.append(
            {
                "mode": c["name"],
                "elapsed_s": round(elapsed, 2),
                "completion_tokens": data.get("usage", {}).get("completion_tokens"),
                "reasoning_chars": len(reasoning),
                "content_chars": len(content),
                "has_inline_think_tag": has_inline_think,
                "content_preview": content[:140].replace("\n", " "),
            }
        )
    return results


def validate_tool_call(tool_calls: list[dict[str, Any]], expected_names: set[str]) -> tuple[bool, bool, str]:
    """Return (expected tool, structurally valid call, detail).

    A call is valid if it names a defined tool and its arguments are JSON that matches
    the schema, even when it is not the expected tool (e.g. reading before editing).
    """
    if not tool_calls:
        return False, False, "No tool_calls returned"
    tc = tool_calls[0]
    fn = tc.get("function", {})
    name = fn.get("name")
    schema_map = {t["function"]["name"]: t["function"]["parameters"] for t in TOOLS_SCHEMA}
    if name not in schema_map:
        return False, False, f"Unknown tool: {name}"
    raw_args = fn.get("arguments", "{}")
    try:
        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
    except json.JSONDecodeError as exc:
        return False, False, f"Invalid JSON in arguments: {exc}"
    if not isinstance(args, dict):
        return False, False, "arguments is not a JSON object"

    req = schema_map[name].get("required", [])
    props = schema_map[name].get("properties", {})
    for key in req:
        if key not in args:
            return False, False, f"Missing required parameter '{key}'"
        expected_type = props[key]["type"]
        if expected_type == "string" and not isinstance(args[key], str):
            return False, False, f"Parametro '{key}' debe ser string"
        if expected_type == "integer" and not isinstance(args[key], int):
            return False, False, f"Parametro '{key}' debe ser integer"
    if name not in expected_names:
        return False, True, f"Unexpected tool: {name}({args}) (expected {expected_names})"
    return True, True, f"{name}({args})"


def run_tool_calling_suite(client: httpx.Client, base_url: str) -> dict[str, Any]:
    sys_msg = (
        "You are a software engineering agent on Windows. Always use the available tools "
        "when you need to inspect or modify the project."
    )
    single_cases: list[tuple[str, set[str]]] = [
        ("List the contents of the project root folder.", {"list_dir"}),
        ("Explore the 'backend/app' subdirectory.", {"list_dir"}),
        ("Find all Python files (*.py) in the repository.", {"find_files"}),
        ("Find all TypeScript (.tsx) files in the project.", {"find_files"}),
        ("Find where the 'verify_jwt' function appears in the code.", {"grep_search"}),
        ("Find all references to 'llama_profile.json' inside 'scripts'.", {"grep_search"}),
        ("Read lines 1 to 80 of 'backend/app/main.py'.", {"read_file"}),
        ("Show lines 120 to 160 of 'backend/app/auth.py'.", {"read_file"}),
        ("Replace 'TIMEOUT = 10' with 'TIMEOUT = 30' in 'backend/app/config.py'.", {"edit_file"}),
        ("In 'frontend/src/App.tsx', change the text 'Connect' to 'Connected'.", {"edit_file"}),
        ("Find out which folders are in 'frontend/src/components'.", {"list_dir"}),
        ("Find files with the '.json' extension throughout the project.", {"find_files"}),
        ("Find the string 'CUDA_VISIBLE_DEVICES' in the repository.", {"grep_search"}),
        ("Open lines 1 to 50 of 'README.md'.", {"read_file"}),
        ("In 'scripts/start.ps1', replace '8080' with '8081'.", {"edit_file"}),
        ("Find where the 'AgentLoop' class is defined inside 'backend'.", {"grep_search"}),
    ]

    details: list[dict[str, Any]] = []

    for idx, (prompt, expected) in enumerate(single_cases, start=1):
        resp = client.post(
            f"{base_url}/v1/chat/completions",
            json={
                "model": "qwen4",
                "messages": [{"role": "system", "content": sys_msg}, {"role": "user", "content": prompt}],
                "tools": TOOLS_SCHEMA,
                "tool_choice": "auto",
                "max_tokens": 1024,
                "temperature": 0.0,
                "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
            },
            timeout=120.0,
        )
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]
        ok, valid, info = validate_tool_call(msg.get("tool_calls", []), expected)
        details.append({"id": idx, "type": "single", "ok": ok, "valid": valid, "detail": info})

    # Two chained flows with two steps each = four additional cases (20 total)
    chained_scenarios = [
        {
            "user": "Find the error in 'backend/app/auth.py' around line 140 by reading lines 130 to 155, then fix 'if token is None:' a 'if not token:'.",
            "step1_expected": {"read_file"},
            "tool_output": "138: def verify_jwt(token: str | None):\n139:     if token is None:\n140:         raise ValueError('Invalid JWT signature')\n",
            "step2_expected": {"edit_file"},
        },
        {
            "user": "First find where 'DEFAULT_PORT' is used in 'backend', then read lines 1 to 30 of 'backend/app/settings.py'.",
            "step1_expected": {"grep_search"},
            "tool_output": "backend/app/settings.py:12: DEFAULT_PORT = 8080\n",
            "step2_expected": {"read_file"},
        },
    ]

    case_id = 17
    for scen in chained_scenarios:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": scen["user"]},
        ]
        r1 = client.post(
            f"{base_url}/v1/chat/completions",
            json={
                "model": "qwen4",
                "messages": messages,
                "tools": TOOLS_SCHEMA,
                "tool_choice": "auto",
                "max_tokens": 1024,
                "temperature": 0.0,
                "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
            },
            timeout=120.0,
        )
        r1.raise_for_status()
        msg1 = r1.json()["choices"][0]["message"]
        tcs1 = msg1.get("tool_calls", [])
        ok1, valid1, info1 = validate_tool_call(tcs1, scen["step1_expected"])
        details.append({"id": case_id, "type": "chained_1", "ok": ok1, "valid": valid1, "detail": info1})
        case_id += 1

        if tcs1:
            messages.append(msg1)
            messages.append({"role": "tool", "tool_call_id": tcs1[0]["id"], "content": scen["tool_output"]})
            r2 = client.post(
                f"{base_url}/v1/chat/completions",
                json={
                    "model": "qwen4",
                    "messages": messages,
                    "tools": TOOLS_SCHEMA,
                    "tool_choice": "auto",
                    "max_tokens": 1024,
                    "temperature": 0.0,
                    "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
                },
                timeout=120.0,
            )
            r2.raise_for_status()
            msg2 = r2.json()["choices"][0]["message"]
            ok2, valid2, info2 = validate_tool_call(msg2.get("tool_calls", []), scen["step2_expected"])
        else:
            ok2, valid2, info2 = False, False, "Step 1 did not emit a tool_call to chain"
        details.append({"id": case_id, "type": "chained_2", "ok": ok2, "valid": valid2, "detail": info2})
        case_id += 1

    total = len(details)
    passed = sum(1 for d in details if d["ok"])
    valid_passed = sum(1 for d in details if d["valid"])
    return {
        "passed": passed,
        "valid_passed": valid_passed,
        "total": total,
        "rate_pct": round((passed / total) * 100.0, 1),
        "valid_rate_pct": round((valid_passed / total) * 100.0, 1),
        "details": details,
    }


def create_synthetic_4k_screenshot(out_path: Path) -> None:
    """Generate a 4K (3840x2160) screenshot simulating an IDE, traceback, and UI button."""
    img = Image.new("RGB", (3840, 2160), (24, 26, 32))
    draw = ImageDraw.Draw(img)

    try:
        font_lg = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 54)
        font_md = ImageFont.truetype("C:/Windows/Fonts/consola.ttf", 40)
    except OSError:
        font_lg = ImageFont.load_default()
        font_md = ImageFont.load_default()

    # Top bar
    draw.rectangle([0, 0, 3840, 140], fill=(36, 40, 50))
    draw.text((80, 42), "Qwen4 Local IDE - Workspace: demo-api", fill=(230, 236, 245), font=font_lg)

    # Code/terminal panel with a clear traceback
    draw.rectangle([120, 240, 3720, 1480], fill=(16, 18, 22), outline=(80, 90, 110), width=4)
    lines = [
        "$ pytest tests/test_auth.py",
        "Traceback (most recent call last):",
        '  File "backend/app/auth.py", line 142, in verify_jwt',
        "    raise ValueError('Invalid JWT signature')",
        "ValueError: Invalid JWT signature",
        "FAILED tests/test_auth.py::test_refresh_token - 1 failed in 0.42s",
    ]
    y = 320
    for idx, line in enumerate(lines):
        color = (255, 110, 110) if "ValueError" in line or "FAILED" in line else (220, 230, 240)
        if idx == 0:
            color = (120, 230, 160)
        draw.text((180, y), line, fill=color, font=font_lg)
        y += 120

    # Orange "Retry Sync" button
    draw.rounded_rectangle([180, 1620, 760, 1800], radius=24, fill=(235, 115, 25))
    draw.text((285, 1675), "Retry Sync", fill=(255, 255, 255), font=font_lg)
    draw.text((840, 1685), "Status: Waiting for user confirmation", fill=(180, 190, 205), font=font_md)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")


def run_vision_test(client: httpx.Client, base_url: str) -> dict[str, Any]:
    img_path = BENCH_DIR / "test_4k_ui.png"
    create_synthetic_4k_screenshot(img_path)

    with Image.open(img_path) as im:
        im_resized = im.copy()
        im_resized.thumbnail((1280, 1280))
        buf = io.BytesIO()
        im_resized.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    t0 = time.monotonic()
    resp = client.post(
        f"{base_url}/v1/chat/completions",
        json={
            "model": "qwen4",
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": (
                                "Read this screenshot and answer with exactly these four facts: "
                                "1) traceback file path, 2) exact line number, "
                                "3) full exception message, 4) orange button text."
                            ),
                        },
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                    ],
                }
            ],
            "max_tokens": 512,
            "temperature": 0.1,
            "chat_template_kwargs": {"enable_thinking": True, "reasoning_effort": "low"},
        },
        timeout=120.0,
    )
    elapsed = time.monotonic() - t0
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"].get("content") or ""
    lower = content.lower()
    checks = {
        "file_path": "backend/app/auth.py" in lower,
        "line_142": "142" in lower,
        "value_error": "invalid jwt signature" in lower,
        "button_retry_sync": "retry sync" in lower,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "elapsed_s": round(elapsed, 2),
        "gpu_after": query_gpu_memory(),
        "ram_after": query_system_ram(),
        "response": content,
    }


def run_context_64k_test(profile: dict[str, Any]) -> dict[str, Any]:
    proc: subprocess.Popen[bytes] | None = None
    base_url = f"http://{profile['host']}:{profile['port']}"
    try:
        proc = start_llama(profile, ctx_size=65536, mtp=True, log_name="bench_64k.log")
        gpu_loaded = query_gpu_memory()
        ram_loaded = query_system_ram()

        filler_block = (
            "def compute_metric(values: list[float], scale: float = 1.0) -> float:\n"
            "    total = sum(v * scale for v in values)\n"
            "    return round(total / max(len(values), 1), 4)\n\n"
        )
        parts = [f"# Dummy file_{i}.py\n{filler_block}" for i in range(180)]
        parts.insert(90, '# NEEDLE_SECRET: the local deployment authorization code is "QWEN4-BLACKWELL-7742".\n')
        big_context = "\n".join(parts)

        with httpx.Client(timeout=180.0) as client:
            t0 = time.monotonic()
            resp = client.post(
                f"{base_url}/v1/chat/completions",
                json={
                    "model": "qwen4",
                    "messages": [
                        {
                            "role": "user",
                            "content": f"{big_context}\n\nQuestion: What exactly is the NEEDLE_SECRET authorization code in the preceding files?",
                        }
                    ],
                    "max_tokens": 128,
                    "temperature": 0.0,
                    "chat_template_kwargs": {"enable_thinking": False},
                },
            )
            elapsed = time.monotonic() - t0
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"].get("content") or ""
            usage = data.get("usage", {})
            timings = data.get("timings", {})
            return {
                "ok": "QWEN4-BLACKWELL-7742" in content,
                "prompt_tokens": usage.get("prompt_tokens"),
                "elapsed_s": round(elapsed, 2),
                "prompt_tps": round(float(timings.get("prompt_per_second", 0)), 2) if timings.get("prompt_per_second") else None,
                "gpu_loaded": gpu_loaded,
                "gpu_after": query_gpu_memory(),
                "ram_loaded": ram_loaded,
                "ram_after": query_system_ram(),
                "response_preview": content[:180],
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        close_llama(proc)


def write_markdown_report(report: dict[str, Any], out_md: Path) -> None:
    mtp_on = report["speed_mtp_on"]
    mtp_off = report["speed_mtp_off"]
    tools = report["tool_calling"]
    vision = report["vision"]
    ctx64 = report["context_64k"]

    vram_total = report["baseline_gpu"]["total_mib"] / 1024.0
    # A 1.4 GB free margin matches the report target of 14.5 GB on a 16 GB card.
    vram_target_gb = vram_total - 1.4
    vram_load_gb = report["after_load_32k"]["gpu"]["used_mib"] / 1024.0
    vram_peak_vision_gb = vision["gpu_after"]["used_mib"] / 1024.0
    ram_min_free = min(
        report["after_load_32k"]["ram"]["available_gb"],
        mtp_on["ram_after"]["available_gb"],
        vision["ram_after"]["available_gb"],
    )
    variant = report.get("variant", "UD-IQ3_XXS")
    gpu_name = report.get("gpu_name", "RTX 5070 Ti")

    lines = [
        f"# Phase 0 results — Qwen4-35B-A3B (`{variant}`) on {gpu_name}",
        "",
        f"- **Calibrated profile:** `--n-cpu-moe {report['profile_n_cpu_moe']}` · `-c 32768` · `-np 1` · `--lazy-mode on` · `-ot per_layer_token_embd=CPU`",
        f"- **Desktop baseline before loading the model:** VRAM used `{report['baseline_gpu']['used_mib']} MiB` / `{report['baseline_gpu']['total_mib']} MiB` (`{report['baseline_gpu']['free_mib']} MiB` free) · Free RAM `{report['baseline_ram']['available_gb']} GB` / `{report['baseline_ram']['total_gb']} GB`",
        "",
        "## 1. Acceptance criteria",
        "",
        "| Criterion | Target | Measured result | Status |",
        "| :--- | :--- | :--- | :---: |",
        f"| **Stable VRAM under load (`-c 32768` + multimodal)** | ≤ {vram_target_gb:.1f} GB (of ~{vram_total:.1f} GB) | Loaded: `{vram_load_gb:.2f} GB` · Vision peak: `{vram_peak_vision_gb:.2f} GB` | {'PASS' if vram_peak_vision_gb <= vram_target_gb else 'WARN'} |",
        f"| **Free RAM in the system** | ≥ 4.0 GB | Minimum free: `{ram_min_free:.2f} GB` | {'PASS' if ram_min_free >= 4.0 else 'FAIL'} |",
        f"| **Generation speed (MTP ON)** | ≥ 15–20 tok/s | `{mtp_on['gen_tps']} tok/s` (prefill `{mtp_on['prompt_tps']} tok/s`) | {'PASS' if (mtp_on['gen_tps'] or 0) >= 15 else 'FAIL'} |",
        f"| **Tool calling: valid call (`--jinja`, JSON + schema)** | ≥ 95 % (≥ 19/20) | `{tools['valid_passed']}/{tools['total']} ({tools['valid_rate_pct']} %)` | {'PASS' if tools['valid_rate_pct'] >= 95.0 else 'FAIL'} |",
        f"| **Tool calling: expected tool on first attempt** | ≥ 95 % (≥ 19/20) | `{tools['passed']}/{tools['total']} ({tools['rate_pct']} %)` | {'PASS' if tools['rate_pct'] >= 95.0 else 'FAIL'} |",
        f"| **Multimodal vision (4K → 1280 px)** | Accurate reading of UI and traceback | `{vision['passed']}` (`{vision['checks']}`) | {'PASS' if vision['passed'] else 'FAIL'} |",
        "",
        "## 2. MTP on versus off (`-c 32768`)",
        "",
        "| Mode | Prompt tok/s | Generation tok/s | Time (s) |",
        "| :--- | :---: | :---: | :---: |",
        f"| **MTP ON (`draft-mtp`, max 3)** | `{mtp_on['prompt_tps']}` | `{mtp_on['gen_tps']}` | `{mtp_on['elapsed_s']}` |",
        f"| **MTP OFF** | `{mtp_off['prompt_tps']}` | `{mtp_off['gen_tps']}` | `{mtp_off['elapsed_s']}` |",
        "",
        "## 3. `reasoning_effort` control",
        "",
        "| Mode | Time (s) | Output tokens | `reasoning_content` (chars) | `content` (chars) | `<think>` tag in content |",
        "| :--- | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in report["reasoning"]:
        lines.append(
            f"| `{r['mode']}` | `{r['elapsed_s']}` | `{r['completion_tokens']}` | `{r['reasoning_chars']}` | `{r['content_chars']}` | `{r['has_inline_think_tag']}` |"
        )

    lines.extend(
        [
            "",
            "## 4. Context scaling (`-c 65536`)",
            "",
            f"- **Result:** `{ctx64.get('ok')}` · `prompt_tokens={ctx64.get('prompt_tokens')}` · `prompt_tps={ctx64.get('prompt_tps')}`",
            f"- **VRAM used:** `{ctx64.get('gpu_after', {}).get('used_mib')} MiB` · **Free RAM:** `{ctx64.get('ram_after', {}).get('available_gb')} GB`",
            "",
        ]
    )
    if not ctx64.get("ok") and ctx64.get("error"):
        lines.append(f"- **Error 64K:** `{ctx64['error']}`")

    out_md.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile",
        type=Path,
        default=PROFILE_PATH,
        help="JSON profile generated by calibrate_vram.py (default config/llama_profile.json).",
    )
    parser.add_argument(
        "--tag",
        default="",
        help="Report suffix (phase0_report_<tag>.json) to avoid overwriting another machine or model.",
    )
    args = parser.parse_args()
    profile_path: Path = args.profile

    if not profile_path.exists():
        print(f"ERROR: Missing {profile_path}. Run calibrate_vram.py first", file=sys.stderr)
        return 1

    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    base_url = f"http://{profile['host']}:{profile['port']}"
    BENCH_DIR.mkdir(parents=True, exist_ok=True)

    baseline_gpu = query_gpu_memory()
    baseline_ram = query_system_ram()

    report: dict[str, Any] = {
        "variant": Path(profile["model_path"]).parent.name,
        "gpu_name": query_gpu_name().replace("NVIDIA GeForce ", ""),
        "profile_n_cpu_moe": profile["n_cpu_moe"],
        "baseline_gpu": baseline_gpu,
        "baseline_ram": baseline_ram,
    }

    # Round 1: MTP on (-c 32768) -> memory, speed, reasoning, tool calling (20 cases), vision
    proc: subprocess.Popen[bytes] | None = None
    try:
        print("[1/5] Starting llama-server with MTP on (-c 32768)...", flush=True)
        proc = start_llama(profile, ctx_size=32768, mtp=True, log_name="bench_mtp_on.log")
        report["after_load_32k"] = {"gpu": query_gpu_memory(), "ram": query_system_ram()}

        with httpx.Client(timeout=180.0) as client:
            print("[2/5] Measuring speed MTP ON...", flush=True)
            report["speed_mtp_on"] = run_speed_test(client, base_url, "MTP ON")

            print("[3/5] Testing reasoning_effort (off/low/high)...", flush=True)
            report["reasoning"] = run_reasoning_test(client, base_url)

            print("[4/5] Running 20 tool-call tests...", flush=True)
            report["tool_calling"] = run_tool_calling_suite(client, base_url)

            print("[5/5] Running multimodal test 4K -> 1280 px...", flush=True)
            report["vision"] = run_vision_test(client, base_url)
    finally:
        close_llama(proc)

    # Round 2: MTP off (-c 32768) for direct comparison
    proc = None
    try:
        print("[EXTRA 1/2] Measuring speed MTP OFF (-c 32768)...", flush=True)
        proc = start_llama(profile, ctx_size=32768, mtp=False, log_name="bench_mtp_off.log")
        with httpx.Client(timeout=180.0) as client:
            report["speed_mtp_off"] = run_speed_test(client, base_url, "MTP OFF")
    finally:
        close_llama(proc)

    # Round 3: Scale to -c 65536
    print("[EXTRA 2/2] Testing scale a -c 65536...", flush=True)
    report["context_64k"] = run_context_64k_test(profile)

    suffix = f"_{args.tag}" if args.tag else ""
    json_path = BENCH_DIR / f"phase0_report{suffix}.json"
    md_path = BENCH_DIR / f"phase0_results{suffix}.md"
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    write_markdown_report(report, md_path)

    print(f"\nBenchmark complete. Reports at:\n- {json_path}\n- {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
