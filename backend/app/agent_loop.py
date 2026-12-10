"""Local single-agent loop with prefix caching, Plan/Execute modes, compaction, and streaming."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Awaitable, Callable

from .approvals import ApprovalManager
from .config import Settings
from .llm_client import LlamaClient, StreamResult, repair_json_args
from .models import ChatTurnRequest
from .storage import Storage
from .tools import PLAN_TOOLS_SCHEMA, TOOLS_SCHEMA, ToolExecutor
from .workspace import read_project_rules


def build_system_prefix(project_root: Path) -> str:
    """Build a deterministic, immutable system prompt to maximize prefix caching."""
    rules_text = read_project_rules(project_root)
    base = (
        "You are an Antigravity-style local software engineering agent running on Windows 11.\n"
        f"Active project (confined root): {project_root}\n\n"
        "Mandatory operating rules:\n"
        "1. All file paths are relative to the project root; never leave it.\n"
        "2. Always inspect the actual code with `list_dir`, `find_files`, `grep_search`, or `read_file` before proposing edits with `edit_file`.\n"
        "3. `run_command` uses Windows PowerShell 5.1: do NOT use `&&` or `||`. "
        "Run one command per call: the result already includes `exit_code`, `stdout`, and `stderr`; do not append "
        "`; echo $LASTEXITCODE`. Chain with `;` only when essential (this always requires manual approval).\n"
        "4. Use `save_artifact` to save Markdown plans or reports when the user asks for planning or documentation.\n"
        "5. In final answers, cite only files, symbols, and results verified with your tools.\n"
        "6. When writing new code, split large modules (>250 lines) into smaller modular files instead of one huge `write_file` call."
    )
    if rules_text:
        base += f"\n\nProject rules (AGENTS.md):\n{rules_text}"
    return base


class AgentOrchestrator:
    """Orchestrate agent turns over sessions persisted in SQLite."""

    def __init__(
        self,
        *,
        settings: Settings,
        storage: Storage,
        llama_client: LlamaClient,
        approvals: ApprovalManager,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.llama = llama_client
        self.approvals = approvals
        self._inference_lock = asyncio.Lock()
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._running_sessions: set[str] = set()

    def is_running(self, session_id: str) -> bool:
        return session_id in self._running_sessions

    def cancel_session(self, session_id: str) -> bool:
        ev = self._cancel_events.get(session_id)
        if ev:
            ev.set()
            self.approvals.cancel_all()
            return True
        return False

    def _hydrate_user_content(self, text: str, attachment_ids: list[str]) -> str | list[dict[str, Any]]:
        if not attachment_ids:
            return text
        blocks: list[dict[str, Any]] = [{"type": "text", "text": text}]
        for aid in attachment_ids:
            att = self.storage.get_attachment(aid)
            if not att:
                continue
            frames = att.get("frames", [])
            if att["kind"] == "video":
                blocks.append(
                    {
                        "type": "text",
                        "text": f"[Video adjunto '{att['original_filename']}' - {len(frames)} fotogramas extraidos]",
                    }
                )
            for frame in frames:
                if att["kind"] == "video" and frame.get("label"):
                    blocks.append({"type": "text", "text": f"[Fotograma {frame['label']}]"})
                blocks.append({"type": "image_url", "image_url": {"url": frame["data_url"]}})
        return blocks

    def _build_llm_messages(
        self,
        *,
        project_root: Path,
        session: dict[str, Any],
        history: list[dict[str, Any]],
        mode: str,
    ) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = [{"role": "system", "content": build_system_prefix(project_root)}]

        if session.get("compacted_summary"):
            messages.append(
                {
                    "role": "assistant",
                    "content": f"[Compacted summary of previous context]\n{session['compacted_summary']}",
                }
            )
            cutoff_rowid = int(session.get("compacted_before_rowid") or 0)
            last_user_idx = max((i for i, m in enumerate(history) if m["role"] == "user"), default=-1)
            if cutoff_rowid > 0:
                start_idx = next(
                    (i for i, m in enumerate(history) if int(m.get("_rowid") or 0) >= cutoff_rowid),
                    max(0, len(history) - 6),
                )
                if last_user_idx >= 0 and last_user_idx < start_idx:
                    start_idx = last_user_idx
            else:
                start_idx = last_user_idx if last_user_idx >= 0 else max(0, len(history) - 12)

            while start_idx > 0 and history[start_idx]["role"] == "tool":
                start_idx -= 1
            recent = history[start_idx:]
        else:
            recent = history

        for idx, msg in enumerate(recent):
            role = msg["role"]
            if role == "user":
                content = self._hydrate_user_content(msg.get("content") or "", msg.get("attachments") or [])
                # Add a lightweight mode note only to the last user turn to preserve prefix caching
                if idx == len(recent) - 1 and mode == "plan":
                    mode_note = "\n\n[PLAN MODE: read-only tools + save_artifact. Do not edit files or run commands.]"
                    if isinstance(content, str):
                        content = content + mode_note
                    else:
                        content.append({"type": "text", "text": mode_note})
                messages.append({"role": "user", "content": content})
            elif role == "assistant":
                entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
                if msg.get("tool_calls"):
                    sanitized_tcs = []
                    for tc in msg["tool_calls"]:
                        tc_copy = {
                            "id": tc.get("id"),
                            "type": tc.get("type", "function"),
                            "function": dict(tc.get("function") or {}),
                        }
                        raw_args = tc_copy["function"].get("arguments", "{}")
                        if isinstance(raw_args, str):
                            try:
                                json.loads(raw_args)
                            except json.JSONDecodeError:
                                tc_copy["function"]["arguments"] = json.dumps(
                                    {"_truncated_invalid_json": True}
                                )
                        sanitized_tcs.append(tc_copy)
                    entry["tool_calls"] = sanitized_tcs
                messages.append(entry)
            elif role == "tool":
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.get("tool_call_id") or "",
                        "content": msg.get("content") or "",
                    }
                )
        return messages

    async def _maybe_compact(
        self,
        *,
        session: dict[str, Any],
        last_prompt_tokens: int,
        emit_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> dict[str, Any]:
        threshold = int(self.settings.compaction_threshold * self.settings.ctx_size)
        if last_prompt_tokens < threshold:
            return session

        history = self.storage.list_messages(session["id"])
        if len(history) <= 8:
            return session

        last_user_idx = max((i for i, m in enumerate(history) if m["role"] == "user"), default=len(history) - 6)
        cutoff_idx = min(last_user_idx, len(history) - 6)
        while cutoff_idx > 0 and history[cutoff_idx]["role"] == "tool":
            cutoff_idx -= 1
        if cutoff_idx <= 0:
            return session

        older = history[:cutoff_idx]
        cutoff_rowid = int(history[cutoff_idx].get("_rowid") or 0)
        transcript_lines = []
        for m in older:
            txt = (m.get("content") or "")[:800]
            if m.get("tool_calls"):
                txt += f" [tool_calls: {[t['function']['name'] for t in m['tool_calls']]}]"
            transcript_lines.append(f"{m['role'].upper()}: {txt}")

        summary_prompt = (
            "Summarize the prior progress of this engineering session concisely and technically "
            "(files inspected/edited, decisions made, errors observed, and pending tasks):\n\n"
            + "\n".join(transcript_lines)
        )
        summary_text = ""
        async for ev in self.llama.stream_chat(
            messages=[{"role": "user", "content": summary_prompt}],
            tools=None,
            reasoning_effort="off",
            temperature=0.1,
            max_tokens=700,
        ):
            if ev["type"] == "done":
                summary_text = ev["result"].content.strip()

        if summary_text:
            self.storage.update_session_settings(
                session["id"],
                compacted_summary=summary_text,
                compacted_before_rowid=cutoff_rowid,
            )
            session = self.storage.get_session(session["id"]) or session
            await emit_event({"type": "context_compacted", "summary": summary_text, "prompt_tokens_before": last_prompt_tokens})
        return session

    async def _finalize_interrupted_turn(
        self,
        *,
        session_id: str,
        project_root: Path,
        session: dict[str, Any],
        mode: str,
        reason: str,
        iterations: int,
        emit_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> dict[str, Any]:
        """Generate and persist a final summary when the turn hits max_iterations or loop_detected."""
        history = self.storage.list_messages(session_id)
        llm_messages = self._build_llm_messages(
            project_root=project_root,
            session=session,
            history=history,
            mode=mode,
        )
        reason_desc = (
            f"the limit of {iterations} iterations"
            if reason == "max_iterations"
            else "a repeated tool-call loop"
        )
        llm_messages.append(
            {
                "role": "user",
                "content": (
                    f"[SYSTEM NOTICE: {reason_desc} was reached. Do NOT call any tools. "
                    "Write a clear, brief summary in English of what has been completed so far, "
                    "what remains, and how the user can continue.]"
                ),
            }
        )

        summary_text = ""
        usage: dict[str, Any] = {}
        try:
            async for ev in self.llama.stream_chat(
                messages=llm_messages,
                tools=None,
                reasoning_effort="off",
                temperature=0.1,
                max_tokens=1024,
            ):
                if ev["type"] == "content_delta":
                    await emit_event(ev)
                elif ev["type"] == "done":
                    summary_text = ev["result"].content.strip()
                    usage = dict(ev["result"].usage or {})
        except Exception:
            summary_text = ""

        if not summary_text:
            summary_text = (
                f"The turn stopped automatically after reaching {reason_desc}. "
                "You can ask me to continue from this exact point."
            )

        wrap_msg = self.storage.add_message(
            session_id,
            "assistant",
            summary_text,
            usage=usage or None,
        )
        await emit_event({"type": "assistant_message", "message": wrap_msg})
        await emit_event(
            {
                "type": "run_finished",
                "reason": reason,
                "iterations": iterations,
                "usage": usage,
            }
        )
        return {"status": reason, "message": wrap_msg, "iterations": iterations}

    async def run_turn(
        self,
        *,
        session_id: str,
        req: ChatTurnRequest,
        emit_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> dict[str, Any]:
        if session_id in self._running_sessions:
            raise RuntimeError("This session already has an active run.")

        session = self.storage.get_session(session_id)
        if not session:
            raise KeyError(f"Session not found: {session_id}")
        project = self.storage.get_project(session["project_id"])
        if not project:
            raise KeyError(f"Project not found: {session['project_id']}")

        project_root = Path(project["root_path"])
        cancel_ev = asyncio.Event()
        self._cancel_events[session_id] = cancel_ev
        self._running_sessions.add(session_id)

        try:
            self.storage.update_session_settings(
                session_id,
                mode=req.mode,
                reasoning_effort=req.reasoning_effort,
            )
            user_msg = self.storage.add_message(
                session_id,
                "user",
                req.content,
                attachments=req.attachments,
            )
            await emit_event({"type": "user_message_saved", "message": user_msg})

            executor = ToolExecutor(
                project_id=project["id"],
                project_root=project_root,
                session_id=session_id,
                storage=self.storage,
                approvals=self.approvals,
                emit_event=emit_event,
                mode=req.mode,
                diff_policy=req.diff_policy,
                auto_approve_readonly_cmds=req.auto_approve_readonly_cmds,
                command_timeout_s=self.settings.command_timeout_s,
            )
            active_tools = PLAN_TOOLS_SCHEMA if req.mode == "plan" else TOOLS_SCHEMA

            final_assistant: dict[str, Any] | None = None
            last_prompt_tokens = 0
            last_tool_sig: tuple[str, str] | None = None
            repeat_count = 0

            async with self._inference_lock:
                for iteration in range(1, self.settings.max_iterations + 1):
                    if cancel_ev.is_set():
                        await emit_event({"type": "run_cancelled", "iteration": iteration})
                        break

                    session = self.storage.get_session(session_id) or session
                    if last_prompt_tokens > 0:
                        session = await self._maybe_compact(
                            session=session,
                            last_prompt_tokens=last_prompt_tokens,
                            emit_event=emit_event,
                        )

                    history = self.storage.list_messages(session_id)
                    llm_messages = self._build_llm_messages(
                        project_root=project_root,
                        session=session,
                        history=history,
                        mode=req.mode,
                    )

                    await emit_event({"type": "iteration_started", "iteration": iteration})

                    stream_res: StreamResult | None = None
                    async for ev in self.llama.stream_chat(
                        messages=llm_messages,
                        tools=active_tools,
                        reasoning_effort=req.reasoning_effort,
                        max_tokens=self.settings.max_output_tokens,
                    ):
                        if cancel_ev.is_set():
                            break
                        if ev["type"] in ("llm_phase", "thinking_delta", "content_delta", "tool_call_progress"):
                            await emit_event(ev)
                        elif ev["type"] == "done":
                            stream_res = ev["result"]

                    if cancel_ev.is_set():
                        await emit_event({"type": "run_cancelled", "iteration": iteration})
                        break
                    if stream_res is None:
                        raise RuntimeError("No final response was received from the inference server.")

                    usage = dict(stream_res.usage or {})
                    if stream_res.timings:
                        usage["timings"] = stream_res.timings
                    prompt_toks = int(usage.get("prompt_tokens") or 0)
                    comp_toks = int(usage.get("completion_tokens") or 0)
                    last_prompt_tokens = prompt_toks
                    self.storage.update_session_settings(
                        session_id,
                        add_prompt_tokens=prompt_toks,
                        add_completion_tokens=comp_toks,
                    )
                    if prompt_toks >= int(self.settings.compaction_threshold * self.settings.ctx_size):
                        session = await self._maybe_compact(
                            session=session,
                            last_prompt_tokens=prompt_toks,
                            emit_event=emit_event,
                        )

                    assistant_msg = self.storage.add_message(
                        session_id,
                        "assistant",
                        stream_res.content,
                        reasoning_content=stream_res.reasoning_content or None,
                        tool_calls=stream_res.tool_calls or None,
                        usage=usage or None,
                    )
                    final_assistant = assistant_msg
                    await emit_event({"type": "assistant_message", "message": assistant_msg})

                    if not stream_res.tool_calls:
                        await emit_event(
                            {
                                "type": "run_finished",
                                "reason": "completed",
                                "iterations": iteration,
                                "usage": usage,
                            }
                        )
                        return {"status": "completed", "message": final_assistant, "iterations": iteration}

                    for tc in stream_res.tool_calls:
                        if cancel_ev.is_set():
                            break
                        fn_name = tc["function"]["name"]
                        raw_args = tc["function"].get("arguments", "{}")
                        parsed_args = repair_json_args(raw_args)

                        await emit_event(
                            {
                                "type": "tool_call_started",
                                "tool_call_id": tc["id"],
                                "name": fn_name,
                                "arguments": parsed_args,
                            }
                        )
                        if "_raw_invalid_json" in parsed_args:
                            if stream_res.finish_reason == "length":
                                err_msg = (
                                    f"The call to '{fn_name}' was truncated at the token limit "
                                    f"({self.settings.max_output_tokens}). Split the code into smaller modules "
                                    "or write shorter sections per file."
                                )
                            else:
                                err_msg = "Invalid JSON arguments in tool call."
                            tool_output = json.dumps({"ok": False, "error": err_msg}, ensure_ascii=False)
                        else:
                            sig = (fn_name, json.dumps(parsed_args, sort_keys=True, ensure_ascii=False))
                            if sig == last_tool_sig:
                                repeat_count += 1
                            else:
                                last_tool_sig = sig
                                repeat_count = 0

                            if repeat_count >= 1:
                                tool_output = json.dumps(
                                    {
                                        "ok": False,
                                        "error": (
                                            "Repeated loop detected: you already executed this exact call "
                                            "and received its result. Do not repeat it; proceed to the next step or give your final answer."
                                        ),
                                    },
                                    ensure_ascii=False,
                                )
                            else:
                                tool_output = await executor.execute(fn_name, parsed_args)

                        tool_msg = self.storage.add_message(
                            session_id,
                            "tool",
                            tool_output,
                            tool_call_id=tc["id"],
                        )
                        await emit_event(
                            {
                                "type": "tool_call_finished",
                                "tool_call_id": tc["id"],
                                "name": fn_name,
                                "output": tool_output,
                                "message": tool_msg,
                            }
                        )
                        if repeat_count >= 2:
                            return await self._finalize_interrupted_turn(
                                session_id=session_id,
                                project_root=project_root,
                                session=session,
                                mode=req.mode,
                                reason="loop_detected",
                                iterations=iteration,
                                emit_event=emit_event,
                            )
                else:
                    return await self._finalize_interrupted_turn(
                        session_id=session_id,
                        project_root=project_root,
                        session=session,
                        mode=req.mode,
                        reason="max_iterations",
                        iterations=self.settings.max_iterations,
                        emit_event=emit_event,
                    )

            return {"status": "cancelled", "message": final_assistant}
        finally:
            self._running_sessions.discard(session_id)
            self._cancel_events.pop(session_id, None)
