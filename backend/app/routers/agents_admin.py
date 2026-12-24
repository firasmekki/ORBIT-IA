"""ORBIT Agents - the Director's control center (Settings › Agents).

What a Director can do: see the skill catalogue, restrict skills (globally,
by role, by user), suspend or reactivate an employee's agent, and read
aggregate counts. What a Director cannot do here: read an employee's agent
context, memories, missions, results or conversations - no route returns
them, and restrictions can only remove a skill, never add one beyond the
employee's Grant (app/orbit_agents/skills.py).
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_role
from app.models.agent import AgentPlaybook, AgentProfile, AgentSkillPolicy
from app.models.audit import AuditLog
from app.models.user import User
from app.orbit_agents.memory import count_memories
from app.orbit_agents.missions import mission_counts
from app.orbit_agents.policies import SkillPolicyError, set_skill_policy
from app.orbit_agents.profiles import AgentProfileError, set_agent_status
from app.orbit_agents.skills import SKILLS
from app.schemas.agent import (
    AdminAgentOut,
    AgentAuditOut,
    AgentStatsOut,
    AgentStatusIn,
    CatalogueOut,
    SkillPolicyIn,
    SkillPolicyOut,
)

router = APIRouter(prefix="/api/admin/agents", tags=["agents-admin"])

_ERRORS = {
    "unknown_skill": "Compétence inconnue.",
    "unknown_scope": "Portée inconnue.",
    "unknown_role": "Rôle inconnu.",
    "user_not_found": "Utilisateur introuvable.",
    "invalid_status": "Statut inconnu.",
    "director_only": "Réservé au rôle Directeur.",
}


@router.get("/catalogue", response_model=CatalogueOut)
def catalogue(db: Session = Depends(get_db), _director: User = Depends(require_role("DIRECTOR"))) -> CatalogueOut:
    policies = db.scalars(select(AgentSkillPolicy).order_by(AgentSkillPolicy.skill_id, AgentSkillPolicy.scope)).all()
    return CatalogueOut(
        skills=[s.public() for s in SKILLS],
        policies=[SkillPolicyOut(scope=p.scope, principal=p.principal, skill_id=p.skill_id, enabled=p.enabled,
                                 reason=p.reason, updated_at=p.updated_at) for p in policies],
    )


@router.put("/policies", response_model=SkillPolicyOut)
def put_policy(payload: SkillPolicyIn, db: Session = Depends(get_db),
               director: User = Depends(require_role("DIRECTOR"))) -> SkillPolicyOut:
    try:
        policy = set_skill_policy(db, director, scope=payload.scope, skill_id=payload.skill_id, enabled=payload.enabled,
                                  principal=payload.principal, reason=payload.reason)
    except SkillPolicyError as error:
        raise HTTPException(status_code=error.status, detail=_ERRORS.get(error.code, "Restriction refusée.")) from None
    return SkillPolicyOut(scope=policy.scope, principal=policy.principal, skill_id=policy.skill_id,
                          enabled=policy.enabled, reason=policy.reason, updated_at=policy.updated_at)


@router.get("", response_model=list[AdminAgentOut])
def agents(db: Session = Depends(get_db), _director: User = Depends(require_role("DIRECTOR"))) -> list[AdminAgentOut]:
    """Who has an agent and in which state - never its content."""
    rows = db.execute(
        select(User.id, User.full_name, User.username, User.role, AgentProfile.status, AgentProfile.status_reason)
        .outerjoin(AgentProfile, AgentProfile.user_id == User.id)
        .order_by(User.full_name)
    ).all()
    return [AdminAgentOut(user_id=r.id, full_name=r.full_name or r.username, role=r.role,
                          agent_status=r.status or "not_created", status_reason=r.status_reason) for r in rows]


@router.post("/{user_id}/status", response_model=AdminAgentOut)
def change_status(user_id: uuid.UUID, payload: AgentStatusIn, db: Session = Depends(get_db),
                  director: User = Depends(require_role("DIRECTOR"))) -> AdminAgentOut:
    try:
        profile = set_agent_status(db, director, user_id, payload.status, payload.reason)
    except AgentProfileError as error:
        raise HTTPException(status_code=error.status, detail=_ERRORS.get(error.code, "Changement refusé.")) from None
    target = db.get(User, user_id)
    return AdminAgentOut(user_id=target.id, full_name=target.full_name or target.username, role=target.role,
                         agent_status=profile.status, status_reason=profile.status_reason)


@router.get("/stats", response_model=AgentStatsOut)
def stats(db: Session = Depends(get_db), _director: User = Depends(require_role("DIRECTOR"))) -> AgentStatsOut:
    """Counts by state across the organisation - no owner, no content."""
    profiles = dict(db.execute(select(AgentProfile.status, func.count()).group_by(AgentProfile.status)).all())
    playbooks = dict(db.execute(select(AgentPlaybook.status, func.count()).group_by(AgentPlaybook.status)).all())
    return AgentStatsOut(profiles=profiles, missions=mission_counts(db), memories=count_memories(db), playbooks=playbooks)


AGENT_RESOURCES = ("agent_profile", "agent_skill_policy", "agent_memory", "agent_mission", "agent_playbook")
GOVERNANCE_ACTIONS = ("AGENT_SKILL_POLICY_SET", "AGENT_STATUS_CHANGED", "AGENT_PROFILE_CREATED")
# Only these extra fields are shown: settings of a restriction or a status -
# never a category, a version or anything describing an employee's content.
GOVERNANCE_DETAIL = ("scope", "skill_id", "enabled", "status")


@router.get("/audit", response_model=list[AgentAuditOut])
def governance_audit(limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db),
                     _director: User = Depends(require_role("DIRECTOR"))) -> list[AgentAuditOut]:
    """Governance events of the agents: restrictions set, agents created or
    suspended, and every refusal on an agent resource. An employee's own
    activity (memories, missions) is not listed; the full log stays in
    Journal d'audit, whose rows never hold that content either."""
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.resource_type.in_(AGENT_RESOURCES),
               or_(AuditLog.action.in_(GOVERNANCE_ACTIONS), AuditLog.decision == "DENY"))
        .order_by(AuditLog.created_at.desc()).limit(limit)
    ).all()
    targets = {r.id: _governance_target(r) for r in rows}
    user_ids = {t for t in targets.values() if isinstance(t, uuid.UUID)}
    names = dict(db.execute(select(User.id, func.coalesce(User.full_name, User.username))
                            .where(User.id.in_(user_ids))).all()) if user_ids else {}
    return [AgentAuditOut(created_at=r.created_at, username=r.username, role=r.role, action=r.action,
                          decision=r.decision, reason=r.reason, resource_type=r.resource_type,
                          target=names.get(targets[r.id]) if isinstance(targets[r.id], uuid.UUID) else targets[r.id],
                          detail={k: v for k, v in (r.extra or {}).items() if k in GOVERNANCE_DETAIL})
            for r in rows]


def _governance_target(row: AuditLog) -> uuid.UUID | str | None:
    """Whom a governance event concerns: the employee whose agent changed
    state, or the role/employee a restriction applies to. Returned as a name,
    never as an id."""
    extra = row.extra or {}
    if row.resource_type == "agent_profile":
        candidate = row.resource_id
    elif row.resource_type == "agent_skill_policy" and extra.get("scope") == "role":
        return extra.get("principal")
    elif row.resource_type == "agent_skill_policy" and extra.get("scope") == "user":
        candidate = extra.get("principal")
    else:
        return None
    try:
        return uuid.UUID(str(candidate))
    except ValueError:
        return None
