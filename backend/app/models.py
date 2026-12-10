"""Pydantic v2 schemas for REST API and WebSocket events."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


ReasoningEffort = Literal["off", "low", "high", "xhigh"]
AgentMode = Literal["plan", "execute"]
DiffPolicy = Literal["ask", "auto"]
DecisionType = Literal["approve", "reject"]


class ProjectCreate(BaseModel):
    root_path: str
    name: str | None = None


class ProjectOut(BaseModel):
    id: str
    name: str
    root_path: str
    git: dict[str, Any] = Field(default_factory=dict)
    created_at: str
    updated_at: str


class SessionCreate(BaseModel):
    title: str = "New session"
    mode: AgentMode = "execute"
    reasoning_effort: ReasoningEffort = "low"


class SessionOut(BaseModel):
    id: str
    project_id: str
    title: str
    mode: AgentMode
    reasoning_effort: ReasoningEffort
    total_prompt_tokens: int
    total_completion_tokens: int
    compacted_summary: str | None = None
    created_at: str
    updated_at: str


class MessageOut(BaseModel):
    id: str
    session_id: str
    role: str
    content: str | None = None
    reasoning_content: str | None = None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None
    attachments: list[str] = Field(default_factory=list)
    usage: dict[str, Any] | None = None
    created_at: str


class AttachmentOut(BaseModel):
    id: str
    project_id: str
    kind: Literal["image", "video"]
    original_filename: str
    frame_count: int
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class DiffProposalOut(BaseModel):
    id: str
    session_id: str
    project_id: str
    rel_path: str
    diff_text: str
    existed_before: bool
    status: str
    created_at: str
    resolved_at: str | None = None


class CommandApprovalOut(BaseModel):
    id: str
    session_id: str
    project_id: str
    command: str
    cwd_rel: str
    status: str
    exit_code: int | None = None
    stdout: str | None = None
    stderr: str | None = None
    created_at: str
    resolved_at: str | None = None


class ArtifactOut(BaseModel):
    id: str
    session_id: str
    project_id: str
    filename: str
    title: str
    content: str
    created_at: str


class DecisionIn(BaseModel):
    decision: DecisionType


class ChatTurnRequest(BaseModel):
    content: str
    mode: AgentMode = "execute"
    reasoning_effort: ReasoningEffort = "low"
    diff_policy: DiffPolicy = "ask"
    auto_approve_readonly_cmds: bool = True
    attachments: list[str] = Field(default_factory=list)


class TelemetryOut(BaseModel):
    llama_server_online: bool
    llama_is_processing: bool = False
    llama_base_url: str
    vram_used_mib: int | None = None
    vram_free_mib: int | None = None
    vram_total_mib: int | None = None
    ram_used_gb: float
    ram_available_gb: float
    ram_total_gb: float
    ctx_size: int
    last_gen_tps: float | None = None
    last_prompt_tps: float | None = None
    active_model: str | None = None
    n_cpu_moe: int | None = None
    mtp_enabled: bool | None = None
