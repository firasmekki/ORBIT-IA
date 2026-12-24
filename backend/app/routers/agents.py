"""ORBIT Agents - the employee's own agent. Every route works on the
authenticated user only: there is no user id in any path, query or body, so
no client value can select another employee's agent (a Director included).
A memory, mission or playbook id in a path only ever designates one of the
caller's own rows - anyone else's answers 404, like a missing one."""
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.agent import AgentMemory, AgentMission, AgentMissionEvent, AgentPlaybook
from app.models.user import User
from app.orbit_agents import memory as memory_engine
from app.orbit_agents import missions as mission_engine
from app.orbit_agents import playbooks as playbook_engine
from app.orbit_agents.profiles import AgentProfileError, get_or_create_profile, update_profile
from app.orbit_agents.skills import effective_skills
from app.policy.rules import resolve_effective_grant
from app.schemas.agent import (
    ActivityOut,
    AgentProfileOut,
    AgentProfileUpdate,
    AgentSkillsOut,
    MemoryCreate,
    MemoryApprove,
    MemoryEdit,
    MemoryOut,
    MemoryVersionOut,
    MissionCreate,
    MissionOut,
    PlaybookEdit,
    PlaybookOut,
)

router = APIRouter(prefix="/api/agents", tags=["agents"])

_MESSAGES = {
    "agent_suspended": "Votre agent est suspendu par l'administration.",
    "field_not_editable": "Ce champ ne peut pas être modifié.",
    "not_found": "Élément introuvable.",
    "not_a_proposal": "Cet élément n'est plus en attente de votre décision.",
    "not_active": "Seule une mémoire validée peut être modifiée.",
    "empty_content": "Le texte ne peut pas être vide.",
    "content_too_long": "Le texte est trop long (2 000 caractères au maximum).",
    "control_characters": "Le texte contient des caractères non autorisés.",
    "unknown_category": "Catégorie inconnue.",
    "invalid_request": "La demande est vide ou trop longue (4 000 caractères au maximum).",
    "no_skills": "Aucune compétence n'est disponible pour votre rôle.",
    "skills_unavailable": "Ce plan utilise une compétence qui ne vous est plus accordée.",
    "planner_unavailable": "Le modèle IA local n'est pas disponible pour préparer le plan. Réessayez dans un instant.",
    "invalid_plan": "Le plan proposé n'était pas valide. Reformulez la mission plus précisément.",
    "not_a_draft": "Ce plan a déjà été traité.",
    "already_finished": "Cette mission est déjà terminée.",
    "playbook_not_found": "Processus introuvable.",
    "playbook_not_validated": "Ce processus n'a pas été validé : il ne peut pas être réutilisé.",
    "mission_not_found": "Mission introuvable.",
    "mission_not_completed": "Seule une mission terminée peut devenir un processus.",
    "not_validated": "Seul un processus validé peut être modifié.",
}


def _fail(error) -> HTTPException:
    return HTTPException(status_code=error.status, detail=_MESSAGES.get(error.code, "Opération refusée."))


def _out(profile, user: User) -> AgentProfileOut:
    grant = resolve_effective_grant(user)
    return AgentProfileOut(id=profile.id, display_name=profile.display_name, job_title=profile.job_title or "",
                           work_context=profile.work_context, preferences=profile.preferences or {},
                           learning_mode=profile.learning_mode, status=profile.status,
                           status_reason=profile.status_reason, created_at=profile.created_at,
                           updated_at=profile.updated_at, owner_name=user.full_name or user.username,
                           departments=sorted(grant.departments) if grant else [],
                           model=get_settings().llm_display_name)


