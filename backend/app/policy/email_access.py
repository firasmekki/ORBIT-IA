"""Email account ABAC checks and cross-process account read leases."""
from collections import defaultdict
from contextlib import contextmanager
from functools import wraps
import asyncio
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.email_access import EmailAccessGrant, EmailAccountSharing, EmailAccessSuspension
from app.models.email_connection import EmailConnection
from app.policy.rules import EMAIL_PERMISSIONS

logger = logging.getLogger("orbitia.email")

ACCOUNT_LOCK_TIMEOUT_SECONDS = 30
ACCOUNT_BUSY = "Une lecture de ce compte email est en cours ; réessayez dans quelques instants."


class AccountLockTimeout(RuntimeError):
    """The account lease could not be acquired in time (PostgreSQL lock_timeout)."""


def _is_lock_timeout(exc: DBAPIError) -> bool:
    # 55P03 lock_not_available: raised by lock_timeout while waiting.
    return getattr(getattr(exc, "orig", None), "sqlstate", None) == "55P03"


@contextmanager
def account_lock(db: Session, connection_id, *, timeout_seconds: float | None = None):
    """Hold a PostgreSQL session advisory lock until the protected operation ends.

    Session locks survive commits performed by provider token refresh code and
    coordinate API workers. The key is account-scoped; collisions only cause
    extra serialization, never broader access. Waiting is bounded: the
    lock_timeout is transaction-local (set_config(..., true)), so the pooled
    connection never keeps it. AccountLockTimeout is raised on expiry.
    """
    from app.core.database import engine

    timeout = ACCOUNT_LOCK_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
    key = f"orbit-email-account:{connection_id}"
    # Use a dedicated pinned connection. Session.commit() in token refresh
    # releases its own connection to the pool; a session lock acquired there
    # could otherwise be stranded on a pooled connection.
    connection = engine.connect()
    locked = False
    try:
        try:
            with connection.begin():
                connection.execute(text("SELECT set_config('lock_timeout', :timeout, true)"),
                                   {"timeout": f"{max(1, int(timeout * 1000))}ms"})
                connection.execute(text("SELECT pg_advisory_lock(hashtextextended(:key, 78123))"), {"key": key})
            locked = True
        except DBAPIError as exc:
            if _is_lock_timeout(exc):
                raise AccountLockTimeout("email account lock timeout") from None
            raise
        yield
    finally:
        try:
            if locked:
                connection.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 78123))"), {"key": key})
                connection.commit()
        except Exception:
            # Never return a connection that may still own the session lock:
            # invalidating closes the server session, which releases it.
            logger.warning("email account unlock failed; connection invalidated")
            connection.invalidate()
        finally:
            connection.close()


