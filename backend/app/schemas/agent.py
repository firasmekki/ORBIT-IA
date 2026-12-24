"""ORBIT Agents API schemas. Strict: unknown fields are refused, so a client
can never send user_id, role, status, learning_mode or a permission."""
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator


def _no_control_characters(value: str, *, allow_newlines: bool) -> str:
    allowed = {"\n", "\t"} if allow_newlines else set()
    if any((ord(ch) < 32 or ord(ch) == 127) and ch not in allowed for ch in value):
        raise ValueError("Caractères de contrôle non autorisés.")
    return value


class AgentPreferences(BaseModel):
    """Bounded, known preferences - no free-form blob."""

    model_config = ConfigDict(extra="forbid")
    language: Literal["fr", "en"] | None = None
    tone: Literal["neutral", "formal", "friendly"] | None = None
    answer_length: Literal["short", "standard", "detailed"] | None = None

    @model_serializer(mode="wrap")
    def omit_unset_preferences(self, serializer: SerializerFunctionWrapHandler) -> dict:
        """Keep partial preferences sparse in API responses.

        This is intentionally scoped to this nested model: response fields
        such as AgentProfileOut.status_reason remain present when null.
        """
        return {key: value for key, value in serializer(self).items() if value is not None}


class AgentProfileUpdate(BaseModel):
    """What an employee may change on their own agent - nothing else."""

    model_config = ConfigDict(extra="forbid")
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    job_title: str | None = Field(default=None, max_length=120)
    work_context: str | None = Field(default=None, max_length=4000)
    preferences: AgentPreferences | None = None

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value):
        if value is None:
            return value
        value = _no_control_characters(value.strip(), allow_newlines=False)
        if not value:
            raise ValueError("Le nom de l'agent ne peut pas être vide.")
        return value

    @field_validator("job_title")
    @classmethod
    def clean_job_title(cls, value):
        return None if value is None else _no_control_characters(value.strip(), allow_newlines=False)

    @field_validator("work_context")
    @classmethod
    def clean_work_context(cls, value):
        return None if value is None else _no_control_characters(value.strip(), allow_newlines=True)

    @model_validator(mode="after")
    def at_least_one_explicit_value(self):
        sent = self.model_fields_set
        if not sent:
            raise ValueError("Aucune modification fournie.")
        if any(getattr(self, name) is None for name in sent):
            raise ValueError("Une valeur nulle n'est pas acceptée.")
        return self


class AgentProfileOut(BaseModel):
    id: uuid.UUID
    display_name: str
    job_title: str
    work_context: str
    preferences: AgentPreferences
    learning_mode: str
    status: str
    status_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    # Read-only context shown with the agent, never editable here: whose agent
    # it is, the departments their Grant covers, and the shared local model.
    owner_name: str
    departments: list[str]
    model: str


class SkillRequirementsOut(BaseModel):
    tools: list[str]
    departments_any: list[str]
    min_confidentiality: str | None = None


class SkillOut(BaseModel):
    id: str
    name: str
    description: str
    version: str
    category: str
    sensitivity: str
    requires: SkillRequirementsOut


class UnavailableSkillOut(SkillOut):
    # permissions | policy | catalogue | agent_suspended
    reason: str


class AgentSkillsOut(BaseModel):
    agent_status: str
    skills: list[SkillOut]
    unavailable: list[UnavailableSkillOut]


# --- B3: memory ----------------------------------------------------------------------------------

MemoryCategory = Literal[
    "professional_context", "preferences", "work_knowledge", "validated_workflows", "instructions", "project_context",
]


class MemoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: MemoryCategory
    content: str = Field(min_length=1, max_length=2000)


class MemoryEdit(BaseModel):
    """Approve (optionally corrected) or edit: never a status, an owner or a version."""

    model_config = ConfigDict(extra="forbid")
    category: MemoryCategory | None = None
    content: str | None = Field(default=None, min_length=1, max_length=2000)


