"""Connectivity status, web search settings access and WhatsApp contact links.
Personal mailboxes live in routers/email_accounts.py and are read-only."""

import copy
import secrets
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.connectivity.email_accounts.service import provider_issues
from app.connectivity.registry import list_connectors
from app.core.audit_logger import log_event
from app.core.database import get_db
from app.core.deps import get_current_user, require_role
from app.models.audit import AuditLog
from app.models.user import User
from app.models.runtime_setting import RuntimeSetting
from app.websearch.config import load_config
from app.websearch.service import last_status as web_last_status

router = APIRouter(tags=["connectivity"])


def _snapshot(db: Session) -> dict:
    web = load_config(db)
    connectors = list_connectors(db)
    rows = (db.query(AuditLog).filter(AuditLog.resource_type.in_(("connector", "email", "email_account", "websearch")))
            .order_by(AuditLog.created_at.desc()).limit(50).all())
    history = [{"at": row.created_at.isoformat() if row.created_at else None, "user": row.username,
                "action": row.action, "connector": row.resource_id or row.resource_type,
                "status": row.decision, "correlation_id": str(row.id), "error": row.reason if row.decision == "ERROR" else None}
               for row in rows]
    return {"connectors": connectors,
            "gmail": {"configured": not provider_issues("gmail")},
            "web_search": {**web.public(), "last_status": web_last_status()}, "history": history}


class WhatsAppContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(min_length=8, max_length=16, pattern=r"^\+[1-9]\d{7,14}$")
    category: str | None = Field(default=None, max_length=80)


class WhatsAppPrepareIn(BaseModel):
    phone: str | None = Field(default=None, min_length=8, max_length=16, pattern=r"^\+[1-9]\d{7,14}$")
    contact_id: str | None = Field(default=None, max_length=40)
    message: str = Field(min_length=1, max_length=4000)


def _contacts(db: Session, user_id: str) -> dict:
    row = db.get(RuntimeSetting, "whatsapp_contacts")
    return copy.deepcopy((row.value or {}).get(user_id, {})) if row else {}


def _save_contacts(db: Session, user_id: str, username: str, contacts: dict) -> None:
    row = db.get(RuntimeSetting, "whatsapp_contacts") or RuntimeSetting(key="whatsapp_contacts", value={})
    values = copy.deepcopy(row.value or {})
    values[user_id] = contacts
    row.value = values; row.updated_by = username
    db.add(row); db.commit()


@router.get("/api/connectivity/whatsapp/contacts")
def whatsapp_contacts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"contacts": _contacts(db, str(user.id))}


@router.post("/api/connectivity/whatsapp/contacts")
def whatsapp_contact_add(payload: WhatsAppContactIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    contacts = _contacts(db, str(user.id)); contact_id = secrets.token_urlsafe(12)
    contacts[contact_id] = payload.model_dump()
    _save_contacts(db, str(user.id), user.username, contacts)
    return {"contacts": contacts}


@router.delete("/api/connectivity/whatsapp/contacts/{contact_id}")
def whatsapp_contact_delete(contact_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    contacts = _contacts(db, str(user.id)); contacts.pop(contact_id, None)
    _save_contacts(db, str(user.id), user.username, contacts)
    return {"contacts": contacts}


@router.post("/api/connectivity/whatsapp/prepare")
def whatsapp_prepare(payload: WhatsAppPrepareIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    phone = payload.phone
    if payload.contact_id:
        contact = _contacts(db, str(user.id)).get(payload.contact_id)
        if not contact: raise HTTPException(404, "Contact WhatsApp introuvable.")
        phone = contact["phone"]
    if not phone: raise HTTPException(422, "Choisissez un contact ou saisissez un numéro international.")
    digits = phone[1:]
    log_event(user_id=user.id, username=user.username, role=user.role, action="WHATSAPP_LINK_PREPARED", decision="ALLOW",
              resource_type="whatsapp", resource_id="redacted", reason="confirmation_required")
    return {"status": "ready_to_open", "sent": False, "phone": phone,
            "message": payload.message, "url": f"https://wa.me/{digits}?text={quote(payload.message)}"}


@router.get("/api/admin/connectivity")
def get_connectivity(db: Session = Depends(get_db), _user: User = Depends(require_role("DIRECTOR"))):
    return _snapshot(db)


@router.get("/api/connectivity/overview")
def connectivity_overview(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if user.role == "DIRECTOR":
        return _snapshot(db)
    cards = [c for c in list_connectors(db) if c["id"] in ("google_gmail", "microsoft_outlook", "yahoo_mail", "whatsapp_business")]
    # Personal overview omits administrator connector settings and history.
    return {"connectors": cards, "history": []}


@router.get("/api/admin/connectivity/history")
def connectivity_history(limit: int = 50, db: Session = Depends(get_db), _user: User = Depends(require_role("DIRECTOR"))):
    return _snapshot(db)["history"][:max(1, min(limit, 100))]
