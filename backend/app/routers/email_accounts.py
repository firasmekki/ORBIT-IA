"""Personal mailbox accounts (Gmail, Outlook; Yahoo prepared, disabled) -
read-only. Every route works on the authenticated user's own connections
only (app/connectivity/email_accounts/service.py); a connection or message
reference of another user is a plain 404.

No route here can send, modify or delete an email: there is none.
"""

from functools import wraps

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectivity.email_accounts import oauth, service
from app.connectivity.email_accounts.contract import EmailQuery
from app.connectivity.email_accounts.errors import EmailProviderError
from app.connectivity.email_accounts.providers import ADAPTERS
from app.core.audit_logger import log_event
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.models.email_connection import EmailConnection
from app.models.email_access import EmailAccountSharing, EmailAccessSuspension
from app.connectivity.email_accounts.imap import MailboxError, safe_value
from app.policy.email_access import allowed, accessible_accounts, lock_account_route

router = APIRouter(tags=["email-accounts"])
PREFIX = "/api/connectivity/email-accounts"

_HTTP_STATUS = {
    "account_not_found": 404, "message_not_found": 404, "invalid_request": 422, "account_disabled": 409,
    "oauth_config_missing": 503, "oauth_config_invalid": 503, "provider_disabled": 503,
    "provider_rate_limited": 429,
    "imap_authentication_failed": 401, "imap_host_blocked": 403, "imap_invalid_request": 422,
    "imap_tls_failed": 502, "imap_unavailable": 502, "imap_config_required": 503,
    "imap_charset_unsupported": 422,
}


def _fail(error: EmailProviderError) -> HTTPException:
    status = _HTTP_STATUS.get(error.code, 424)  # 424: the provider failed, not this API
    return HTTPException(status, f"{error.category} — {error.user_message}")


def _audit(user: User, action: str, decision: str = "ALLOW", reason: str = "ok", **extra) -> None:
    resource_id = extra.pop("account_id", None)
    log_event(user_id=user.id, username=user.username, role=user.role, action=action, decision=decision,
              resource_type="email_account", resource_id=resource_id or "redacted", reason=reason, extra=extra or None)


class AccountPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_enabled: bool | None = None
    is_primary: bool | None = None
    label: str | None = Field(default=None, max_length=80)


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, max_length=200)
    from_: str | None = Field(default=None, alias="from", max_length=254)
    subject: str | None = Field(default=None, max_length=200)
    since: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    before: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    unread_only: bool = False
    limit: int | None = Field(default=None, ge=1, le=25)
    cursor: str | None = Field(default=None, max_length=2048)


class RefIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: str = Field(min_length=10, max_length=2048)


class IMAPAccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email_address: str = Field(min_length=3, max_length=320, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    label: str | None = Field(default=None, max_length=80)
    host: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9.-]+$")
    port: int = Field(ge=1, le=65535)
    tls_mode: str = Field(pattern=r"^(implicit_tls|starttls)$")
    username: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=500)

    @field_validator("username", "password")
    @classmethod
    def reject_control_characters(cls, value):
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Control characters are not allowed.")
        return value

    @model_validator(mode="after")
    def secure_port_matches_tls(self):
        if (self.tls_mode, self.port) not in (("implicit_tls", 993), ("starttls", 143)):
            raise ValueError("Choose port 993 for implicit TLS or port 143 for STARTTLS.")
        return self


class IMAPSearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(default="", max_length=200)
    sender: str = Field(default="", max_length=254)
    limit: int = Field(default=20, ge=1, le=25)

    @field_validator("text", "sender")
    @classmethod
    def reject_control_characters(cls, value):
        # Refused, never stripped: a malicious value is not turned into another search.
        # The IMAP adapter applies the same check again (defense in depth).
        try:
            return safe_value(value, 254)
        except MailboxError:
            raise ValueError("Control characters are not allowed in an IMAP search.") from None


class IMAPReadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    uid: str = Field(min_length=1, max_length=20, pattern=r"^[0-9]+$")


@router.get("/api/connectivity/email-providers")
def email_providers(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"providers": service.providers_status(db, user.id)}


