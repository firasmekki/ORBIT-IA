"""Current-access checks and selective masking for persisted email answers."""
import uuid

from app.models.chat import Message
from app.policy.email_access import allowed

REVOKED_EMAIL_TEXT = "Les résultats email de ce message ne sont plus accessibles car les droits ont changé."
HISTORY_PERMISSIONS = ("email.account.list", "email.read", "email.summarize")


def source_account_ids(message: Message) -> tuple[set[str], bool]:
    """Return trusted persisted account provenance and whether provenance is unknown.

    New rows use the server-populated column. Older rows have one account in
    email_results. An email-mode row without either source is conservatively
    treated as unknown and hidden after access changes.
    """
    raw = message.email_source_account_ids
    ids = {str(value) for value in raw if value} if isinstance(raw, list) else set()
    result = message.email_results if isinstance(message.email_results, dict) else {}
    account = result.get("account") if isinstance(result, dict) else None
    if isinstance(account, dict) and account.get("id"):
        ids.add(str(account["id"]))
    unknown = message.role == "assistant" and message.answer_mode == "email" and not ids
    return ids, unknown


def history_access_allowed(db, user, message: Message) -> bool:
    ids, unknown = source_account_ids(message)
    if unknown:
        return False
    if not ids:
        return True
    from app.models.email_connection import EmailConnection

    for account_id in ids:
        account = db.get(EmailConnection, account_id)
        if account is None or not all(allowed(db, user, account, permission) for permission in HISTORY_PERMISSIONS):
            return False
    return True


def history_access_for_messages(db, user, messages) -> dict:
    """{message.id: current access} for many messages, in a fixed number of
    queries (no per-account query, connection or lock). Same rules as
    history_access_allowed; unknown provenance is always refused."""
    from sqlalchemy import select

    from app.models.email_connection import EmailConnection
    from app.policy.email_access import allowed_map

    sources = {message.id: source_account_ids(message) for message in messages}
    wanted = set()
    for ids, _unknown in sources.values():
        wanted |= ids
    valid = []
    for value in wanted:
        try:
            valid.append(uuid.UUID(value))
        except ValueError:
            pass
    accounts = db.scalars(select(EmailConnection).where(EmailConnection.id.in_(valid))).all() if valid else []
    decisions = allowed_map(db, user, accounts, HISTORY_PERMISSIONS)
    return {message_id: (not unknown) and all(decisions.get(account_id, False) for account_id in ids)
            for message_id, (ids, unknown) in sources.items()}


def mask_email_history(message: Message) -> None:
    message.content = REVOKED_EMAIL_TEXT
    message.email_results = {"type": "email_results", "revoked": True, "items": []}
    message.reference_context = None


def message_email_sources(result: dict | None) -> list[str] | None:
    """Derive provenance from the trusted server result before persistence."""
    if not result:
        return None
    found: set[str] = set()
    account = result.get("account")
    if isinstance(account, dict) and account.get("id"):
        found.add(str(account["id"]))
    for value in result.get("source_account_ids", []) if isinstance(result, dict) else []:
        if value:
            found.add(str(value))
    return sorted(found) or None