@router.get("/me", response_model=AgentProfileOut)
def get_my_agent(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> AgentProfileOut:
    return _out(get_or_create_profile(db, user), user)


@router.put("/me", response_model=AgentProfileOut)
def update_my_agent(payload: AgentProfileUpdate, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> AgentProfileOut:
    changes = payload.model_dump(exclude_unset=True)
    if "preferences" in changes:
        changes["preferences"] = payload.preferences.model_dump(exclude_none=True)
    try:
        return _out(update_profile(db, user, changes), user)
    except AgentProfileError as error:
        if error.code == "agent_suspended":
            raise HTTPException(status_code=error.status, detail="Votre agent est suspendu par l'administration : "
                                "son profil ne peut pas être modifié.") from None
        raise _fail(error) from None


@router.get("/me/skills", response_model=AgentSkillsOut)
def my_skills(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> AgentSkillsOut:
    """Recomputed on every call from the current Grant and Director policies."""
    profile = get_or_create_profile(db, user)
    return AgentSkillsOut(agent_status=profile.status, **effective_skills(db, user, profile))


# --- B3: memory --------------------------------------------------------------------------------------

@router.get("/me/memories", response_model=list[MemoryOut])
def my_memories(status: str | None = Query(default=None, pattern="^(proposed|active|rejected)$"),
                db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[MemoryOut]:
    return [MemoryOut(**m) for m in memory_engine.list_memories(db, user, status)]


@router.post("/me/memories", response_model=MemoryOut, status_code=201)
def add_memory(payload: MemoryCreate, db: Session = Depends(get_db),
               user: User = Depends(get_current_user)) -> MemoryOut:
    try:
        memory = memory_engine.create_memory(db, user, category=payload.category, content=payload.content)
        return MemoryOut(**memory_engine.get_memory(db, user, memory.id))
    except memory_engine.AgentMemoryError as error:
        raise _fail(error) from None


@router.get("/me/memories/{memory_id}/versions", response_model=list[MemoryVersionOut])
def memory_history(memory_id: uuid.UUID, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)) -> list[MemoryVersionOut]:
    try:
        return [MemoryVersionOut(**v) for v in memory_engine.memory_versions(db, user, memory_id)]
    except memory_engine.AgentMemoryError as error:
        raise _fail(error) from None


@router.patch("/me/memories/{memory_id}", response_model=MemoryOut)
def edit_memory(memory_id: uuid.UUID, payload: MemoryEdit, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)) -> MemoryOut:
    try:
        memory_engine.update_memory(db, user, memory_id, content=payload.content, category=payload.category)
        return MemoryOut(**memory_engine.get_memory(db, user, memory_id))
    except memory_engine.AgentMemoryError as error:
        raise _fail(error) from None


@router.post("/me/memories/{memory_id}/approve", response_model=MemoryOut)
def approve_memory(memory_id: uuid.UUID, payload: MemoryApprove | None = None, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)) -> MemoryOut:
    """The owner's validation - the only way a proposal becomes active."""
    payload = payload or MemoryApprove()
    try:
        memory_engine.approve_memory(db, user, memory_id, content=payload.content, category=payload.category,
                                     replaces=payload.replaces)
        return MemoryOut(**memory_engine.get_memory(db, user, memory_id))
    except memory_engine.AgentMemoryError as error:
        raise _fail(error) from None


@router.post("/me/memories/{memory_id}/reject", response_model=MemoryOut)
def reject_memory(memory_id: uuid.UUID, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> MemoryOut:
    try:
        memory_engine.reject_memory(db, user, memory_id)
        return MemoryOut(**memory_engine.get_memory(db, user, memory_id))
    except memory_engine.AgentMemoryError as error:
        raise _fail(error) from None


@router.delete("/me/memories/{memory_id}", status_code=204)
def remove_memory(memory_id: uuid.UUID, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> Response:
    try:
        memory_engine.delete_memory(db, user, memory_id)
    except memory_engine.AgentMemoryError as error:
        raise _fail(error) from None
    return Response(status_code=204)


# --- B4: missions ------------------------------------------------------------------------------------

def _mission_out(mission: AgentMission, events=None) -> MissionOut:
    return MissionOut(
        id=mission.id, title=mission.title, request=mission.request, plan=mission.plan, skills=list(mission.skills),
        status=mission.status, playbook_id=mission.playbook_id, result=mission.result, sources=mission.sources or [],
        error=mission.error, attempts=mission.attempts, cancel_requested=mission.cancel_requested,
        created_at=mission.created_at, approved_at=mission.approved_at, finished_at=mission.finished_at,
        events=[{"kind": e.kind, "detail": e.detail, "created_at": e.created_at} for e in events] if events is not None else None,
    )


@router.get("/me/missions", response_model=list[MissionOut])
def my_missions(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[MissionOut]:
    return [_mission_out(m) for m in mission_engine.list_missions(db, user)]


@router.post("/me/missions", response_model=MissionOut, status_code=201)
async def new_mission(payload: MissionCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user),
                      idempotency_key: str | None = Header(default=None, max_length=80)) -> MissionOut:
    """A PLAN proposed by the local model (or copied from a validated
    playbook) - a draft that runs only once its owner approves it."""
    try:
        mission = await mission_engine.plan_mission(db, user, payload.request, idempotency_key=idempotency_key,
                                                    workspace_id=payload.workspace_id, playbook_id=payload.playbook_id)
    except mission_engine.MissionError as error:
        raise _fail(error) from None
    return _mission_out(mission)


@router.get("/me/missions/{mission_id}", response_model=MissionOut)
def mission_detail(mission_id: uuid.UUID, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)) -> MissionOut:
    try:
        mission, events = mission_engine.get_mission(db, user, mission_id)
    except mission_engine.MissionError as error:
        raise _fail(error) from None
    return _mission_out(mission, events)


@router.post("/me/missions/{mission_id}/approve", response_model=MissionOut)
def approve_mission(mission_id: uuid.UUID, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> MissionOut:
    try:
        return _mission_out(mission_engine.approve_mission(db, user, mission_id))
    except mission_engine.MissionError as error:
        raise _fail(error) from None


@router.post("/me/missions/{mission_id}/cancel", response_model=MissionOut)
def cancel_mission(mission_id: uuid.UUID, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)) -> MissionOut:
    try:
        return _mission_out(mission_engine.cancel_mission(db, user, mission_id))
    except mission_engine.MissionError as error:
        raise _fail(error) from None


@router.post("/me/missions/{mission_id}/playbook", response_model=PlaybookOut, status_code=201)
def save_as_playbook(mission_id: uuid.UUID, payload: PlaybookEdit | None = None, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)) -> PlaybookOut:
    payload = payload or PlaybookEdit()
    try:
        return PlaybookOut.model_validate(playbook_engine.save_from_mission(
            db, user, mission_id, name=payload.name, description=payload.description), from_attributes=True)
    except playbook_engine.PlaybookError as error:
        raise _fail(error) from None


# --- B5: playbooks -----------------------------------------------------------------------------------

@router.get("/me/playbooks", response_model=list[PlaybookOut])
def my_playbooks(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[PlaybookOut]:
    return [PlaybookOut.model_validate(p, from_attributes=True) for p in playbook_engine.list_playbooks(db, user)]


@router.post("/me/playbooks/{playbook_id}/validate", response_model=PlaybookOut)
def validate_playbook(playbook_id: uuid.UUID, payload: PlaybookEdit | None = None, db: Session = Depends(get_db),
                      user: User = Depends(get_current_user)) -> PlaybookOut:
    payload = payload or PlaybookEdit()
    try:
        return PlaybookOut.model_validate(playbook_engine.validate_playbook(
            db, user, playbook_id, name=payload.name, description=payload.description), from_attributes=True)
    except playbook_engine.PlaybookError as error:
        raise _fail(error) from None


@router.patch("/me/playbooks/{playbook_id}", response_model=PlaybookOut)
def edit_playbook(playbook_id: uuid.UUID, payload: PlaybookEdit, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)) -> PlaybookOut:
    try:
        return PlaybookOut.model_validate(playbook_engine.update_playbook(
            db, user, playbook_id, name=payload.name, description=payload.description), from_attributes=True)
    except playbook_engine.PlaybookError as error:
        raise _fail(error) from None


@router.post("/me/playbooks/{playbook_id}/archive", response_model=PlaybookOut)
def archive_playbook(playbook_id: uuid.UUID, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)) -> PlaybookOut:
    try:
        return PlaybookOut.model_validate(playbook_engine.archive_playbook(db, user, playbook_id), from_attributes=True)
    except playbook_engine.PlaybookError as error:
        raise _fail(error) from None


