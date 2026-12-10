"""Tests for workspace confinement, tools, diffs, revert, and commands."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.approvals import ApprovalManager
from app.storage import Storage
from app.tools import ToolExecutor, is_readonly_command, revert_diff_on_disk
from app.workspace import WorkspaceSecurityError, resolve_safe_path


def make_executor(tmp_path: Path, *, diff_policy: str = "ask", mode: str = "execute"):
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    storage = Storage(tmp_path / "test.sqlite")
    proj = storage.create_or_get_project(str(ws.resolve()), "demo")
    sess = storage.create_session(proj["id"], "t", mode, "low")
    approvals = ApprovalManager()
    events: list[dict] = []

    async def emit(ev: dict) -> None:
        events.append(ev)

    ex = ToolExecutor(
        project_id=proj["id"],
        project_root=ws,
        session_id=sess["id"],
        storage=storage,
        approvals=approvals,
        emit_event=emit,
        mode=mode,
        diff_policy=diff_policy,
        auto_approve_readonly_cmds=True,
    )
    return ws, storage, proj, sess, approvals, events, ex


def test_path_confinement_blocks_traversal_and_outside_paths(tmp_path: Path) -> None:
    ws = tmp_path / "proj"
    ws.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(WorkspaceSecurityError):
        resolve_safe_path(ws, "../secret.txt")

    with pytest.raises(WorkspaceSecurityError):
        resolve_safe_path(ws, str(outside))

    with pytest.raises(WorkspaceSecurityError):
        resolve_safe_path(ws, r"C:\Windows\win.ini")

    inside = resolve_safe_path(ws, "sub/a.py")
    assert inside == (ws / "sub" / "a.py").resolve()


async def test_fs_tools_and_ripgrep(tmp_path: Path) -> None:
    ws, *_rest, ex = make_executor(tmp_path)
    (ws / "src").mkdir()
    (ws / "src" / "app.py").write_text("def hello():\n    return 'QWEN4_OK'\n", encoding="utf-8")

    listed = json.loads(await ex.execute("list_dir", {"path": "."}))
    assert listed["ok"] is True
    assert any(e["name"] == "src" for e in listed["entries"])

    found = json.loads(await ex.execute("find_files", {"pattern": "*.py"}))
    assert found["ok"] is True
    assert found["files"] == ["src/app.py"]

    grep = json.loads(await ex.execute("grep_search", {"query": "QWEN4_OK"}))
    assert grep["ok"] is True
    assert grep["matches"] >= 1
    assert "src/app.py:2:" in grep["output"]

    read = json.loads(await ex.execute("read_file", {"path": "src/app.py", "start_line": 2, "end_line": 2}))
    assert read["ok"] is True
    assert "L2:     return 'QWEN4_OK'" in read["content"]


async def test_edit_write_diff_approval_and_revert(tmp_path: Path) -> None:
    ws, storage, _p, _s, approvals, events, ex = make_executor(tmp_path, diff_policy="ask")
    target = ws / "cfg.py"
    target.write_text("TIMEOUT = 10\n", encoding="utf-8")

    # Ambiguous edit fails
    (ws / "dup.py").write_text("X = 1\nX = 1\n", encoding="utf-8")
    amb = json.loads(await ex.execute("edit_file", {"path": "dup.py", "target": "X = 1", "replacement": "X = 2"}))
    assert amb["ok"] is False

    # Valid edit waits for interactive approval
    async def approve_soon() -> None:
        while not any(e["type"] == "diff_proposed" for e in events):
            await asyncio.sleep(0.01)
        diff_id = next(e["diff"]["id"] for e in events if e["type"] == "diff_proposed")
        assert approvals.resolve_diff(diff_id, True) is True

    task = asyncio.create_task(approve_soon())
    res = json.loads(
        await ex.execute("edit_file", {"path": "cfg.py", "target": "TIMEOUT = 10", "replacement": "TIMEOUT = 30"})
    )
    await task
    assert res["ok"] is True
    assert target.read_text(encoding="utf-8") == "TIMEOUT = 30\n"

    # Reverting restores the original content
    reverted = revert_diff_on_disk(storage, ws, res["diff_id"])
    assert reverted["status"] == "reverted"
    assert target.read_text(encoding="utf-8") == "TIMEOUT = 10\n"

    # write_file in auto mode creates a new file and reverting it deletes it
    ex.diff_policy = "auto"
    w_res = json.loads(await ex.execute("write_file", {"path": "nuevo.txt", "content": "hola\n"}))
    assert w_res["ok"] is True
    assert (ws / "nuevo.txt").exists()
    revert_diff_on_disk(storage, ws, w_res["diff_id"])
    assert not (ws / "nuevo.txt").exists()


async def test_run_command_allowlist_and_approval(tmp_path: Path) -> None:
    assert is_readonly_command("git status") is True
    assert is_readonly_command("pytest -q") is True
    assert is_readonly_command("echo hi; whoami") is False
    assert is_readonly_command("New-Item foo.txt") is False

    ws, _st, _p, _s, approvals, events, ex = make_executor(tmp_path)

    # Allowlist: auto-approved
    ro = json.loads(await ex.execute("run_command", {"command": "python --version"}))
    assert ro["ok"] is True
    assert "Python" in (ro["stdout"] + ro["stderr"])

    # A command with ; requires human approval
    async def approve_cmd() -> None:
        while not any(e["type"] == "command_approval_required" for e in events):
            await asyncio.sleep(0.01)
        aid = next(e["approval"]["id"] for e in events if e["type"] == "command_approval_required")
        assert approvals.resolve_command(aid, True) is True

    t = asyncio.create_task(approve_cmd())
    rw = json.loads(await ex.execute("run_command", {"command": "Write-Output 'ok'; exit 0"}))
    await t
    assert rw["ok"] is True
    assert "ok" in rw["stdout"]


def test_run_command_works_on_windows_selector_event_loop(tmp_path: Path) -> None:
    """Regression: uvicorn --reload on Windows uses SelectorEventLoop, where create_subprocess_exec fails."""
    ws, _st, _p, _s, _ap, _ev, ex = make_executor(tmp_path)
    loop = asyncio.SelectorEventLoop()
    try:
        raw = loop.run_until_complete(ex.execute("run_command", {"command": "python --version"}))
    finally:
        loop.close()
    res = json.loads(raw)
    assert res["ok"] is True
    assert "Python" in (res["stdout"] + res["stderr"])


def test_clean_child_env_strips_backend_venv_and_exposes_system_pip(tmp_path: Path) -> None:
    from app.tools import BACKEND_VENV_DIR, _clean_child_env, execute_powershell_command

    cleaned = _clean_child_env()
    venv_lower = str(BACKEND_VENV_DIR).lower()
    assert venv_lower not in cleaned.get("PATH", "").lower()
    assert cleaned.get("VIRTUAL_ENV", "").lower() != venv_lower

    code, out, err = execute_powershell_command(tmp_path, ".", "python -m pip --version", timeout_s=20)
    assert code == 0, f"pip failed: {err}"
    assert "pip" in out.lower()
