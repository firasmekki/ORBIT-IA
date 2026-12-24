"""Personal memory of an employee's agent (B3) - Propose -> Review ->
Approve -> Store -> Reuse.

- The agent can only PROPOSE (status "proposed"); a proposal is never read
  back into a conversation. Only its owner makes it "active" (approve), or
  refuses it ("rejected" - kept, so the same text is not proposed again).
- The owner may also write a memory directly: their explicit act is the
  validation.
- Editing a memory adds a version (agent_memory_versions); the memory
  points at its current one. Deleting removes the memory and its versions.
- Strictly private: every function takes the authenticated user and only
  ever reads or writes that user's rows. Another user's memory - a
  Director's included - answers "not found", never "forbidden", so its
  existence is not revealed.
- A memory is context for the model, never a permission: what the agent can
  read is still decided by the Grant, the MCP tools and the RAG filter.
- The audit records ids, categories and versions - never a memory's text.
"""
import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.audit_logger import log_event
from app.models.agent import MEMORY_CATEGORIES, AgentMemory, AgentMemoryVersion, AgentProfile
from app.models.user import User
from app.rag.normalize import normalize

MAX_CONTENT = 2000
MAX_PENDING_PROPOSALS = 50


class AgentMemoryError(Exception):
    def __init__(self, code: str, status: int):
        self.code, self.status = code, status
        super().__init__(code)


def embed(text: str) -> list[float] | None:
    """The existing embedding model; None while it is unavailable (the
    memory is still stored, retrieval then falls back to words)."""
    try:
        from app.rag.embeddings import embed_text  # noqa: PLC0415

        return embed_text(text)
    except Exception:  # noqa: BLE001 - the embedding service is optional here
        return None


def clean_content(content: str) -> str:
    text = (content or "").strip()
    if not text:
        raise AgentMemoryError("empty_content", 422)
    if len(text) > MAX_CONTENT:
        raise AgentMemoryError("content_too_long", 422)
    if any((ord(ch) < 32 and ch not in "\n\t") or ord(ch) == 127 for ch in text):
        raise AgentMemoryError("control_characters", 422)
    return text


def _category(category: str) -> str:
    if category not in MEMORY_CATEGORIES:
        raise AgentMemoryError("unknown_category", 422)
    return category


def _audit(user: User, action: str, memory: AgentMemory, *, decision: str = "ALLOW", reason: str | None = None) -> None:
    log_event(user_id=user.id, username=user.username, role=user.role, action=action, decision=decision,
              resource_type="agent_memory", resource_id=str(memory.id), reason=reason,
              extra={"category": memory.category, "version": memory.current_version, "status": memory.status})


def _own(db: Session, user: User, memory_id, *, lock: bool = False) -> AgentMemory:
    """The user's own memory, or "not found" - the same answer whether it
    does not exist or belongs to someone else."""
    try:
        memory_uuid = uuid.UUID(str(memory_id))
    except ValueError:
        raise AgentMemoryError("not_found", 404) from None
    query = select(AgentMemory).where(AgentMemory.id == memory_uuid, AgentMemory.user_id == user.id)
    if lock:
        query = query.with_for_update()
    memory = db.scalars(query).one_or_none()
    if memory is None:
        raise AgentMemoryError("not_found", 404)
    return memory


def _current(db: Session, memory: AgentMemory) -> AgentMemoryVersion:
    return db.scalars(select(AgentMemoryVersion).where(
        AgentMemoryVersion.memory_id == memory.id, AgentMemoryVersion.version == memory.current_version)).one()


def _add_version(db: Session, memory: AgentMemory, content: str, author: str) -> AgentMemoryVersion:
    version = AgentMemoryVersion(id=uuid.uuid4(), memory_id=memory.id, version=memory.current_version,
                                 content=content, author=author, embedding=embed(content))
    db.add(version)
    return version


def _same_text(a: str, b: str) -> bool:
    return " ".join(normalize(a).split()) == " ".join(normalize(b).split())


def _agent_active(db: Session, user: User) -> bool:
    status = db.scalars(select(AgentProfile.status).where(AgentProfile.user_id == user.id)).one_or_none()
    return status in (None, "active")


def propose_memory(db: Session, user: User, *, category: str, content: str, reason: str | None = None) -> AgentMemory | None:
    """The agent suggests something to remember. Returns None when it would
    repeat a memory the user already has, refused, or is reviewing, or when
    the agent is suspended. Never active: only the owner can approve it."""
    category, content = _category(category), clean_content(content)
    if not _agent_active(db, user):
        return None
    existing = db.execute(
        select(AgentMemory, AgentMemoryVersion.content)
        .join(AgentMemoryVersion, (AgentMemoryVersion.memory_id == AgentMemory.id)
              & (AgentMemoryVersion.version == AgentMemory.current_version))
        .where(AgentMemory.user_id == user.id)
    ).all()
    if any(_same_text(text, content) for _, text in existing):
        return None
    if sum(1 for memory, _ in existing if memory.status == "proposed") >= MAX_PENDING_PROPOSALS:
        return None
    memory = AgentMemory(id=uuid.uuid4(), user_id=user.id, category=category, status="proposed", origin="agent",
                         reason=(reason or "").strip()[:255] or None, current_version=1)
    db.add(memory)
    db.flush()
    _add_version(db, memory, content, "agent")
    db.commit()
    _audit(user, "AGENT_MEMORY_PROPOSED", memory)
    return memory


