"""Tests for the agent loop, Plan mode, compaction, cancellation, and WebSocket using a fake LlamaClient."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm_client import StreamResult
from app.main import create_app


class FakeLlamaClient:
    """Simulate llama-server SSE responses to verify the orchestrator without a GPU."""

    def __init__(self, script: list[list[dict[str, Any]]]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []
        self.last_gen_tps = 61.5
        self.last_prompt_tps = 550.0

    async def health(self) -> dict[str, Any]:
        return {"online": True, "details": {"status": "ok"}}

    async def stream_chat(
        self,
        *,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        reasoning_effort: str = "low",
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> AsyncIterator[dict[str, Any]]:
        self.calls.append({"messages": messages, "tools": tools, "reasoning_effort": reasoning_effort})
        events = self.script.pop(0)
        for ev in events:
            yield ev


def make_test_app(tmp_path: Path, fake_llama: FakeLlamaClient, ctx_size: int = 32768):
    ws = tmp_path / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    cfg = Settings(
        repo_root=tmp_path,
        llama_base_url="http://127.0.0.1:8080",
        db_path=tmp_path / "agent.sqlite",
        uploads_dir=tmp_path / "uploads",
        ctx_size=ctx_size,
        compaction_threshold=0.75,
        max_iterations=10,
        default_image_max_px=1280,
        default_video_max_frames=8,
        command_timeout_s=20,
        profile={"n_cpu_moe": 28, "mtp_enabled": False},
    )
    return ws, create_app(settings=cfg, llama_client=fake_llama)  # type: ignore[arg-type]


def test_websocket_full_agent_loop_with_diff_and_command_approvals(tmp_path: Path) -> None:
    fake = FakeLlamaClient(
        [
            [
                {"type": "thinking_delta", "delta": "I will read the file first."},
                {
                    "type": "done",
                    "result": StreamResult(
                        content="",
                        reasoning_content="I will read the file first.",
                        tool_calls=[
                            {
                                "id": "c1",
                                "type": "function",
                                "function": {"name": "read_file", "arguments": '{"path":"app.py","start_line":1,"end_line":10}'},
                            }
                        ],
                        usage={"prompt_tokens": 100, "completion_tokens": 20},
                    ),
                },
            ],
            [
                {
                    "type": "done",
                    "result": StreamResult(
                        content="",
                        tool_calls=[
                            {
                                "id": "c2",
                                "type": "function",
                                "function": {
                                    "name": "edit_file",
                                    "arguments": json.dumps(
                                        {"path": "app.py", "target": "VAL = 1", "replacement": "VAL = 2"}
                                    ),
                                },
                            }
                        ],
                        usage={"prompt_tokens": 150, "completion_tokens": 25},
                    ),
                }
            ],
            [
                {
                    "type": "done",
                    "result": StreamResult(
                        content="",
                        tool_calls=[
                            {
                                "id": "c3",
                                "type": "function",
                                "function": {"name": "run_command", "arguments": '{"command":"Write-Output \'ok\'; exit 0"}'},
                            }
                        ],
                        usage={"prompt_tokens": 200, "completion_tokens": 20},
                    ),
                }
            ],
            [
                {"type": "content_delta", "delta": "Change applied and verified."},
                {
                    "type": "done",
                    "result": StreamResult(
                        content="Change applied and verified.",
                        usage={"prompt_tokens": 250, "completion_tokens": 15},
                    ),
                },
            ],
        ]
    )
    ws, app = make_test_app(tmp_path, fake)
    (ws / "app.py").write_text("VAL = 1\n", encoding="utf-8")

    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={"title": "ws-test"}).json()

    seen_types: list[str] = []
    with client.websocket_connect(f"/ws/sessions/{sess['id']}") as websocket:
        websocket.send_json({"action": "start_turn", "content": "Cambia VAL a 2 y compruebalo", "diff_policy": "ask"})
        while True:
            ev = websocket.receive_json()
            seen_types.append(ev["type"])
            if ev["type"] == "diff_proposed":
                websocket.send_json({"action": "diff_decision", "diff_id": ev["diff"]["id"], "decision": "approve"})
            elif ev["type"] == "command_approval_required":
                websocket.send_json(
                    {"action": "command_decision", "approval_id": ev["approval"]["id"], "decision": "approve"}
                )
            elif ev["type"] == "run_finished":
                break

    assert "thinking_delta" in seen_types
    assert "diff_proposed" in seen_types
    assert "command_approval_required" in seen_types
    assert "content_delta" in seen_types
    assert (ws / "app.py").read_text(encoding="utf-8") == "VAL = 2\n"


def test_plan_mode_blocks_writes_and_allows_artifacts(tmp_path: Path) -> None:
    fake = FakeLlamaClient(
        [
            [
                {
                    "type": "done",
                    "result": StreamResult(
                        tool_calls=[
                            {
                                "id": "bad_edit",
                                "type": "function",
                                "function": {"name": "edit_file", "arguments": '{"path":"a.py","target":"1","replacement":"2"}'},
                            },
                            {
                                "id": "good_art",
                                "type": "function",
                                "function": {"name": "save_artifact", "arguments": '{"filename":"plan.md","title":"Plan","content":"# Plan\\n- Step 1"}'},
                            },
                        ],
                        usage={"prompt_tokens": 80, "completion_tokens": 30},
                    ),
                }
            ],
            [
                {
                    "type": "done",
                    "result": StreamResult(content="Plan saved.", usage={"prompt_tokens": 120, "completion_tokens": 10}),
                }
            ],
        ]
    )
    ws, app = make_test_app(tmp_path, fake)
    (ws / "a.py").write_text("1\n", encoding="utf-8")

    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={"mode": "plan"}).json()

    resp = client.post(
        f"/api/sessions/{sess['id']}/messages",
        json={"content": "Plan the task", "mode": "plan"},
    )
    assert resp.status_code == 200
    assert (ws / "a.py").read_text(encoding="utf-8") == "1\n"
    assert (ws / ".qwen4" / "artifacts" / "plan.md").exists()

    detail = client.get(f"/api/sessions/{sess['id']}").json()
    tool_msgs = [m for m in detail["messages"] if m["role"] == "tool"]
    assert "blocked in plan mode" in tool_msgs[0]["content"]


def test_auto_compaction_triggers_at_threshold(tmp_path: Path) -> None:
    # ctx_size=100 -> umbral 75 tokens; 5 turnos (>8 mensajes) activan compactacion preservando el turno activo
    fake = FakeLlamaClient(
        [
            [{"type": "done", "result": StreamResult(content="r1", usage={"prompt_tokens": 20, "completion_tokens": 5})}],
            [{"type": "done", "result": StreamResult(content="r2", usage={"prompt_tokens": 35, "completion_tokens": 5})}],
            [{"type": "done", "result": StreamResult(content="r3", usage={"prompt_tokens": 50, "completion_tokens": 5})}],
            [{"type": "done", "result": StreamResult(content="r4", usage={"prompt_tokens": 65, "completion_tokens": 5})}],
            [{"type": "done", "result": StreamResult(content="r5", usage={"prompt_tokens": 82, "completion_tokens": 5})}],
            # Llamada automatica de resumen de compactacion
            [{"type": "done", "result": StreamResult(content="Compact summary of decisions.", usage={"prompt_tokens": 40, "completion_tokens": 10})}],
            # Turno posterior a la compactacion: debe incluir el mensaje de usuario activo
            [{"type": "done", "result": StreamResult(content="r6", usage={"prompt_tokens": 50, "completion_tokens": 5})}],
        ]
    )
    ws, app = make_test_app(tmp_path, fake, ctx_size=100)
    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={}).json()

    for i in range(6):
        r = client.post(f"/api/sessions/{sess['id']}/messages", json={"content": f"turno {i}"})
        assert r.status_code == 200

    detail = client.get(f"/api/sessions/{sess['id']}").json()
    assert detail["session"]["compacted_summary"] == "Compact summary of decisions."
    assert detail["session"]["compacted_before_rowid"] > 0
    last_call_msgs = fake.calls[-1]["messages"]
    assert any(m["role"] == "user" and m["content"] == "turno 5" for m in last_call_msgs)


def test_browse_directory_endpoint(tmp_path: Path) -> None:
    fake = FakeLlamaClient([])
    ws, app = make_test_app(tmp_path, fake)
    (ws / "sub_alpha").mkdir()
    (ws / "sub_beta").mkdir()

    client = TestClient(app)
    resp = client.get("/api/system/browse", params={"path": str(ws)})
    assert resp.status_code == 200
    data = resp.json()
    assert data["current_path"] == str(ws.resolve())
    names = [d["name"] for d in data["directories"]]
    assert names == ["sub_alpha", "sub_beta"]
    assert isinstance(data["drives"], list)


def test_max_output_tokens_default_and_invalid_tool_json_recovery(tmp_path: Path) -> None:
    cfg = Settings.load()
    assert cfg.max_output_tokens == 8192

    fake = FakeLlamaClient(
        [
            [
                {"type": "llm_phase", "phase": "prefill"},
                {"type": "tool_call_progress", "index": 0, "name": "write_file", "chars": 200, "preview": '{"path": "big.py"'},
                {
                    "type": "done",
                    "result": StreamResult(
                        content="",
                        tool_calls=[
                            {
                                "id": "trunc_1",
                                "type": "function",
                                "function": {"name": "write_file", "arguments": '{"path":"big.py","content":"abc'},
                            }
                        ],
                        finish_reason="length",
                        usage={"prompt_tokens": 100, "completion_tokens": 8192},
                    ),
                },
            ],
            [
                {"type": "content_delta", "delta": "I will split the file."},
                {
                    "type": "done",
                    "result": StreamResult(
                        content="I will split the file.",
                        usage={"prompt_tokens": 180, "completion_tokens": 12},
                    ),
                },
            ],
        ]
    )
    ws, app = make_test_app(tmp_path, fake)
    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={}).json()

    seen: list[str] = []
    with client.websocket_connect(f"/ws/sessions/{sess['id']}") as websocket:
        websocket.send_json({"action": "start_turn", "content": "Crea big.py"})
        while True:
            ev = websocket.receive_json()
            seen.append(ev["type"])
            if ev["type"] == "run_finished":
                break

    assert "llm_phase" in seen
    assert "tool_call_progress" in seen
    # Verify that the second call sanitized the truncated JSON in history so Jinja can parse it
    second_call_msgs = fake.calls[1]["messages"]
    assistant_with_tc = next(m for m in second_call_msgs if m["role"] == "assistant" and m.get("tool_calls"))
    repaired_args = assistant_with_tc["tool_calls"][0]["function"]["arguments"]
    assert json.loads(repaired_args) == {"_truncated_invalid_json": True}


def test_orphaned_pending_command_approval_can_be_executed_and_rejected(tmp_path: Path) -> None:
    fake = FakeLlamaClient([])
    ws, app = make_test_app(tmp_path, fake)
    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={}).json()

    storage = app.state.storage
    cmd1 = storage.create_command_approval(
        session_id=sess["id"],
        project_id=proj["id"],
        command="Write-Output 'orphan_ok'; exit 0",
        cwd_rel=".",
        status="pending",
    )
    cmd2 = storage.create_command_approval(
        session_id=sess["id"],
        project_id=proj["id"],
        command="Write-Output 'orphan_reject'",
        cwd_rel=".",
        status="pending",
    )

    r1 = client.post(f"/api/approvals/{cmd1['id']}/decision", json={"decision": "approve"})
    assert r1.status_code == 200
    data1 = r1.json()
    assert data1["approval"]["status"] == "executed"
    assert data1["approval"]["exit_code"] == 0
    assert "orphan_ok" in data1["approval"]["stdout"]

    r2 = client.post(f"/api/approvals/{cmd2['id']}/decision", json={"decision": "reject"})
    assert r2.status_code == 200
    assert r2.json()["approval"]["status"] == "rejected"


def test_duplicate_tool_call_loop_breaker(tmp_path: Path) -> None:
    tc = {
        "id": "dup_1",
        "type": "function",
        "function": {"name": "list_dir", "arguments": '{"path":"."}'},
    }
    fake = FakeLlamaClient(
        [
            [{"type": "done", "result": StreamResult(tool_calls=[tc], usage={"prompt_tokens": 50, "completion_tokens": 10})}],
            [{"type": "done", "result": StreamResult(tool_calls=[{**tc, "id": "dup_2"}], usage={"prompt_tokens": 60, "completion_tokens": 10})}],
            [{"type": "done", "result": StreamResult(tool_calls=[{**tc, "id": "dup_3"}], usage={"prompt_tokens": 70, "completion_tokens": 10})}],
            # Automatic summary after loop_detected
            [{"type": "done", "result": StreamResult(content="Summary after stopping the loop.", usage={"prompt_tokens": 80, "completion_tokens": 12})}],
        ]
    )
    ws, app = make_test_app(tmp_path, fake)
    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={}).json()

    reasons: list[str] = []
    with client.websocket_connect(f"/ws/sessions/{sess['id']}") as websocket:
        websocket.send_json({"action": "start_turn", "content": "Lista archivos"})
        while True:
            ev = websocket.receive_json()
            if ev["type"] == "run_finished":
                reasons.append(ev.get("reason", ""))
                break

    assert reasons == ["loop_detected"]
    detail = client.get(f"/api/sessions/{sess['id']}").json()
    tool_msgs = [m for m in detail["messages"] if m["role"] == "tool"]
    assert "Repeated loop detected" in tool_msgs[1]["content"]
    assert detail["messages"][-1]["role"] == "assistant"
    assert detail["messages"][-1]["content"] == "Summary after stopping the loop."


def test_max_iterations_persists_final_summary_message(tmp_path: Path) -> None:
    fake = FakeLlamaClient(
        [
            [
                {
                    "type": "done",
                    "result": StreamResult(
                        tool_calls=[{"id": "m1", "type": "function", "function": {"name": "list_dir", "arguments": '{"path":"."}'}}],
                        usage={"prompt_tokens": 40, "completion_tokens": 10},
                    ),
                }
            ],
            [
                {
                    "type": "done",
                    "result": StreamResult(
                        tool_calls=[{"id": "m2", "type": "function", "function": {"name": "find_files", "arguments": '{"pattern":"*"}'}}],
                        usage={"prompt_tokens": 55, "completion_tokens": 10},
                    ),
                }
            ],
            [
                {
                    "type": "done",
                    "result": StreamResult(
                        content="I listed the project; tests remain to be run.",
                        usage={"prompt_tokens": 70, "completion_tokens": 15},
                    ),
                }
            ],
        ]
    )
    ws, app = make_test_app(tmp_path, fake)
    app.state.orchestrator.settings = Settings(
        repo_root=tmp_path,
        llama_base_url="http://127.0.0.1:8080",
        db_path=tmp_path / "agent.sqlite",
        uploads_dir=tmp_path / "uploads",
        ctx_size=32768,
        compaction_threshold=0.75,
        max_iterations=2,
        default_image_max_px=1280,
        default_video_max_frames=8,
        command_timeout_s=20,
        profile={},
    )
    client = TestClient(app)
    proj = client.post("/api/projects", json={"root_path": str(ws)}).json()
    sess = client.post(f"/api/projects/{proj['id']}/sessions", json={}).json()

    reasons: list[str] = []
    with client.websocket_connect(f"/ws/sessions/{sess['id']}") as websocket:
        websocket.send_json({"action": "start_turn", "content": "Haz todo"})
        while True:
            ev = websocket.receive_json()
            if ev["type"] == "run_finished":
                reasons.append(ev.get("reason", ""))
                break

    assert reasons == ["max_iterations"]
    detail = client.get(f"/api/sessions/{sess['id']}").json()
    assert detail["messages"][-1]["role"] == "assistant"
    assert "I listed the project" in detail["messages"][-1]["content"]