@router.get(PREFIX)
def email_accounts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Account metadata only: one session, a fixed number of grouped queries,
    no per-account connection or lock. It reads committed state, so a
    committed suspension already hides the account; message reads keep the
    account lease."""
    accounts = accessible_accounts(db, user, "email.account.list")
    ids = [a.id for a in accounts]
    sharing, owners, consent_suspended = {}, {}, set()
    if ids:
        sharing = {row.connection_id: row for row in db.scalars(
            select(EmailAccountSharing).where(EmailAccountSharing.connection_id.in_(ids)))}
        consent_suspended = set(db.scalars(select(EmailAccessSuspension.connection_id).where(
            EmailAccessSuspension.connection_id.in_(ids),
            EmailAccessSuspension.operation == "OWNER_CONSENT_REVOKE")))
        owners = {row.id: row for row in db.scalars(select(User).where(User.id.in_({a.user_id for a in accounts})))}
    return {"accounts": [{**service.public_account(a), "owner_id": str(a.user_id),
                          "ownership": "personal" if a.user_id == user.id else "shared",
                          # a pending consent withdrawal is already effective
                          "owner_consent": bool(sharing.get(a.id) and sharing[a.id].owner_consent) and a.id not in consent_suspended,
                          "owner_name": owners[a.user_id].full_name if a.user_id != user.id and a.user_id in owners else None}
                         for a in accounts], "providers": service.providers_status(db, user.id)}


def _account_access(db: Session, user: User, connection_id: str, permission: str) -> EmailConnection:
    account = db.get(EmailConnection, connection_id)
    if account is None or not allowed(db, user, account, permission):
        _audit(user, "EMAIL_ACCESS_CHECK", decision="DENY", reason=permission, account_id=connection_id)
        raise HTTPException(404, "Compte email introuvable ou inaccessible.")
    return account


def deny_before_lease(permission: str):
    """Refuse at once, before waiting for the account lease: a committed
    suspension (or any missing right) never queues behind an in-flight read.
    The route checks again under the lease and after the provider answered."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            _account_access(kwargs["db"], kwargs["user"], kwargs["connection_id"], permission)
            return function(*args, **kwargs)
        return wrapped
    return decorate


def _still_allowed(db: Session, user: User, account: EmailConnection, permission: str) -> None:
    """After the provider answered: a suspension committed meanwhile (it does
    not wait for this lease) means the result is discarded, never returned."""
    if not allowed(db, user, account, permission):
        _audit(user, "EMAIL_ACCESS_CHECK", decision="DENY", reason="access_changed_during_request",
               account_id=str(account.id))
        raise HTTPException(404, "Compte email introuvable ou inaccessible.")


