"""Agent registry: one persistent personal agent profile per employee.

Profiles are provisioned on first use, idempotently: an
`INSERT ... ON CONFLICT (user_id) DO NOTHING` keeps exactly one row even
when two requests of the same employee arrive at once. A profile holds the
employee's own context and preferences, never a permission; its
administrative status is changed only by a Director (set_agent_status).

Audit rows record what happened and which fields changed - never the text
of the work context or the preference values.
"""
import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.audit_logger import log_event
from app.models.agent import AGENT_STATUSES, AgentProfile
from app.models.user import User

EDITABLE_FIELDS = ("display_name", "job_title", "work_context", "preferences")


class AgentProfileError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)


def _audit(actor: User, action: str, target_user_id, *, decision: str = "ALLOW", reason: str | None = None,
           extra: dict | None = None) -> None:
    log_event(user_id=actor.id, username=actor.username, role=actor.role, action=action, decision=decision,
              resource_type="agent_profile", resource_id=str(target_user_id), reason=reason, extra=extra)


def get_or_create_profile(db: Session, user: User, *, actor: User | None = None) -> AgentProfile:
    """The employee's agent profile, created on first use (idempotent and
    safe under concurrent requests). `actor`: who caused the provisioning,
    for the audit (the employee themself by default)."""
    created_id = db.execute(
        insert(AgentProfile)
        .values(id=uuid.uuid4(), user_id=user.id, display_name=(user.full_name or user.username)[:80],
                work_context="", preferences={}, learning_mode="suggest", status="active")
        .on_conflict_do_nothing(index_elements=["user_id"])
        .returning(AgentProfile.id)
    ).scalar_one_or_none()
    db.commit()
    if created_id is not None:
        _audit(actor or user, "AGENT_PROFILE_CREATED", user.id)
    profile = db.scalars(select(AgentProfile).where(AgentProfile.user_id == user.id)).one()
    db.refresh(profile)
    return profile


def update_profile(db: Session, user: User, changes: dict) -> AgentProfile:
    """Apply the employee's own edits; only EDITABLE_FIELDS ever reach here
    (schemas.agent.AgentProfileUpdate forbids anything else)."""
    unknown = set(changes) - set(EDITABLE_FIELDS)
    if unknown:  # defence in depth behind the strict schema
        raise AgentProfileError("field_not_editable", 422)
    profile = get_or_create_profile(db, user)
    if profile.status != "active":
        _audit(user, "AGENT_PROFILE_UPDATE", user.id, decision="DENY", reason="agent_suspended")
        raise AgentProfileError("agent_suspended", 409)
    changed = []
    for name in EDITABLE_FIELDS:
        if name in changes and getattr(profile, name) != changes[name]:
            setattr(profile, name, changes[name])
            changed.append(name)
    if changed:
        db.commit()
        db.refresh(profile)
        _audit(user, "AGENT_PROFILE_UPDATED", user.id, extra={"fields": changed})
    return profile


def set_agent_status(db: Session, director: User, target_user_id, status: str, reason: str | None = None) -> AgentProfile:
    """Administrative suspension or reactivation of an employee's agent.
    Director only; it reads and writes no personal content of the profile."""
    if director.role != "DIRECTOR":
        _audit(director, "AGENT_STATUS_CHANGE", target_user_id, decision="DENY", reason="director_only")
        raise AgentProfileError("director_only", 403)
    if status not in AGENT_STATUSES:
        raise AgentProfileError("invalid_status", 422)
    target = db.get(User, target_user_id)
    if target is None:
        raise AgentProfileError("user_not_found", 404)
    profile = get_or_create_profile(db, target, actor=director)
    profile.status = status
    profile.status_reason = (reason or "").strip()[:255] or None
    db.commit()
    db.refresh(profile)
    _audit(director, "AGENT_STATUS_CHANGED", target.id, extra={"status": status})
    return profile
