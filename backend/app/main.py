"""Main FastAPI application for the Qwen4 Local Antigravity orchestrator."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .agent_loop import AgentOrchestrator
from .approvals import ApprovalManager
from .config import Settings
from .llm_client import LlamaClient
from .models import (
    ChatTurnRequest,
    DecisionIn,
    ProjectCreate,
    ProjectOut,
    SessionCreate,
)
from .multimodal import process_image, process_video
from .storage import Storage, new_id
from .telemetry import collect_telemetry
from .tools import apply_diff_on_disk, execute_powershell_command, revert_diff_on_disk
from .workspace import WorkspaceSecurityError, get_file_tree, git_status_summary, resolve_safe_path


class WebSocketHub:
    """Broadcast session events to all subscribed WebSocket clients."""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = {}

    async def connect(self, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.setdefault(session_id, set()).add(ws)

    def disconnect(self, session_id: str, ws: WebSocket) -> None:
        conns = self._connections.get(session_id)
        if conns:
            conns.discard(ws)
            if not conns:
                self._connections.pop(session_id, None)

    async def broadcast(self, session_id: str, payload: dict[str, Any]) -> None:
        conns = list(self._connections.get(session_id, ()))
        for ws in conns:
            try:
                await ws.send_json(payload)
            except Exception:
                self.disconnect(session_id, ws)


def create_app(
    *,
    settings: Settings | None = None,
    llama_client: LlamaClient | None = None,
) -> FastAPI:
    cfg = settings or Settings.load()
    storage = Storage(cfg.db_path)
    llama = llama_client or LlamaClient(cfg.llama_base_url)
    approvals = ApprovalManager()
    orchestrator = AgentOrchestrator(
        settings=cfg,
        storage=storage,
        llama_client=llama,
        approvals=approvals,
    )
    hub = WebSocketHub()

    app = FastAPI(
        title="Qwen4 Local Antigravity Backend",
        version="0.1.0",
        telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False},
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.settings = cfg
    app.state.storage = storage
    app.state.llama = llama
    app.state.approvals = approvals
    app.state.orchestrator = orchestrator
    app.state.hub = hub

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        llama_health = await llama.health()
        return {"ok": True, "llama_server": llama_health}

    @app.get("/api/telemetry")
    async def telemetry():
        return await collect_telemetry(cfg, llama)

    @app.get("/api/system/browse")
    def browse_directory(path: str | None = None) -> dict[str, Any]:
        drives: list[str] = []
        if os.name == "nt":
            for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                root_drive = Path(f"{letter}:\\")
                try:
                    if root_drive.exists():
                        drives.append(str(root_drive))
                except OSError:
                    continue

        home_dir = Path.home()
        quick_candidates = [
            ("Documentos", home_dir / "Documents"),
            ("Escritorio", home_dir / "Desktop"),
            ("Inicio", home_dir),
        ]
        quick_paths = [
            {"label": label, "path": str(p.resolve())}
            for label, p in quick_candidates
            if p.exists() and p.is_dir()
        ]

        if path and path.strip():
            candidate = Path(path.strip()).expanduser()
            if not candidate.exists() or not candidate.is_dir():
                raise HTTPException(status_code=400, detail=f"Folder does not exist: {path}")
            target = candidate.resolve()
        else:
            docs = home_dir / "Documents"
            target = (docs if docs.exists() and docs.is_dir() else home_dir).resolve()

        skip_names = {"$recycle.bin", "system volume information", "recovery"}
        directories: list[dict[str, str]] = []
        try:
            for entry in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                try:
                    if entry.is_dir() and entry.name.lower() not in skip_names:
                        directories.append({"name": entry.name, "path": str(entry.resolve())})
                except OSError:
                    continue
        except OSError as exc:
            raise HTTPException(status_code=403, detail=f"Cannot read folder: {exc}") from exc

        parent_path = str(target.parent) if target.parent != target else None
        return {
            "current_path": str(target),
            "parent_path": parent_path,
            "drives": drives,
            "quick_paths": quick_paths,
            "directories": directories,
        }

    # --- Projects ---
    @app.post("/api/projects", response_model=ProjectOut)
    def create_or_open_project(body: ProjectCreate) -> ProjectOut:
        p = Path(body.root_path).expanduser()
        if not p.exists() or not p.is_dir():
            raise HTTPException(status_code=400, detail=f"Folder does not exist: {body.root_path}")
        resolved = str(p.resolve())
        proj = storage.create_or_get_project(resolved, body.name)
        proj["git"] = git_status_summary(Path(resolved))
        return ProjectOut(**proj)

    @app.get("/api/projects", response_model=list[ProjectOut])
    def list_projects() -> list[ProjectOut]:
        out = []
        for proj in storage.list_projects():
            p = Path(proj["root_path"])
            proj["git"] = git_status_summary(p) if p.exists() else {"is_git_repo": False}
            out.append(ProjectOut(**proj))
        return out

    @app.get("/api/projects/{project_id}/tree")
    def project_tree(project_id: str, max_depth: int = 4) -> dict[str, Any]:
        proj = storage.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        root = Path(proj["root_path"])
        return {"project_id": project_id, "entries": get_file_tree(root, max_depth=max_depth)}

    @app.get("/api/projects/{project_id}/file")
    def read_project_file(project_id: str, path: str) -> dict[str, Any]:
        proj = storage.get_project(project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            target = resolve_safe_path(Path(proj["root_path"]), path)
        except WorkspaceSecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        if not target.exists() or not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        content = target.read_text(encoding="utf-8", errors="replace")
        return {"path": path, "content": content}

    # --- Sessions & Messages ---
    @app.post("/api/projects/{project_id}/sessions")
    def create_session(project_id: str, body: SessionCreate) -> dict[str, Any]:
        if not storage.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return storage.create_session(project_id, body.title, body.mode, body.reasoning_effort)

    @app.get("/api/projects/{project_id}/sessions")
    def list_sessions(project_id: str) -> list[dict[str, Any]]:
        if not storage.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return storage.list_sessions(project_id)

    @app.get("/api/sessions/{session_id}")
    def get_session_detail(session_id: str) -> dict[str, Any]:
        sess = storage.get_session(session_id)
        if not sess:
            raise HTTPException(status_code=404, detail="Session not found")
        return {
            "session": sess,
            "messages": storage.list_messages(session_id),
            "diffs": storage.list_diffs(session_id),
            "command_approvals": storage.list_command_approvals(session_id),
            "artifacts": storage.list_artifacts(session_id),
            "is_running": orchestrator.is_running(session_id),
        }

    @app.post("/api/sessions/{session_id}/messages")
    async def run_chat_turn(session_id: str, body: ChatTurnRequest) -> dict[str, Any]:
        if not storage.get_session(session_id):
            raise HTTPException(status_code=404, detail="Session not found")
        if orchestrator.is_running(session_id):
            raise HTTPException(status_code=409, detail="The session already has an active run")

        async def emit(ev: dict[str, Any]) -> None:
            await hub.broadcast(session_id, ev)

        return await orchestrator.run_turn(session_id=session_id, req=body, emit_event=emit)

    @app.post("/api/sessions/{session_id}/cancel")
    def cancel_session_run(session_id: str) -> dict[str, Any]:
        cancelled = orchestrator.cancel_session(session_id)
        return {"ok": True, "cancelled": cancelled}

    # --- Diffs & Approvals ---
    async def handle_diff_decision(diff_id: str, approved: bool) -> dict[str, Any]:
        diff = storage.get_diff(diff_id)
        if not diff:
            raise HTTPException(status_code=404, detail="Diff no encontrado")
        resolved = approvals.resolve_diff(diff_id, approved)
        if resolved:
            return {"ok": True, "resolved_live": True, "decision": "approve" if approved else "reject"}
        if diff["status"] != "pending":
            return {"ok": True, "resolved_live": False, "diff": diff}

        if not approved:
            updated = storage.update_diff_status(diff_id, "rejected")
            await hub.broadcast(diff["session_id"], {"type": "diff_rejected", "diff_id": diff_id, "rel_path": diff["rel_path"]})
            return {"ok": True, "resolved_live": False, "diff": updated}

        proj = storage.get_project(diff["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        updated = apply_diff_on_disk(storage, Path(proj["root_path"]), diff_id)
        await hub.broadcast(diff["session_id"], {"type": "diff_applied", "diff": updated})
        return {"ok": True, "resolved_live": False, "diff": updated}

    async def handle_command_decision(approval_id: str, approved: bool) -> dict[str, Any]:
        item = storage.get_command_approval(approval_id)
        if not item:
            raise HTTPException(status_code=404, detail="Aprobacion no encontrada")
        resolved = approvals.resolve_command(approval_id, approved)
        if resolved:
            return {"ok": True, "resolved_live": True, "decision": "approve" if approved else "reject"}
        if item["status"] != "pending":
            return {"ok": True, "resolved_live": False, "approval": item}

        if not approved:
            updated = storage.update_command_approval(approval_id, status="rejected")
            await hub.broadcast(item["session_id"], {"type": "command_rejected", "approval_id": approval_id})
            return {"ok": True, "resolved_live": False, "approval": updated}

        proj = storage.get_project(item["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        storage.update_command_approval(approval_id, status="approved")
        try:
            exit_code, stdout, stderr = await asyncio.to_thread(
                execute_powershell_command,
                Path(proj["root_path"]),
                item["cwd_rel"],
                item["command"],
                cfg.command_timeout_s,
            )
        except Exception as exc:
            exit_code, stdout, stderr = -1, "", f"{type(exc).__name__}: {exc}"

        updated = storage.update_command_approval(
            approval_id,
            status="executed",
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
        )
        await hub.broadcast(item["session_id"], {"type": "command_finished", "approval": updated})
        return {"ok": True, "resolved_live": False, "approval": updated}

    @app.post("/api/diffs/{diff_id}/decision")
    async def decide_diff(diff_id: str, body: DecisionIn) -> dict[str, Any]:
        return await handle_diff_decision(diff_id, body.decision == "approve")

    @app.post("/api/diffs/{diff_id}/revert")
    def revert_diff(diff_id: str) -> dict[str, Any]:
        diff = storage.get_diff(diff_id)
        if not diff:
            raise HTTPException(status_code=404, detail="Diff no encontrado")
        proj = storage.get_project(diff["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            updated = revert_diff_on_disk(storage, Path(proj["root_path"]), diff_id)
            return {"ok": True, "diff": updated}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/approvals/{approval_id}/decision")
    async def decide_command(approval_id: str, body: DecisionIn) -> dict[str, Any]:
        return await handle_command_decision(approval_id, body.decision == "approve")

    # --- Multimodal Upload ---
    @app.post("/api/uploads/media")
    async def upload_media(
        project_id: str = Form(...),
        file: UploadFile = File(...),
        keep_original: bool = Form(False),
        fps: float = Form(1.0),
        max_frames: int = Form(12),
    ) -> dict[str, Any]:
        if not storage.get_project(project_id):
            raise HTTPException(status_code=404, detail="Project not found")

        raw_bytes = await file.read()
        orig_name = Path(file.filename or "upload.bin").name
        suffix = Path(orig_name).suffix.lower()
        content_type = (file.content_type or "").lower()

        cfg.uploads_dir.mkdir(parents=True, exist_ok=True)
        stored_path = cfg.uploads_dir / f"{new_id()}_{orig_name}"
        stored_path.write_bytes(raw_bytes)

        is_video = content_type.startswith("video/") or suffix in {".mp4", ".mov", ".mkv", ".webm", ".avi"}
        if is_video:
            frames = await asyncio.to_thread(
                process_video,
                stored_path,
                fps=fps,
                max_frames=max_frames,
                max_px=cfg.default_image_max_px,
            )
            att = storage.add_attachment(
                project_id=project_id,
                kind="video",
                original_filename=orig_name,
                stored_path=str(stored_path),
                processed_frames=frames,
                metadata={"fps": fps, "max_frames": max_frames},
            )
        else:
            img_data = await asyncio.to_thread(
                process_image,
                raw_bytes,
                max_px=cfg.default_image_max_px,
                keep_original=keep_original,
            )
            att = storage.add_attachment(
                project_id=project_id,
                kind="image",
                original_filename=orig_name,
                stored_path=str(stored_path),
                processed_frames=[img_data],
                metadata={
                    "original_width": img_data["original_width"],
                    "original_height": img_data["original_height"],
                    "width": img_data["width"],
                    "height": img_data["height"],
                    "resized": img_data["resized"],
                },
            )

        return {
            "id": att["id"],
            "project_id": att["project_id"],
            "kind": att["kind"],
            "original_filename": att["original_filename"],
            "frame_count": att["frame_count"],
            "metadata": att["metadata"],
            "created_at": att["created_at"],
        }

    # --- WebSocket Streaming ---
    @app.websocket("/ws/sessions/{session_id}")
    async def session_ws(ws: WebSocket, session_id: str) -> None:
        if not storage.get_session(session_id):
            await ws.close(code=4004)
            return

        await hub.connect(session_id, ws)
        ws_tasks: set[asyncio.Task[Any]] = getattr(app.state, "ws_tasks", set())
        app.state.ws_tasks = ws_tasks

        async def emit(ev: dict[str, Any]) -> None:
            await hub.broadcast(session_id, ev)

        async def run_ws_turn(req: ChatTurnRequest) -> None:
            try:
                await orchestrator.run_turn(session_id=session_id, req=req, emit_event=emit)
            except Exception as exc:
                await emit({"type": "error", "detail": f"{type(exc).__name__}: {exc}"})

        try:
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await ws.send_json({"type": "error", "detail": "JSON invalido"})
                    continue

                action = msg.get("action")
                if action == "start_turn":
                    if orchestrator.is_running(session_id):
                        await ws.send_json({"type": "error", "detail": "An execution is already active"})
                        continue
                    req = ChatTurnRequest(
                        content=str(msg.get("content", "")),
                        mode=msg.get("mode", "execute"),
                        reasoning_effort=msg.get("reasoning_effort", "low"),
                        diff_policy=msg.get("diff_policy", "ask"),
                        auto_approve_readonly_cmds=bool(msg.get("auto_approve_readonly_cmds", True)),
                        attachments=list(msg.get("attachments", [])),
                    )
                    task = asyncio.create_task(run_ws_turn(req))
                    ws_tasks.add(task)
                    task.add_done_callback(ws_tasks.discard)
                elif action == "cancel":
                    orchestrator.cancel_session(session_id)
                elif action == "diff_decision":
                    asyncio.create_task(
                        handle_diff_decision(str(msg.get("diff_id", "")), msg.get("decision") == "approve")
                    )
                elif action == "command_decision":
                    asyncio.create_task(
                        handle_command_decision(str(msg.get("approval_id", "")), msg.get("decision") == "approve")
                    )
        except WebSocketDisconnect:
            hub.disconnect(session_id, ws)
        finally:
            hub.disconnect(session_id, ws)

    return app


app = create_app()