def create_memory(db: Session, user: User, *, category: str, content: str) -> AgentMemory:
    """Written by the owner: their explicit act validates it."""
    category, content = _category(category), clean_content(content)
    memory = AgentMemory(id=uuid.uuid4(), user_id=user.id, category=category, status="active", origin="user",
                         current_version=1, decided_at=datetime.now(UTC))
    db.add(memory)
    db.flush()
    _add_version(db, memory, content, "user")
    db.commit()
    _audit(user, "AGENT_MEMORY_CREATED", memory)
    return memory


def approve_memory(db: Session, user: User, memory_id, *, content: str | None = None,
                   category: str | None = None) -> AgentMemory:
    """The owner validates a proposal, possibly corrected first (a
    correction is a new version written by the user)."""
    memory = _own(db, user, memory_id, lock=True)
    if memory.status != "proposed":
        raise AgentMemoryError("not_a_proposal", 409)
    if category is not None:
        memory.category = _category(category)
    if content is not None:
        content = clean_content(content)
        if not _same_text(content, _current(db, memory).content):
            memory.current_version += 1
            _add_version(db, memory, content, "user")
    memory.status = "active"
    memory.decided_at = datetime.now(UTC)
    db.commit()
    _audit(user, "AGENT_MEMORY_APPROVED", memory)
    return memory


def reject_memory(db: Session, user: User, memory_id) -> AgentMemory:
    memory = _own(db, user, memory_id, lock=True)
    if memory.status != "proposed":
        raise AgentMemoryError("not_a_proposal", 409)
    memory.status = "rejected"
    memory.decided_at = datetime.now(UTC)
    db.commit()
    _audit(user, "AGENT_MEMORY_REJECTED", memory)
    return memory


def update_memory(db: Session, user: User, memory_id, *, content: str | None = None,
                  category: str | None = None) -> AgentMemory:
    """Edit a validated memory: a new version, the previous ones kept."""
    memory = _own(db, user, memory_id, lock=True)
    if memory.status != "active":
        raise AgentMemoryError("not_active", 409)
    changed = False
    if category is not None and category != memory.category:
        memory.category = _category(category)
        changed = True
    if content is not None:
        content = clean_content(content)
        if not _same_text(content, _current(db, memory).content):
            memory.current_version += 1
            _add_version(db, memory, content, "user")
            changed = True
    if changed:
        db.commit()
        _audit(user, "AGENT_MEMORY_UPDATED", memory)
    return memory


def delete_memory(db: Session, user: User, memory_id) -> None:
    memory = _own(db, user, memory_id, lock=True)
    _audit(user, "AGENT_MEMORY_DELETED", memory)
    db.execute(delete(AgentMemory).where(AgentMemory.id == memory.id, AgentMemory.user_id == user.id))
    db.commit()


def list_memories(db: Session, user: User, status: str | None = None) -> list[dict]:
    query = (
        select(AgentMemory, AgentMemoryVersion.content)
        .join(AgentMemoryVersion, (AgentMemoryVersion.memory_id == AgentMemory.id)
              & (AgentMemoryVersion.version == AgentMemory.current_version))
        .where(AgentMemory.user_id == user.id)
        .order_by(AgentMemory.updated_at.desc())
    )
    if status is not None:
        query = query.where(AgentMemory.status == status)
    return [_public(memory, content) for memory, content in db.execute(query).all()]


def memory_versions(db: Session, user: User, memory_id) -> list[dict]:
    memory = _own(db, user, memory_id)
    rows = db.scalars(select(AgentMemoryVersion).where(AgentMemoryVersion.memory_id == memory.id)
                      .order_by(AgentMemoryVersion.version.desc())).all()
    return [{"version": v.version, "content": v.content, "author": v.author, "created_at": v.created_at} for v in rows]


def get_memory(db: Session, user: User, memory_id) -> dict:
    memory = _own(db, user, memory_id)
    return _public(memory, _current(db, memory).content)


def _public(memory: AgentMemory, content: str) -> dict:
    return {"id": memory.id, "category": memory.category, "status": memory.status, "origin": memory.origin,
            "reason": memory.reason, "content": content, "version": memory.current_version,
            "created_at": memory.created_at, "updated_at": memory.updated_at, "decided_at": memory.decided_at}


_WORD_RE = re.compile(r"[a-z0-9]{3,}")


def relevant_memories(db: Session, user: User, query: str, limit: int = 5) -> list[dict]:
    """The user's ACTIVE memories most related to `query` - by meaning when
    embeddings exist, by shared words otherwise. Proposals and rejected
    memories are never returned."""
    base = (
        select(AgentMemory.id, AgentMemory.category, AgentMemoryVersion.content, AgentMemoryVersion.embedding)
        .join(AgentMemoryVersion, (AgentMemoryVersion.memory_id == AgentMemory.id)
              & (AgentMemoryVersion.version == AgentMemory.current_version))
        .where(AgentMemory.user_id == user.id, AgentMemory.status == "active")
    )
    rows = db.execute(base).all()
    if not rows:
        return []
    query_vector = embed(query) if query.strip() else None
    if query_vector is not None and any(row.embedding is not None for row in rows):
        ranked = db.execute(
            base.where(AgentMemoryVersion.embedding.is_not(None))
            .order_by(AgentMemoryVersion.embedding.cosine_distance(query_vector)).limit(limit)
        ).all()
    else:
        words = set(_WORD_RE.findall(normalize(query)))
        scored = sorted(rows, key=lambda r: len(words & set(_WORD_RE.findall(normalize(r.content)))), reverse=True)
        ranked = scored[:limit]
    return [{"id": str(r.id), "category": r.category, "content": r.content} for r in ranked]


def count_memories(db: Session) -> dict:
    """Director statistics: counts by status across all users - no content,
    no owner."""
    return dict(db.execute(select(AgentMemory.status, func.count()).group_by(AgentMemory.status)).all())
