"""Director management and owner consent for per-mailbox access.

Every change that removes delegated access runs in two steps:

1. an emergency deny marker (email_access_suspensions) is committed first,
   without waiting for anything: from then on every delegated read, search,
   history view and in-flight chat result for that access is refused;
2. the account lease is then awaited (bounded) and one transaction writes the
   permission change, the audit event and removes the marker.

If the lease is busy (a chat turn reading the mailbox), step 2 is reported as
pending (HTTP 202) and the marker stays until a later reconciliation. A
revocation is never reported as done unless step 2 committed.
"""
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user, require_role
from app.models.audit import AuditLog
from app.models.email_access import EmailAccessGrant, EmailAccountSharing, EmailAccessSuspension
from app.models.email_connection import EmailConnection
from app.models.chat import Conversation, Message
from app.models.user import ROLES, User
from app.policy.rules import EMAIL_PERMISSIONS
from app.agent.email_history import HISTORY_PERMISSIONS, mask_email_history, source_account_ids
from app.policy.email_access import ACCOUNT_BUSY, AccountLockTimeout, account_lock, allowed

router = APIRouter(tags=["email-permissions"])
BASE = "/api/admin/email-accounts"
# A revocation request waits at most this long for an in-flight read; the
# committed suspension already denies access in the meantime.
REVOCATION_LOCK_WAIT_SECONDS = 10
PERSISTENCE_FAILURE = "La révocation n'a pas pu être confirmée. La suspension reste active si la finalisation a échoué ; actualisez Administration > Permissions et vérifiez les droits avant toute nouvelle attribution."
SUSPENSION_FAILURE = "La persistance de la suspension d'urgence n'a pas pu être confirmée. La révocation n'est pas confirmée et les droits existants peuvent rester actifs ; la demande a pu être enregistrée malgré une erreur de connexion. Vérifiez Administration > Permissions avant de poursuivre. Les lectures échouent si la base de permissions est indisponible."
REVOCATION_PENDING = "Accès suspendu immédiatement. Une lecture de ce compte est en cours : la révocation sera finalisée par « Reprendre et réconcilier » dans Administration > Permissions."


class AccessChangePersistenceError(RuntimeError):
    """The change and its audit record could not be committed atomically."""


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    principal_type: str = Field(pattern="^(role|user)$")
    principal: str = Field(min_length=1, max_length=64)
    permissions: list[str] = Field(min_length=1)


class SharingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_consent: bool


class OrganizationManagedIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    organization_managed: bool
    confirmation_phrase: str | None = Field(default=None, max_length=64)
    reason: str | None = Field(default=None, max_length=500)
    method: str | None = Field(default=None, pattern="^(verified_domain|director_attestation)$")


