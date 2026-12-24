"""ORBIT Agents: one logical personal agent per employee, and the Director's
skill restrictions.

The agent is configuration, not a process: every agent uses the shared
engine (the same local model, the same MCP tools, the same Grant). Nothing
here stores a permission - what an agent may do is always recomputed from
the employee's current Grant (app/orbit_agents/skills.py).
"""
import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import get_settings
from app.core.database import Base

settings = get_settings()

AGENT_STATUSES = ("active", "suspended")
LEARNING_MODES = ("suggest",)  # V1: the agent proposes, the employee validates
SKILL_POLICY_SCOPES = ("global", "role", "user")
GLOBAL_PRINCIPAL = "*"


class AgentProfile(Base):
    __tablename__ = "agent_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_agent_profiles_user_id"),
        CheckConstraint("status IN ('active', 'suspended')", name="ck_agent_profiles_status"),
        CheckConstraint("learning_mode IN ('suggest')", name="ck_agent_profiles_learning_mode"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # One agent per employee; deleting the user (admin, hard delete) deletes it.
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    # The employee's own job title ("Ingénieur études électriques") - a
    # description for the agent, never a permission (the department and
    # levels always come from the Grant).
    job_title: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    # The employee's own description of their work (free text they control).
    work_context: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    # Validated, bounded preferences (schemas/agent.py AgentPreferences).
    preferences: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    learning_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="suggest", server_default="suggest")
    # Administrative state: only the Director changes it (orbit_agents.profiles.set_agent_status).
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    status_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AgentSkillPolicy(Base):
    """A Director's restriction of one skill, globally, for a role or for one
    user. Only `enabled = false` has an effect: a policy can remove a skill,
    never add one, and a disabled skill at any matching scope stays disabled
    whatever another scope says."""

    __tablename__ = "agent_skill_policies"
    __table_args__ = (
        UniqueConstraint("scope", "principal", "skill_id", name="uq_agent_skill_policies_scope_principal_skill"),
        CheckConstraint("scope IN ('global', 'role', 'user')", name="ck_agent_skill_policies_scope"),
        CheckConstraint(
            "(scope = 'global' AND principal = '*' AND target_user_id IS NULL) "
            "OR (scope = 'role' AND principal <> '*' AND target_user_id IS NULL) "
            "OR (scope = 'user' AND target_user_id IS NOT NULL AND principal = target_user_id::text)",
            name="ck_agent_skill_policies_principal",
        ),
        Index("ix_agent_skill_policies_skill", "skill_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    # "*" (global), a role name, or the user's id as text (user scope).
    principal: Mapped[str] = mapped_column(String(64), nullable=False)
    # User scope only: removing the user removes their policies.
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    skill_id: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(nullable=False)
    set_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# --- B3: personal memory -------------------------------------------------------------------------

MEMORY_CATEGORIES = (
    "professional_context", "preferences", "work_knowledge", "validated_workflows", "instructions", "project_context",
)
# proposed: the agent suggested it, its owner has not decided - never used.
# active: validated by its owner - the only state the agent ever reads.
# rejected: refused by its owner - kept so the agent does not propose it again.
MEMORY_STATUSES = ("proposed", "active", "rejected")


class AgentMemory(Base):
    """One thing the employee's agent may remember. Strictly private to its
    owner: no route takes another user's id, a Director included."""

    __tablename__ = "agent_memories"
    __table_args__ = (
        CheckConstraint(
            "category IN ('professional_context', 'preferences', 'work_knowledge', 'validated_workflows', "
            "'instructions', 'project_context')",
            name="ck_agent_memories_category",
        ),
        CheckConstraint("status IN ('proposed', 'active', 'rejected')", name="ck_agent_memories_status"),
        CheckConstraint("origin IN ('agent', 'user')", name="ck_agent_memories_origin"),
        Index("ix_agent_memories_user_status", "user_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    # Who wrote the first version: the agent (a proposal) or the employee.
    origin: Mapped[str] = mapped_column(String(8), nullable=False)
    # Why the agent proposed it (shown to the owner when reviewing).
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentMemoryVersion(Base):
    """Every text a memory ever had. Editing a validated memory adds a
    version; the memory points at its current one."""

    __tablename__ = "agent_memory_versions"
    __table_args__ = (UniqueConstraint("memory_id", "version", name="uq_agent_memory_versions_memory_version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    memory_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_memories.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Embedding of the content (existing embedding model); None while the
    # embedding service is unavailable - retrieval then falls back to words.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(settings.embedding_dim), nullable=True)
    author: Mapped[str] = mapped_column(String(8), nullable=False)  # agent | user
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


# --- B5: playbooks (validated workflows) -----------------------------------------------------------

PLAYBOOK_STATUSES = ("proposed", "validated", "archived")


class AgentPlaybook(Base):
    """A reusable workflow of one employee. Only `validated` ones can be
    reused; their skills are re-checked against the Grant on every use."""

    __tablename__ = "agent_playbooks"
    __table_args__ = (
        CheckConstraint("status IN ('proposed', 'validated', 'archived')", name="ck_agent_playbooks_status"),
        Index("ix_agent_playbooks_user_status", "user_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    steps: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    skills: Mapped[list[str]] = mapped_column(ARRAY(String(64)), nullable=False, default=list, server_default=text("'{}'"))
    # Documents the completed missions relied on (titles only, never content).
    references: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    source_mission_ids: Mapped[list[str]] = mapped_column(
        ARRAY(String(36)), nullable=False, default=list, server_default=text("'{}'")
    )
    origin: Mapped[str] = mapped_column(String(8), nullable=False)  # agent | user
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# --- B4: missions (persistent tasks) ---------------------------------------------------------------

# draft: plan proposed, waiting for its owner. queued: approved, waiting for
# the worker. running: claimed under a lease. Then completed / failed /
# cancelled. Nothing runs before the owner approves the plan.
MISSION_STATUSES = ("draft", "queued", "running", "completed", "failed", "cancelled")
MISSION_FINAL = ("completed", "failed", "cancelled")


class AgentMission(Base):
    __tablename__ = "agent_missions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_agent_missions_status",
        ),
        # One mission per client retry of the same request.
        UniqueConstraint("user_id", "idempotency_key", name="uq_agent_missions_user_idempotency"),
        Index("ix_agent_missions_queue", "status", "lease_expires_at"),
        Index("ix_agent_missions_user", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    request: Mapped[str] = mapped_column(Text, nullable=False)
    # [{"title", "skill_id", "description"}] - proposed by the model,
    # validated against the effective skills, approved by the owner.
    plan: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    skills: Mapped[list[str]] = mapped_column(ARRAY(String(64)), nullable=False, default=list, server_default=text("'{}'"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", server_default="draft")
    playbook_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_playbooks.id", ondelete="SET NULL"), nullable=True
    )
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    sources: Mapped[list] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cancel_requested: Mapped[bool] = mapped_column(nullable=False, default=False, server_default=text("false"))
    lease_owner: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentMissionEvent(Base):
    """What happened to a mission, in order (shown as its activity)."""

    __tablename__ = "agent_mission_events"
    __table_args__ = (Index("ix_agent_mission_events_mission", "mission_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agent_missions.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
