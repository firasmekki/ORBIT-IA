"""Director restrictions on skills (agent_skill_policies).

Restrict only: `enabled = false` removes a skill globally, for a role or for
one user; `enabled = true` records that no restriction applies at that
scope but never re-enables a skill disabled at another matching scope, and
never adds anything the employee's Grant does not allow (skills.py does not
read `enabled = true` rows at all). One row per (scope, principal, skill).
"""
import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.audit_logger import log_event
from app.models.agent import GLOBAL_PRINCIPAL, SKILL_POLICY_SCOPES, AgentSkillPolicy
from app.models.user import ROLES, User
from app.orbit_agents.skills import SKILLS_BY_ID


class SkillPolicyError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)


def set_skill_policy(db: Session, director: User, *, scope: str, skill_id: str, enabled: bool,
                     principal: str | None = None, reason: str | None = None) -> AgentSkillPolicy:
    if director.role != "DIRECTOR":
        log_event(user_id=director.id, username=director.username, role=director.role,
                  action="AGENT_SKILL_POLICY_SET", decision="DENY", resource_type="agent_skill_policy",
                  resource_id=skill_id[:128], reason="director_only")
        raise SkillPolicyError("director_only", 403)
    if skill_id not in SKILLS_BY_ID:
        raise SkillPolicyError("unknown_skill", 422)
    if scope not in SKILL_POLICY_SCOPES:
        raise SkillPolicyError("unknown_scope", 422)
    target_user_id = None
    if scope == "global":
        principal = GLOBAL_PRINCIPAL
    elif scope == "role":
        if principal not in ROLES:
            raise SkillPolicyError("unknown_role", 422)
    else:
        try:
            target_user_id = uuid.UUID(str(principal))
        except ValueError:
            raise SkillPolicyError("user_not_found", 404) from None
        if db.get(User, target_user_id) is None:
            raise SkillPolicyError("user_not_found", 404)
        principal = str(target_user_id)
    reason = (reason or "").strip()[:255] or None
    db.execute(
        insert(AgentSkillPolicy)
        .values(id=uuid.uuid4(), scope=scope, principal=principal, target_user_id=target_user_id,
                skill_id=skill_id, enabled=enabled, set_by=director.id, reason=reason)
        .on_conflict_do_update(
            constraint="uq_agent_skill_policies_scope_principal_skill",
            set_={"enabled": enabled, "set_by": director.id, "reason": reason, "updated_at": func.now()},
        )
    )
    db.commit()
    log_event(user_id=director.id, username=director.username, role=director.role,
              action="AGENT_SKILL_POLICY_SET", decision="ALLOW", resource_type="agent_skill_policy",
              resource_id=skill_id, reason=scope,
              extra={"scope": scope, "principal": principal, "skill_id": skill_id, "enabled": enabled})
    return db.scalars(select(AgentSkillPolicy).where(
        AgentSkillPolicy.scope == scope, AgentSkillPolicy.principal == principal,
        AgentSkillPolicy.skill_id == skill_id)).one()
