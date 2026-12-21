"""ORBIT Agents - the employee's own agent. Every route works on the
authenticated user only: there is no user id in any path, query or body, so
no client value can select another employee's agent (a Director included)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.orbit_agents.profiles import AgentProfileError, get_or_create_profile, update_profile
from app.orbit_agents.skills import effective_skills
from app.schemas.agent import AgentProfileOut, AgentProfileUpdate, AgentSkillsOut

router = APIRouter(prefix="/api/agents", tags=["agents"])

_MESSAGES = {
    "agent_suspended": "Votre agent est suspendu par l'administration : son profil ne peut pas être modifié.",
    "field_not_editable": "Ce champ ne peut pas être modifié.",
}


def _out(profile) -> AgentProfileOut:
    return AgentProfileOut(id=profile.id, display_name=profile.display_name, work_context=profile.work_context,
                           preferences=profile.preferences or {}, learning_mode=profile.learning_mode,
                           status=profile.status, status_reason=profile.status_reason,
                           created_at=profile.created_at, updated_at=profile.updated_at)


@router.get("/me", response_model=AgentProfileOut)
def get_my_agent(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> AgentProfileOut:
    return _out(get_or_create_profile(db, user))


@router.put("/me", response_model=AgentProfileOut)
def update_my_agent(payload: AgentProfileUpdate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> AgentProfileOut:
    changes = payload.model_dump(exclude_unset=True)
    if "preferences" in changes:
        changes["preferences"] = payload.preferences.model_dump(exclude_none=True)
    try:
        return _out(update_profile(db, user, changes))
    except AgentProfileError as error:
        raise HTTPException(status_code=error.status, detail=_MESSAGES.get(error.code, "Modification refusée.")) from None


@router.get("/me/skills", response_model=AgentSkillsOut)
def my_skills(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> AgentSkillsOut:
    """Recomputed on every call from the current Grant and Director policies."""
    profile = get_or_create_profile(db, user)
    return AgentSkillsOut(agent_status=profile.status, **effective_skills(db, user, profile))
