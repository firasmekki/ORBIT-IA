"""Playbooks (B5): reusable workflows learned from completed missions.

- After a mission completes, the agent looks for earlier completed missions
  of the same employee that used the same skills for a similar request; with
  MIN_SIMILAR of them it PROPOSES a playbook (status "proposed"). A proposal
  is never reused: only its owner validates it.
- The owner can also save a completed mission as a playbook directly (their
  explicit act validates it).
- Reusing a playbook (missions.plan_mission(playbook_id=...)) recomputes the
  effective skills every time: a playbook never carries a permission.
- Private to its owner, like missions and memories; the audit records ids,
  never the steps' text.
"""
import re
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.audit_logger import log_event
from app.models.agent import AgentMission, AgentPlaybook
from app.models.user import User
from app.rag.normalize import normalize

MIN_SIMILAR = 2
MAX_REFERENCES = 10
_STOPWORDS = set("le la les un une des de du d l et en au aux pour sur dans avec par ce cette ces mon ma mes notre nos "
                 "the a an of to for and on in with prepare prépare analyse analyser rapport".split())
_WORD_RE = re.compile(r"[a-z0-9]{3,}")


class PlaybookError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)


def _words(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(normalize(text or "")) if w not in _STOPWORDS}


def similar(a: str, b: str) -> bool:
    """Two mission titles/requests describe the same kind of work."""
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return False
    return len(wa & wb) / len(wa | wb) >= 0.4


def _audit(user: User, action: str, playbook: AgentPlaybook) -> None:
    log_event(user_id=user.id, username=user.username, role=user.role, action=action, decision="ALLOW",
              resource_type="agent_playbook", resource_id=str(playbook.id),
              extra={"status": playbook.status, "version": playbook.version, "skills": list(playbook.skills)})


def _own(db: Session, user: User, playbook_id, *, lock: bool = False) -> AgentPlaybook:
    try:
        playbook_uuid = uuid.UUID(str(playbook_id))
    except ValueError:
        raise PlaybookError("not_found", 404) from None
    query = select(AgentPlaybook).where(AgentPlaybook.id == playbook_uuid, AgentPlaybook.user_id == user.id)
    if lock:
        query = query.with_for_update()
    playbook = db.scalars(query).one_or_none()
    if playbook is None:
        raise PlaybookError("not_found", 404)
    return playbook


def _references(missions: list[AgentMission]) -> list[dict]:
    seen, refs = set(), []
    for mission in missions:
        for source in mission.sources or []:
            title = (source or {}).get("title")
            if title and title not in seen:
                seen.add(title)
                refs.append({"title": title, "relative_path": source.get("relative_path")})
    return refs[:MAX_REFERENCES]


def suggest_from_mission(db: Session, user: User, mission: AgentMission) -> AgentPlaybook | None:
    """After `mission` completed: a proposed playbook if the same kind of work
    has now been done MIN_SIMILAR times, None otherwise (or if one exists)."""
    if mission.status != "completed" or mission.playbook_id is not None:
        return None
    done = db.scalars(select(AgentMission).where(
        AgentMission.user_id == user.id, AgentMission.status == "completed",
        AgentMission.playbook_id.is_(None))).all()
    group = [m for m in done if sorted(m.skills) == sorted(mission.skills)
             and (similar(m.title, mission.title) or similar(m.request, mission.request))]
    if len(group) < MIN_SIMILAR:
        return None
    group_ids = {str(m.id) for m in group}
    for existing in db.scalars(select(AgentPlaybook).where(AgentPlaybook.user_id == user.id)).all():
        if sorted(existing.skills) == sorted(mission.skills) and (
                group_ids & set(existing.source_mission_ids) or similar(existing.name, mission.title)):
            return None  # already proposed, validated or archived: never proposed twice
    playbook = AgentPlaybook(
        id=uuid.uuid4(), user_id=user.id, name=mission.title[:160],
        description=f"Processus récurrent identifié à partir de {len(group)} missions terminées.",
        steps=list(mission.plan), skills=sorted(mission.skills), references=_references(group),
        source_mission_ids=sorted(group_ids), origin="agent", status="proposed", version=1,
    )
    db.add(playbook)
    db.commit()
    _audit(user, "AGENT_PLAYBOOK_PROPOSED", playbook)
    return playbook