def _uuid_or_404(value: str, detail: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise HTTPException(404, detail) from None


def _audit(db, user, action, account, **extra):
    """Persist the access change and its audit event in the same transaction."""
    db.add(AuditLog(user_id=user.id, username=user.username, role=user.role, action=action, decision="ALLOW",
                    resource_type="email_account", resource_id=str(account.id), reason="account_scoped",
                    extra=extra or None))
    db.flush()


def _commit_change(db, user, action, account, suspension_id=None, **extra):
    try:
        if suspension_id is not None:
            extra["suspension_id"] = str(suspension_id)
        _audit(db, user, action, account, **extra)
        if suspension_id is not None:
            # Change, normal audit record, and deny-marker removal are atomic.
            # Any failure leaves the separately committed marker in place.
            db.query(EmailAccessSuspension).filter(EmailAccessSuspension.id == suspension_id).delete(synchronize_session=False)
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            # The transaction state cannot be inspected if the connection is
            # already broken; the API still must not claim the change worked.
            pass
        raise AccessChangePersistenceError from None


def _commit_or_503(db, user, action, account, suspension_id=None, **extra):
    try:
        _commit_change(db, user, action, account, suspension_id=suspension_id, **extra)
    except AccessChangePersistenceError:
        raise HTTPException(status_code=503, detail=PERSISTENCE_FAILURE) from None


def _ensure_suspension(db, account, actor, operation, grant=None):
    """Commit an emergency deny marker before waiting for any lock."""
    try:
        existing = db.scalars(select(EmailAccessSuspension).where(
            EmailAccessSuspension.connection_id == account.id,
            EmailAccessSuspension.operation == operation,
            EmailAccessSuspension.grant_id == (grant.id if grant else None),
        ).order_by(EmailAccessSuspension.created_at).limit(1)).first()
        if existing:
            return existing.id
        row = EmailAccessSuspension(connection_id=account.id, operation=operation,
            grant_id=grant.id if grant else None,
            principal_type=grant.principal_type if grant else None,
            principal=grant.principal if grant else None,
            requested_by=actor.id)
        db.add(row)
        db.flush()
        row_id = row.id
        db.commit()
        return row_id
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        raise HTTPException(status_code=503, detail=SUSPENSION_FAILURE) from None


def _has_suspension(db, account):
    return db.scalars(select(EmailAccessSuspension.id).where(
        EmailAccessSuspension.connection_id == account.id
    ).limit(1)).first() is not None


def _history_access(db, user, account):
    return all(allowed(db, user, account, permission) for permission in HISTORY_PERMISSIONS)


def _scrub_lost_histories(db, account, users_before):
    """Persistently mask only the revoked account's assistant results."""
    db.flush()
    rows = db.scalars(select(Message).join(Conversation).where(
        Conversation.user_id.in_([user.id for user in users_before]),
        Message.role == "assistant",
    )).all() if users_before else []
    for row in rows:
        ids, unknown = source_account_ids(row)
        if str(account.id) in ids or unknown:
            mask_email_history(row)


def _run_locked(connection_id, action):
    """The account lease for a non-urgent change; a busy account is a 503, not a 500."""
    try:
        with account_lock(None, connection_id):
            return action()
    except AccountLockTimeout:
        raise HTTPException(503, ACCOUNT_BUSY) from None


def _completed(db, connection_id: str, suspension_id: str):
    return db.scalars(select(AuditLog).where(
        AuditLog.action.like("EMAIL_%"),
        AuditLog.resource_type == "email_account",
        AuditLog.resource_id == connection_id,
        AuditLog.extra["suspension_id"].as_string() == suspension_id,
    ).limit(1)).first() is not None


def _finalize_suspension(db, actor, connection_id: str, suspension_id, *, reconciled: bool, extra_audit=None) -> dict:
    """Under the account lease: apply the suspended change, audit it and lift
    the marker in one transaction. Idempotent: a finished one is reported as such."""
    db.expire_all()  # under the lease, read only committed state
    suspension = db.get(EmailAccessSuspension, suspension_id)
    if suspension is None:
        if _completed(db, connection_id, str(suspension_id)):
            return {"completed": True, "already_completed": True, "suspension_id": str(suspension_id)}
        raise HTTPException(404, "Suspension introuvable.")
    if str(suspension.connection_id) != connection_id:
        raise HTTPException(404, "Suspension introuvable.")
    account = db.get(EmailConnection, suspension.connection_id)
    if account is None:
        raise HTTPException(404, "Compte introuvable.")

    # Remove only in this uncommitted transaction so the policy can calculate
    # affected history rows. Other workers still see the committed deny marker;
    # rollback restores it if any mutation or audit operation fails.
    suspension_key = str(suspension.id)
    operation, grant_id = suspension.operation, suspension.grant_id
    principal_type, principal = suspension.principal_type, suspension.principal
    db.delete(suspension)
    db.flush()
    users = db.scalars(select(User).where(User.is_active.is_(True))).all()
    before = [u for u in users if _history_access(db, u, account)]
    if operation == "GRANT_REVOKE":
        if grant_id:
            grant = db.get(EmailAccessGrant, grant_id)
            if grant is not None and grant.connection_id == account.id:
                db.delete(grant)
        action = "EMAIL_ACCESS_REVOKED"
        extra = {"grant_id": str(grant_id), "principal_type": principal_type, "principal": principal}
    elif operation == "OWNER_CONSENT_REVOKE":
        sharing = db.get(EmailAccountSharing, account.id)
        if sharing:
            sharing.owner_consent = False
        db.query(EmailAccessGrant).filter(EmailAccessGrant.connection_id == account.id).delete(synchronize_session=False)
        action, extra = "EMAIL_SHARING_CONSENT_CHANGED", {"owner_consent": False}
    elif operation == "ORG_SHARING_REVOKE":
        sharing = db.get(EmailAccountSharing, account.id)
        if sharing:
            sharing.organization_managed = False
            sharing.organization_managed_confirmed_by = None
            sharing.organization_managed_confirmed_at = None
            sharing.organization_managed_confirmation_method = None
            sharing.organization_managed_confirmation_reason = None
            if not sharing.owner_consent:
                db.query(EmailAccessGrant).filter(EmailAccessGrant.connection_id == account.id).delete(synchronize_session=False)
        action, extra = "EMAIL_ORGANIZATION_MANAGED_CHANGED", {"organization_managed": False}
    else:
        db.rollback()
        raise HTTPException(409, "Type de suspension non reconnu ; suspension conservée.")

    db.flush()
    lost = [u for u in before if not _history_access(db, u, account)]
    _scrub_lost_histories(db, account, lost)
    _commit_or_503(db, actor, action, account, suspension_id=suspension_key,
                   reconciled=reconciled, **extra, **(extra_audit or {}))
    return {"completed": True, "already_completed": False, "suspension_id": suspension_key}


def _suspend_then_finalize(db, actor, account, operation, *, grant=None, extra_audit=None):
    """Step 1 (committed marker) then step 2 (bounded wait + atomic change).

    Returns one of:
    - {"completed": True, "already_completed": bool, "suspension_id": str}
      when step 2 committed (or had already been committed);
    - {"pending": True, "suspension_id": str} when the account lease stayed
      busy for REVOCATION_LOCK_WAIT_SECONDS: the suspension is committed and
      denies access, the change is NOT done yet (callers answer HTTP 202).
    Raises HTTPException(503) if the suspension itself could not be
    committed (nothing was revoked) or if step 2 failed (suspension kept)."""
    suspension_id = _ensure_suspension(db, account, actor, operation, grant)
    connection_id = str(account.id)
    try:
        with account_lock(None, connection_id, timeout_seconds=REVOCATION_LOCK_WAIT_SECONDS):
            return _finalize_suspension(db, actor, connection_id, suspension_id, reconciled=False,
                                        extra_audit=extra_audit)
    except AccountLockTimeout:
        return {"pending": True, "suspension_id": str(suspension_id)}


def _pending(body: dict) -> JSONResponse:
    return JSONResponse(status_code=202, content={**body, "pending": True, "detail": REVOCATION_PENDING})


@router.get(BASE)
def list_managed(db: Session = Depends(get_db), director: User = Depends(require_role("DIRECTOR"))):
    accounts = db.scalars(select(EmailConnection).where(EmailConnection.disconnected_at.is_(None)).order_by(EmailConnection.email_address)).all()
    result = []
    for account in accounts:
        owner = db.get(User, account.user_id)
        sharing = db.get(EmailAccountSharing, account.id)
        grants = db.scalars(select(EmailAccessGrant).where(EmailAccessGrant.connection_id == account.id)).all()
        suspensions = db.scalars(select(EmailAccessSuspension).where(
            EmailAccessSuspension.connection_id == account.id
        ).order_by(EmailAccessSuspension.created_at)).all()
        managed_confirmed = bool(sharing and sharing.organization_managed and sharing.organization_managed_confirmed_by
                                 and sharing.organization_managed_confirmed_at
                                 and sharing.organization_managed_confirmation_method
                                 and sharing.organization_managed_confirmation_reason)
        result.append({"id": str(account.id), "provider": account.provider, "email_address": account.email_address,
                       "label": account.label, "owner_id": str(account.user_id),
                       "owner_name": owner.full_name if owner else "Compte désactivé",
                       "owner_consent": sharing.owner_consent if sharing else False,
                       "organization_managed": managed_confirmed,
                       "organization_managed_unconfirmed_legacy": bool(sharing and sharing.organization_managed and not managed_confirmed),
                       "organization_managed_confirmation_method": sharing.organization_managed_confirmation_method if sharing else None,
                       "organization_managed_confirmation_reason": sharing.organization_managed_confirmation_reason if sharing else None,
                       "grants": [{"id": str(g.id), "principal_type": g.principal_type, "principal": g.principal,
                                   "permissions": g.permissions} for g in grants],
                       "pending_suspensions": [{"id": str(s.id), "operation": s.operation,
                           "grant_id": str(s.grant_id) if s.grant_id else None,
                           "principal_type": s.principal_type, "principal": s.principal,
                           "created_at": s.created_at.isoformat() if s.created_at else None} for s in suspensions]})
    return {"accounts": result, "permissions": sorted(EMAIL_PERMISSIONS), "roles": list(ROLES)}


@router.put("/api/connectivity/email-accounts/{connection_id}/sharing-consent")
def owner_consent(connection_id: str, payload: SharingIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    account = db.get(EmailConnection, _uuid_or_404(connection_id, "Compte introuvable."))
    if account is None or account.user_id != user.id or account.disconnected_at is not None:
        raise HTTPException(404, "Compte introuvable.")
    sharing = db.get(EmailAccountSharing, account.id)
    if not payload.owner_consent and sharing is not None and sharing.owner_consent and not _managed(sharing):
        # Withdrawing consent removes delegated access: suspend first.
        result = _suspend_then_finalize(db, user, account, "OWNER_CONSENT_REVOKE")
        if result.get("pending"):
            return _pending({"owner_consent": False, "suspension_id": result["suspension_id"]})
        return {"owner_consent": False}

    def change():
        db.expire_all()
        current = db.get(EmailAccountSharing, account.id) or EmailAccountSharing(connection_id=account.id)
        if payload.owner_consent and _has_suspension(db, account):
            raise HTTPException(409, "Une suspension est en attente de réconciliation ; terminez-la avant de modifier le consentement.")
        current.owner_consent = payload.owner_consent
        db.add(current)
        _commit_or_503(db, user, "EMAIL_SHARING_CONSENT_CHANGED", account, owner_consent=payload.owner_consent)
        return {"owner_consent": current.owner_consent}
    return _run_locked(str(account.id), change)


def _managed(sharing) -> bool:
    return bool(sharing.organization_managed and sharing.organization_managed_confirmed_by
                and sharing.organization_managed_confirmed_at and sharing.organization_managed_confirmation_reason
                and sharing.organization_managed_confirmation_method)


@router.put(BASE + "/{connection_id}/organization-managed")
def set_organization_managed(connection_id: str, payload: OrganizationManagedIn, db: Session = Depends(get_db), director: User = Depends(require_role("DIRECTOR"))):
    account = db.get(EmailConnection, _uuid_or_404(connection_id, "Compte introuvable."))
    if account is None or account.disconnected_at is not None:
        raise HTTPException(404, "Compte introuvable.")
    sharing = db.get(EmailAccountSharing, account.id)
    if not payload.organization_managed and sharing is not None and sharing.organization_managed and not sharing.owner_consent:
        # Ending organization management removes delegated access: suspend first.
        result = _suspend_then_finalize(db, director, account, "ORG_SHARING_REVOKE")
        if result.get("pending"):
            return _pending({"organization_managed": False, "suspension_id": result["suspension_id"]})
        return {"organization_managed": False}
    if payload.organization_managed:
        if payload.confirmation_phrase != "I CONFIRM THIS MAILBOX IS ORGANIZATION CONTROLLED" or not payload.reason or len(payload.reason.strip()) < 12 or not payload.method:
            raise HTTPException(422, "Confirmez explicitement le contrôle organisationnel et indiquez le motif ainsi que la méthode de vérification.")
        if payload.method == "director_attestation" and account.provider != "imap":
            raise HTTPException(422, "L’attestation manuelle est réservée aux comptes IMAP sans preuve fournisseur vérifiable.")
        if payload.method == "verified_domain":
            from app.core.config import get_settings
            allowed_domains = {d.strip().lower() for d in get_settings().email_organization_domains.split(",") if d.strip()}
            domain = account.email_address.rsplit("@", 1)[-1].lower() if "@" in account.email_address else ""
            if not domain or domain not in allowed_domains:
                raise HTTPException(422, "Le domaine de ce compte ne figure pas dans les domaines organisationnels vérifiés.")
        elif payload.method != "director_attestation":
            raise HTTPException(422, "Méthode de confirmation inconnue.")

    def change():
        db.expire_all()
        current = db.get(EmailAccountSharing, account.id) or EmailAccountSharing(connection_id=account.id)
        if payload.organization_managed and _has_suspension(db, account):
            raise HTTPException(409, "Une suspension est en attente de réconciliation ; terminez-la avant de modifier le statut.")
        current.organization_managed = payload.organization_managed
        if payload.organization_managed:
            current.organization_managed_confirmed_by = director.id
            current.organization_managed_confirmed_at = datetime.now(UTC)
            current.organization_managed_confirmation_method = payload.method
            current.organization_managed_confirmation_reason = payload.reason.strip()
        else:
            # Owner consent still covers the delegated grants here (otherwise
            # the suspended path above was taken): nothing to remove.
            current.organization_managed_confirmed_by = None
            current.organization_managed_confirmed_at = None
            current.organization_managed_confirmation_method = None
            current.organization_managed_confirmation_reason = None
        db.add(current)
        _commit_or_503(db, director, "EMAIL_ORGANIZATION_MANAGED_CHANGED", account,
                       organization_managed=current.organization_managed,
                       confirmation_method=current.organization_managed_confirmation_method,
                       reason=current.organization_managed_confirmation_reason)
        return {"organization_managed": current.organization_managed}
    return _run_locked(str(account.id), change)


@router.post(BASE + "/{connection_id}/grants")
def create_grant(connection_id: str, payload: GrantIn, db: Session = Depends(get_db), director: User = Depends(require_role("DIRECTOR"))):
    _uuid_or_404(connection_id, "Compte introuvable.")

    def change():
        account = db.get(EmailConnection, uuid.UUID(connection_id))
        if account is None or account.disconnected_at is not None:
            raise HTTPException(404, "Compte introuvable.")
        if _has_suspension(db, account):
            raise HTTPException(409, "Une suspension est en attente de réconciliation ; aucun nouveau droit ne peut être accordé.")
        sharing = db.get(EmailAccountSharing, account.id)
        if sharing is None or not (sharing.owner_consent or _managed(sharing)):
            raise HTTPException(409, "Le propriétaire doit consentir au partage, sauf compte administré par l’organisation.")
        if set(payload.permissions) - EMAIL_PERMISSIONS:
            raise HTTPException(422, "Permission email inconnue.")
        if payload.principal_type == "role" and payload.principal not in ROLES:
            raise HTTPException(422, "Rôle inconnu.")
        if payload.principal_type == "user":
            target = db.get(User, _uuid_or_404(payload.principal, "Utilisateur actif introuvable."))
            if target is None or not target.is_active:
                raise HTTPException(404, "Utilisateur actif introuvable.")
            principal = str(target.id)
        else:
            principal = payload.principal
        grant = EmailAccessGrant(connection_id=account.id, principal_type=payload.principal_type,
                                 principal=principal, permissions=sorted(set(payload.permissions)), granted_by=director.id)
        db.add(grant)
        _commit_or_503(db, director, "EMAIL_ACCESS_GRANTED", account, principal_type=grant.principal_type, principal=grant.principal,
                       permissions=grant.permissions)
        db.refresh(grant)
        return {"id": str(grant.id), "principal_type": grant.principal_type, "principal": grant.principal,
                "permissions": grant.permissions}
    return _run_locked(connection_id, change)


@router.delete(BASE + "/{connection_id}/grants/{grant_id}")
def revoke_grant(connection_id: str, grant_id: str, db: Session = Depends(get_db), director: User = Depends(require_role("DIRECTOR"))):
    _uuid_or_404(connection_id, "Droit introuvable.")
    grant = db.get(EmailAccessGrant, _uuid_or_404(grant_id, "Droit introuvable."))
    if grant is None:
        prior = db.scalars(select(AuditLog).where(
            AuditLog.action == "EMAIL_ACCESS_REVOKED",
            AuditLog.resource_type == "email_account",
            AuditLog.resource_id == connection_id,
        ).order_by(AuditLog.created_at.desc()).limit(200)).all()
        if any(isinstance(event.extra, dict) and event.extra.get("grant_id") == grant_id for event in prior):
            return {"revoked": True, "already_revoked": True}
        raise HTTPException(404, "Droit introuvable.")
    if str(grant.connection_id) != connection_id:
        raise HTTPException(404, "Droit introuvable.")
    account = db.get(EmailConnection, grant.connection_id)
    if account is None:
        raise HTTPException(404, "Droit introuvable.")
    result = _suspend_then_finalize(db, director, account, "GRANT_REVOKE", grant=grant,
                                    extra_audit={"permissions": list(grant.permissions or [])})
    if result.get("pending"):
        return _pending({"revoked": False, "suspension_id": result["suspension_id"]})
    return {"revoked": True}


@router.post(BASE + "/{connection_id}/suspensions/{suspension_id}/retry")
def retry_suspension(connection_id: str, suspension_id: str, db: Session = Depends(get_db), director: User = Depends(require_role("DIRECTOR"))):
    """Idempotently finish a pending revoke. Suspensions cannot be manually cleared."""
    _uuid_or_404(connection_id, "Suspension introuvable.")
    key = _uuid_or_404(suspension_id, "Suspension introuvable.")
    try:
        with account_lock(None, connection_id, timeout_seconds=REVOCATION_LOCK_WAIT_SECONDS):
            return _finalize_suspension(db, director, connection_id, key, reconciled=True)
    except AccountLockTimeout:
        return _pending({"completed": False, "suspension_id": str(key)})


@router.get(BASE + "/audit")
def sharing_audit(db: Session = Depends(get_db), director: User = Depends(require_role("DIRECTOR"))):
    rows = db.scalars(select(AuditLog).where(AuditLog.action.like("EMAIL_%"),
        AuditLog.resource_type == "email_account").order_by(AuditLog.created_at.desc()).limit(200)).all()
    return {"events": [{"id": str(x.id), "created_at": x.created_at.isoformat(), "username": x.username,
                        "role": x.role, "action": x.action, "decision": x.decision, "resource_id": x.resource_id,
                        "extra": x.extra} for x in rows]}