@router.post(PREFIX + "/imap")
def imap_account_add(payload: IMAPAccountIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        account = service.add_imap_account(db, user.id, **payload.model_dump())
    except EmailProviderError as error:
        _audit(user, "EMAIL_IMAP_CONNECT", decision="ERROR", reason=error.code)
        raise _fail(error) from None
    _audit(user, "EMAIL_IMAP_CONNECTED", reason="credentials_verified")
    return {"account": account, "accounts": service.list_accounts(db, user.id)}


@router.post(PREFIX + "/{connection_id}/imap/search")
@deny_before_lease("email.search")
@lock_account_route
def imap_search(connection_id: str, payload: IMAPSearchIn, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    account = _account_access(db, user, connection_id, "email.search")
    try:
        messages = service.imap_search(db, account.user_id, connection_id, **payload.model_dump())
    except EmailProviderError as error:
        raise _fail(error) from None
    _still_allowed(db, user, account, "email.search")
    _audit(user, "EMAIL_IMAP_SEARCH", result_count=len(messages), account_id=connection_id)
    return {"messages": messages}


@router.post(PREFIX + "/{connection_id}/imap/read")
@deny_before_lease("email.read")
@lock_account_route
def imap_read(connection_id: str, payload: IMAPReadIn, db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    account = _account_access(db, user, connection_id, "email.read")
    try:
        message = service.imap_read(db, account.user_id, connection_id, payload.uid)
    except EmailProviderError as error:
        raise _fail(error) from None
    _still_allowed(db, user, account, "email.read")
    _audit(user, "EMAIL_IMAP_READ", account_id=connection_id)
    return {"message": message}


@router.post(PREFIX + "/{provider}/oauth/start")
def oauth_start(provider: str, reconnect: str | None = None, db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    if provider not in ADAPTERS:
        raise HTTPException(404, "Fournisseur inconnu.")
    try:
        url, binding = service.start_authorization(db, user.id, provider, reconnect_id=reconnect)
    except EmailProviderError as error:
        raise _fail(error) from None
    _audit(user, "EMAIL_OAUTH_STARTED", reason="consent_requested", provider=provider)
    response = JSONResponse({"url": url})
    secure = get_settings().email_frontend_redirect_uri.startswith("https://")
    response.set_cookie(oauth.BINDING_COOKIE, binding, max_age=oauth.STATE_TTL_SECONDS, httponly=True,
                        samesite="lax", secure=secure, path="/api/connectivity")
    return response


def _callback(provider: str, request: Request, db: Session) -> RedirectResponse:
    front = get_settings().email_frontend_redirect_uri
    params = request.query_params
    outcome = "connected"
    try:
        user_id, _ = service.complete_authorization(
            db, provider, state=params.get("state"), code=params.get("code"),
            binding=request.cookies.get(oauth.BINDING_COOKIE),
            error=params.get("error"), error_description=params.get("error_description"),
        )
        user = db.get(User, user_id)
        if user is not None:
            _audit(user, "EMAIL_ACCOUNT_CONNECTED", reason="consent_granted", provider=provider)
    except EmailProviderError as error:
        outcome = error.code
    except Exception:  # noqa: BLE001 - never a 500 page on the provider's redirect
        outcome = "provider_unavailable"
    # No code, token or provider message travels back to the frontend.
    response = RedirectResponse(f"{front}?email_oauth={outcome}&provider={provider}", status_code=303)
    response.delete_cookie(oauth.BINDING_COOKIE, path="/api/connectivity")
    return response


# Callback paths are fixed: they are registered as-is with each provider.
@router.get("/api/connectivity/gmail/callback")
def gmail_callback(request: Request, db: Session = Depends(get_db)):
    return _callback("gmail", request, db)


@router.get("/api/connectivity/outlook/callback")
def outlook_callback(request: Request, db: Session = Depends(get_db)):
    return _callback("outlook", request, db)


@router.get("/api/connectivity/yahoo/callback")
def yahoo_callback(request: Request, db: Session = Depends(get_db)):
    return _callback("yahoo", request, db)


@router.patch(PREFIX + "/{connection_id}")
@lock_account_route
def account_update(connection_id: str, payload: AccountPatch, db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    try:
        accounts = service.update_account(db, user.id, connection_id, **payload.model_dump(exclude_unset=True))
    except EmailProviderError as error:
        raise _fail(error) from None
    _audit(user, "EMAIL_ACCOUNT_UPDATED", reason="settings_changed", fields=sorted(payload.model_fields_set))
    return {"accounts": accounts}


@router.delete(PREFIX + "/{connection_id}")
@lock_account_route
def account_disconnect(connection_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        result = service.disconnect(db, user.id, connection_id)
    except EmailProviderError as error:
        raise _fail(error) from None
    _audit(user, "EMAIL_ACCOUNT_DISCONNECTED", reason=f"revocation_{result['revocation']}")
    return result


@router.post(PREFIX + "/{connection_id}/test")
@lock_account_route
def account_test(connection_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        account = service.test_connection(db, user.id, connection_id)
    except EmailProviderError as error:
        _audit(user, "EMAIL_ACCOUNT_TEST", decision="ERROR", reason=error.code)
        raise _fail(error) from None
    _audit(user, "EMAIL_ACCOUNT_TEST")
    return {"account": account}


@router.post(PREFIX + "/{connection_id}/refresh-status")
@lock_account_route
def account_refresh_status(connection_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    try:
        return {"account": service.refresh_status(db, user.id, connection_id)}
    except EmailProviderError as error:
        raise _fail(error) from None


@router.post(PREFIX + "/{connection_id}/messages/search")
@deny_before_lease("email.search")
@lock_account_route
def messages_search(connection_id: str, payload: SearchIn, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    account = _account_access(db, user, connection_id, "email.search")
    from datetime import datetime

    def day(value):
        return datetime.fromisoformat(value + "T00:00:00+00:00") if value else None

    sender = payload.from_
    query = EmailQuery(text=payload.text, subject=payload.subject,
                       from_address=sender if sender and "@" in sender else None,
                       from_name=sender if sender and "@" not in sender else None,
                       received_after=day(payload.since), received_before=day(payload.before),
                       unread_only=payload.unread_only, limit=service.clamp_limit(payload.limit))
    has_filters = any([payload.text, payload.subject, sender])
    try:
        result = service.search(db, account.user_id, connection_id, query, payload.cursor, recent=not has_filters)
    except EmailProviderError as error:
        _audit(user, "EMAIL_SEARCH", decision="ERROR", reason=error.code)
        raise _fail(error) from None
    _still_allowed(db, user, account, "email.search")
    _audit(user, "EMAIL_SEARCH", result_count=len(result["items"]), account_id=connection_id)
    return result


@router.post(PREFIX + "/{connection_id}/messages/read")
@deny_before_lease("email.read")
@lock_account_route
def messages_read(connection_id: str, payload: RefIn, db: Session = Depends(get_db),
                  user: User = Depends(get_current_user)):
    account = _account_access(db, user, connection_id, "email.read")
    try:
        ref_connection, _ = service.parse_ref(payload.ref)
        if ref_connection != connection_id:
            raise EmailProviderError("message_not_found")
        result = service.get_message(db, account.user_id, payload.ref)
    except EmailProviderError as error:
        raise _fail(error) from None
    _still_allowed(db, user, account, "email.read")
    _audit(user, "EMAIL_READ", account_id=connection_id)
    return result


@router.post(PREFIX + "/{connection_id}/threads/read")
@deny_before_lease("email.read")
@lock_account_route
def threads_read(connection_id: str, payload: RefIn, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    account = _account_access(db, user, connection_id, "email.read")
    try:
        ref_connection, _ = service.parse_ref(payload.ref)
        if ref_connection != connection_id:
            raise EmailProviderError("message_not_found")
        result = service.get_thread(db, account.user_id, payload.ref)
    except EmailProviderError as error:
        raise _fail(error) from None
    _still_allowed(db, user, account, "email.read")
    _audit(user, "EMAIL_THREAD_READ", message_count=len(result["messages"]), account_id=connection_id)
    return result