@router.delete("/me/playbooks/{playbook_id}", status_code=204)
def remove_playbook(playbook_id: uuid.UUID, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)) -> Response:
    try:
        playbook_engine.delete_playbook(db, user, playbook_id)
    except playbook_engine.PlaybookError as error:
        raise _fail(error) from None
    return Response(status_code=204)


# --- activity ----------------------------------------------------------------------------------------

EVENT_LABELS = {
    "planned": "Plan proposé", "approved": "Plan approuvé", "started": "Exécution démarrée",
    "sources_retrieved": "Sources autorisées consultées", "completed": "Mission terminée", "failed": "Mission en échec",
    "cancelled": "Mission annulée", "cancel_requested": "Annulation demandée", "retry_scheduled": "Nouvelle tentative prévue",
    "lease_expired": "Reprise après interruption",
}


@router.get("/me/activity", response_model=ActivityOut)
def my_activity(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> ActivityOut:
    """The agent's real history: mission events, memory and playbook
    proposals waiting for the owner. Nothing is invented when it is empty."""
    def count(model, *conditions) -> int:
        return db.scalar(select(func.count()).select_from(model).where(model.user_id == user.id, *conditions)) or 0

    events = db.execute(
        select(AgentMissionEvent, AgentMission.title, AgentMission.status)
        .join(AgentMission, AgentMission.id == AgentMissionEvent.mission_id)
        .where(AgentMission.user_id == user.id)
        .order_by(AgentMissionEvent.created_at.desc()).limit(30)
    ).all()
    items = [{"kind": e.kind, "label": EVENT_LABELS.get(e.kind, e.kind), "status": status, "target": title,
              "target_id": e.mission_id, "created_at": e.created_at} for e, title, status in events]
    return ActivityOut(
        pending_memories=count(AgentMemory, AgentMemory.status == "proposed"),
        pending_playbooks=count(AgentPlaybook, AgentPlaybook.status == "proposed"),
        draft_missions=count(AgentMission, AgentMission.status == "draft"),
        items=items,
    )
