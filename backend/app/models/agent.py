"""ORBIT Agents: one logical personal agent per employee, and the Director's
skill restrictions.

The agent is configuration, not a process: every agent uses the shared
engine (the same local model, the same MCP tools, the same Grant). Nothing
here stores a permission - what an agent may do is always recomputed from
the employee's current Grant (app/orbit_agents/skills.py).
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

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