def save_from_mission(db: Session, user: User, mission_id, *, name: str | None = None,
                      description: str | None = None) -> AgentPlaybook:
    """The owner keeps a completed mission as a workflow: validated at once."""
    try:
        mission_uuid = uuid.UUID(str(mission_id))
    except ValueError:
        raise PlaybookError("mission_not_found", 404) from None
    # populate_existing: the state the worker wrote, not a cached older one.
    mission = db.scalars(select(AgentMission).where(AgentMission.id == mission_uuid, AgentMission.user_id == user.id)
                         .execution_options(populate_existing=True)).one_or_none()
    if mission is None:
        raise PlaybookError("mission_not_found", 404)
    if mission.status != "completed":
        raise PlaybookError("mission_not_completed", 409)
    playbook = AgentPlaybook(
        id=uuid.uuid4(), user_id=user.id, name=_text(name, 160) or mission.title[:160],
        description=_text(description, 2000), steps=list(mission.plan), skills=sorted(mission.skills),
        references=_references([mission]), source_mission_ids=[str(mission.id)], origin="user",
        status="validated", version=1,
    )
    db.add(playbook)
    db.commit()
    _audit(user, "AGENT_PLAYBOOK_CREATED", playbook)
    return playbook


def _text(value: str | None, limit: int) -> str:
    value = " ".join((value or "").split())
    if any(ord(ch) < 32 for ch in value):
        raise PlaybookError("control_characters", 422)
    return value[:limit]


def validate_playbook(db: Session, user: User, playbook_id, *, name: str | None = None,
                      description: str | None = None) -> AgentPlaybook:
    playbook = _own(db, user, playbook_id, lock=True)
    if playbook.status != "proposed":
        raise PlaybookError("not_a_proposal", 409)
    if name is not None and _text(name, 160):
        playbook.name = _text(name, 160)
    if description is not None:
        playbook.description = _text(description, 2000)
    playbook.status = "validated"
    db.commit()
    _audit(user, "AGENT_PLAYBOOK_VALIDATED", playbook)
    return playbook


def update_playbook(db: Session, user: User, playbook_id, *, name: str | None = None,
                    description: str | None = None) -> AgentPlaybook:
    """Rename / re-describe a validated playbook: a new version."""
    playbook = _own(db, user, playbook_id, lock=True)
    if playbook.status != "validated":
        raise PlaybookError("not_validated", 409)
    changed = False
    if name is not None and _text(name, 160) and _text(name, 160) != playbook.name:
        playbook.name, changed = _text(name, 160), True
    if description is not None and _text(description, 2000) != playbook.description:
        playbook.description, changed = _text(description, 2000), True
    if changed:
        playbook.version += 1
        db.commit()
        _audit(user, "AGENT_PLAYBOOK_UPDATED", playbook)
    return playbook


def archive_playbook(db: Session, user: User, playbook_id) -> AgentPlaybook:
    """A refused proposal or a retired workflow: kept (so it is not proposed
    again) but never reusable."""
    playbook = _own(db, user, playbook_id, lock=True)
    playbook.status = "archived"
    db.commit()
    _audit(user, "AGENT_PLAYBOOK_ARCHIVED", playbook)
    return playbook


def delete_playbook(db: Session, user: User, playbook_id) -> None:
    playbook = _own(db, user, playbook_id, lock=True)
    _audit(user, "AGENT_PLAYBOOK_DELETED", playbook)
    db.execute(delete(AgentPlaybook).where(AgentPlaybook.id == playbook.id, AgentPlaybook.user_id == user.id))
    db.commit()


def list_playbooks(db: Session, user: User) -> list[AgentPlaybook]:
    return db.scalars(select(AgentPlaybook).where(AgentPlaybook.user_id == user.id)
                      .order_by(AgentPlaybook.updated_at.desc())).all()