def lock_account_route(function):
    """Wrap a synchronous FastAPI account route in an account read/write lease."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        db = kwargs.get("db")
        connection_id = kwargs.get("connection_id")
        if db is None or connection_id is None:
            raise RuntimeError("account route requires db and connection_id")
        try:
            with account_lock(db, connection_id):
                return function(*args, **kwargs)
        except AccountLockTimeout:
            raise HTTPException(status_code=503, detail=ACCOUNT_BUSY) from None
    return wrapped


@asynccontextmanager
async def async_account_lock(connection_id):
    """Hold the same database lock across awaited provider/model work."""
    from app.core.database import SessionLocal

    acquired, release = threading.Event(), threading.Event()
    failures = []

    def hold():
        try:
            with SessionLocal() as db:
                with account_lock(db, connection_id):
                    acquired.set()
                    release.wait()
        except BaseException as exc:
            failures.append(exc)
            acquired.set()

    worker = asyncio.create_task(asyncio.to_thread(hold))
    try:
        await asyncio.to_thread(acquired.wait)
        if failures:
            await worker
            if isinstance(failures[0], AccountLockTimeout):
                # Busy account (another read holds the lease): a business
                # outcome for the caller, distinct from a database failure.
                raise AccountLockTimeout("email account lock timeout") from failures[0]
            raise RuntimeError("could not acquire email account lock") from failures[0]
        yield
    finally:
        release.set()
        await asyncio.shield(worker)


def _managed_confirmed(sharing) -> bool:
    return bool(sharing and sharing.organization_managed and sharing.organization_managed_confirmed_by
                and sharing.organization_managed_confirmed_at
                and sharing.organization_managed_confirmation_reason
                and sharing.organization_managed_confirmation_method)


def _delegated_allowed(user, permission: str, suspensions, sharing, grants) -> bool:
    """Decision for a non-owner on an enabled, connected account, from loaded rows."""
    # Owner access is intentionally unaffected: pending suspensions protect
    # delegated readers only.
    for suspension in suspensions:
        if suspension.operation in {"OWNER_CONSENT_REVOKE", "ORG_SHARING_REVOKE"}:
            return False
        if suspension.operation == "GRANT_REVOKE":
            matches = ((suspension.principal_type == "role" and suspension.principal == user.role)
                       or (suspension.principal_type == "user" and suspension.principal == str(user.id)))
            if matches:
                return False
    if sharing is None or not (sharing.owner_consent or _managed_confirmed(sharing)):
        return False
    for grant in grants:
        matches = (grant.principal_type == "user" and grant.principal == str(user.id)) or (
            grant.principal_type == "role" and grant.principal == user.role
        )
        if matches and permission in (grant.permissions or []):
            return True
    return False


def allowed(db: Session, user, account: EmailConnection, permission: str) -> bool:
    if permission not in EMAIL_PERMISSIONS or account.disconnected_at is not None:
        return False
    if account.user_id == user.id:
        return permission == "email.account.list" or account.is_enabled
    if not account.is_enabled:
        return False
    # Database errors propagate, so callers fail closed.
    suspensions = db.scalars(select(EmailAccessSuspension).where(
        EmailAccessSuspension.connection_id == account.id,
    )).all()
    sharing = db.get(EmailAccountSharing, account.id)
    grants = db.scalars(select(EmailAccessGrant).where(EmailAccessGrant.connection_id == account.id)).all()
    return _delegated_allowed(user, permission, suspensions, sharing, grants)


def authorized_account(db: Session, user, connection_id, permission: str) -> EmailConnection | None:
    account = db.get(EmailConnection, connection_id)
    return account if account and allowed(db, user, account, permission) else None


def allowed_map(db: Session, user, accounts, permissions) -> dict[str, bool]:
    """{str(account.id): every permission allowed}, in a fixed number of queries.

    Same rules as `allowed`, evaluated on rows loaded in bulk from this one
    session: no per-account query, connection or lock.
    """
    accounts = list(accounts)
    if any(p not in EMAIL_PERMISSIONS for p in permissions):
        return {str(a.id): False for a in accounts}
    delegated = [a.id for a in accounts if a.user_id != user.id and a.is_enabled and a.disconnected_at is None]
    suspensions, grants, sharing = defaultdict(list), defaultdict(list), {}
    if delegated:
        for row in db.scalars(select(EmailAccessSuspension).where(EmailAccessSuspension.connection_id.in_(delegated))):
            suspensions[row.connection_id].append(row)
        for row in db.scalars(select(EmailAccessGrant).where(EmailAccessGrant.connection_id.in_(delegated))):
            grants[row.connection_id].append(row)
        sharing = {row.connection_id: row for row in db.scalars(
            select(EmailAccountSharing).where(EmailAccountSharing.connection_id.in_(delegated)))}
    result = {}
    for account in accounts:
        if account.disconnected_at is not None:
            ok = False
        elif account.user_id == user.id:
            ok = all(p == "email.account.list" or account.is_enabled for p in permissions)
        elif not account.is_enabled:
            ok = False
        else:
            ok = all(_delegated_allowed(user, p, suspensions[account.id], sharing.get(account.id), grants[account.id])
                     for p in permissions)
        result[str(account.id)] = ok
    return result


def accessible_accounts(db: Session, user, permission: str):
    accounts = db.scalars(select(EmailConnection).where(EmailConnection.disconnected_at.is_(None))).all()
    decisions = allowed_map(db, user, accounts, (permission,))
    return [a for a in accounts if decisions[str(a.id)]]