class MemoryApprove(MemoryEdit):
    """Approve a proposal; `replaces`: the owner's active memories it supersedes."""

    replaces: list[uuid.UUID] | None = Field(default=None, max_length=10)


class MemorySimilarOut(BaseModel):
    id: uuid.UUID
    content: str


class MemoryOut(BaseModel):
    id: uuid.UUID
    category: str
    status: str
    origin: str
    reason: str | None = None
    content: str
    version: int
    created_at: datetime
    updated_at: datetime
    decided_at: datetime | None = None
    # On a proposal: the owner's active memories that look like the same
    # information (app/orbit_agents/memory.py::similar_active_memories).
    similar: list[MemorySimilarOut] = []


class MemoryVersionOut(BaseModel):
    version: int
    content: str
    author: str
    created_at: datetime


# --- B4: missions --------------------------------------------------------------------------------

class MissionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: str = Field(min_length=1, max_length=4000)
    playbook_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None


class MissionStepOut(BaseModel):
    title: str
    skill_id: str
    description: str


class MissionEventOut(BaseModel):
    kind: str
    detail: dict
    created_at: datetime


class MissionSourceOut(BaseModel):
    title: str | None = None
    document_id: str | None = None
    page: int | None = None
    relative_path: str | None = None
    # The excerpt's number in the report ([ref]) and what the report did with
    # it (app/orbit_agents/mission_sources.py). None on missions completed
    # before this check existed: never shown as verified.
    ref: int | None = None
    status: Literal["verified", "cited_unverified", "consulted"] | None = None


class MissionOut(BaseModel):
    id: uuid.UUID
    title: str
    request: str
    plan: list[MissionStepOut]
    skills: list[str]
    status: str
    playbook_id: uuid.UUID | None = None
    result: str | None = None
    sources: list[MissionSourceOut]
    error: str | None = None
    attempts: int
    cancel_requested: bool
    created_at: datetime
    approved_at: datetime | None = None
    finished_at: datetime | None = None
    events: list[MissionEventOut] | None = None


# --- B5: playbooks -------------------------------------------------------------------------------

class PlaybookEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=2000)


class PlaybookOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str
    steps: list[MissionStepOut]
    skills: list[str]
    references: list[dict]
    origin: str
    status: str
    version: int
    created_at: datetime
    updated_at: datetime


class ActivityItemOut(BaseModel):
    kind: str
    label: str
    status: str | None = None
    target: str
    target_id: uuid.UUID
    created_at: datetime


class ActivityOut(BaseModel):
    pending_memories: int
    pending_playbooks: int
    draft_missions: int
    items: list[ActivityItemOut]


# --- B7: Director control center (counts and policies only - no personal content) -------------

class SkillPolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["global", "role", "user"]
    principal: str | None = Field(default=None, max_length=64)
    skill_id: str = Field(min_length=1, max_length=64)
    enabled: bool
    reason: str | None = Field(default=None, max_length=255)


class SkillPolicyOut(BaseModel):
    scope: str
    principal: str
    skill_id: str
    enabled: bool
    reason: str | None = None
    updated_at: datetime


class CatalogueOut(BaseModel):
    skills: list[SkillOut]
    policies: list[SkillPolicyOut]


class AgentStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "suspended"]
    reason: str | None = Field(default=None, max_length=255)


class AdminAgentOut(BaseModel):
    """What a Director sees of an employee's agent: who, and its state."""

    user_id: uuid.UUID
    full_name: str
    role: str
    agent_status: str  # active | suspended | not_created
    status_reason: str | None = None


class AgentStatsOut(BaseModel):
    profiles: dict[str, int]
    missions: dict[str, int]
    memories: dict[str, int]
    playbooks: dict[str, int]


class AgentAuditOut(BaseModel):
    """A governance event of the agents (never a memory or mission content)."""

    created_at: datetime
    username: str | None = None
    role: str | None = None
    action: str
    decision: str
    reason: str | None = None
    resource_type: str | None = None
    # Whose agent, or which role/employee a restriction targets - a name, never an id.
    target: str | None = None
    detail: dict
