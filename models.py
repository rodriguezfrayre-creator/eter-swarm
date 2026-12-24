"""Pydantic request schemas for .eter Swarm HTTP endpoints."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

import agent_registry
import attachments


class SlotUpdateReq(BaseModel):
    name: str | None = None
    handle: str | None = None
    role: str | None = None
    specialty: str | None = None
    model: str | None = None
    effort: str | None = None
    sandbox: str | None = None
    accent: str | None = None
    reserved: bool | None = None


class BrandingReq(BaseModel):
    app_name: str | None = None
    app_subtitle: str | None = None
    user_name: str | None = None
    supervisor_name: str | None = None
    supervisor_handle: str | None = None


class ApplyPatchReq(BaseModel):
    commit_message: str | None = None


class KanbanCreateReq(BaseModel):
    title: str = Field(..., min_length=1)
    prompt: str = Field(..., min_length=1)
    slot_id: int = 1
    depends_on: str = ""
    cwd: str | None = None
    use_worktree: bool = True


class KanbanPatchReq(BaseModel):
    column_name: str | None = None
    slot_id: int | None = None
    depends_on: str | None = None
    title: str | None = None
    prompt: str | None = None


class ProjectCreateReq(BaseModel):
    name: str = Field(..., min_length=1)
    cwd: str = Field(..., min_length=1)
    quality_gates: list[str] = Field(default_factory=list)
    inject_context: bool = True
    create_dir: bool = True


class ProjectPatchReq(BaseModel):
    name: str | None = None
    cwd: str | None = None
    quality_gates: list[str] | None = None
    inject_context: bool | None = None


class DocWriteReq(BaseModel):
    doc_name: str = Field(..., min_length=1)
    content: str


AttachmentKey = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


class ChatReq(BaseModel):
    chat_model: str | None = Field(default=None, min_length=1, max_length=160)
    chat_effort: str | None = Field(default=None, min_length=1, max_length=40)
    agent_id: agent_registry.AgentId | None = None
    model_config = {"extra": "forbid", "strict": True}
    project_id: str | None = None
    message: str = Field(..., min_length=1, max_length=100000)
    action: Literal["message", "approve"] = "message"
    mode: Literal["chat", "agent"] = "agent"
    thread_id: str = "main"
    plan_id: str | None = None
    revision: int | None = Field(default=None, ge=1)
    allow_write: bool = False
    allow_network: bool = False
    allow_admin: bool = False
    images: list[str] = Field(default_factory=list, max_length=8)
    attachment_ids: list[AttachmentKey] = Field(default_factory=list, max_length=attachments.MAX_FILES)
    send_key: AttachmentKey | None = None


class CancelReq(BaseModel):
    project_id: str


class GeminiKeyReq(BaseModel):
    api_key: str = ""
    model: str = "gemini-2.5-flash"


class KnowledgeCreateReq(BaseModel):
    topic: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    sources: list[dict[str, str]] = Field(default_factory=list)
    tags: str = "manual"
    origin: str = "user-pin"


class KnowledgeLearnReq(BaseModel):
    topic: str = Field(..., min_length=2)


class PinDecisionReq(BaseModel):
    title: str = "Decisión de Chat"
    content: str = Field(..., min_length=1)


class PreviewStartReq(BaseModel):
    command: str | None = None


class CustomThemeReq(BaseModel):
    overrides: dict[str, str] = Field(default_factory=dict)


class SettingsReq(BaseModel):
    theme: str | None = None
    default_cwd: str | None = None
    quality_gates: list[str] | None = None
    opencode_go_monthly_usd: float | None = None


class MissionActionReq(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    project_id: str
    thread_id: str
    plan_id: str
    revision: int = Field(ge=1)


class ClaudeIdentityReq(BaseModel):
    model_config = {"extra": "forbid", "strict": True, "str_strip_whitespace": True}
    name: str = Field(min_length=1, max_length=80)
    handle: str = Field(min_length=1, max_length=65)
    role: str = Field(min_length=1, max_length=140)
