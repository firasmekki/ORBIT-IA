"""Suspension-first revocation, in-flight reads, connection pool capacity and
bounded account leases - real PostgreSQL (orbitia_test), several independent
sessions and threads, synthetic mailboxes only (FakeMail / patched provider).
"""
import asyncio
import os
import threading
import time
import uuid
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text

from app.core.database import SessionLocal, get_db
from app.core.deps import get_current_user
from app.models.audit import AuditLog
from app.models.chat import Conversation, Message
from app.models.email_access import EmailAccessGrant, EmailAccessSuspension, EmailAccountSharing
from app.models.email_connection import EmailConnection
from app.policy import email_access
from app.policy.email_access import AccountLockTimeout, account_lock, allowed
from app.routers import email_accounts, email_permissions
from email_support import FakeMail, connect, gmail_message, install, use_settings

PREFIX = "/api/connectivity/email-accounts"
ADMIN = "/api/admin/email-accounts"
ALL = ["email.account.list", "email.search", "email.read", "email.summarize"]


def _api(user, *routers):
    """A client whose every request gets its own SessionLocal session, like a real worker."""
    app = FastAPI()
    for router in routers:
        app.include_router(router)

    def session_dependency():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = session_dependency
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app, raise_server_exceptions=False)


def _suspensions(account_id) -> int:
    with SessionLocal() as session:
        return session.query(EmailAccessSuspension).filter_by(connection_id=account_id).count()


def _shared_account(db, monkeypatch, *, owner, director, grants, fake=None):
    if fake is None:
        use_settings(monkeypatch)
        fake = FakeMail()
        fake.gmail_messages = [gmail_message("m-1"), gmail_message("m-2", subject="Relance")]
        install(monkeypatch, fake)
    account = connect(db, owner, "gmail", fake)
    assert _api(owner, email_permissions.router).put(f"{PREFIX}/{account.id}/sharing-consent",
                                                     json={"owner_consent": True}).status_code == 200
    admin = _api(director, email_permissions.router)
    created = []
    for principal_type, principal, permissions in grants:
        response = admin.post(f"{ADMIN}/{account.id}/grants", json={
            "principal_type": principal_type, "principal": principal, "permissions": permissions})
        assert response.status_code == 200, response.text
        created.append(response.json())
    return account, created, fake


def _hold_lease(account_id):
    """A chat turn holding the account lease (same lock as async_account_lock)."""
    held, release = threading.Event(), threading.Event()

    def turn():
        with account_lock(None, str(account_id)):
            held.set()
            release.wait(60)

    thread = threading.Thread(target=turn)
    thread.start()
    assert held.wait(5)
    return release, thread


def test_revocation_is_persisted_before_waiting_and_reconciled_after(db, make_test_user, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    owner = make_test_user(username=f"cc_owner_{suffix}", role="EMPLOYEE")
    director = make_test_user(username=f"cc_dir_{suffix}", role="DIRECTOR")
    hr = make_test_user(username=f"cc_hr_{suffix}", role="HR")
    colleague = make_test_user(username=f"cc_col_{suffix}", role="ACCOUNTANT")
    account, (hr_grant, colleague_grant), fake = _shared_account(db, monkeypatch, owner=owner, director=director, grants=[
        ("role", "HR", ALL), ("user", str(colleague.id), ALL)])
    second, _, _ = _shared_account(db, monkeypatch, owner=colleague, director=director, grants=[("role", "HR", ALL)],
                                   fake=fake)
    hr_api, admin_api = _api(hr, email_accounts.router), _api(director, email_permissions.router)
    item = hr_api.post(f"{PREFIX}/{account.id}/messages/search", json={"limit": 1}).json()["items"][0]
    monkeypatch.setattr(email_permissions, "REVOCATION_LOCK_WAIT_SECONDS", 3)

    # 1. a chat turn holds the account lease (as during a 240 s summary)
    release, turn = _hold_lease(account.id)
    try:
        # 2. another worker revokes HR's grant
        result = {}
        revoker = threading.Thread(target=lambda: result.setdefault(
            "response", admin_api.delete(f"{ADMIN}/{account.id}/grants/{hr_grant['id']}")))
        started = time.monotonic()
        revoker.start()
        # 3. the suspension is committed while the revocation is still waiting for the lease
        while _suspensions(account.id) == 0 and time.monotonic() - started < 2:
            time.sleep(0.02)
        assert _suspensions(account.id) == 1
        assert revoker.is_alive(), "the suspension exists before the lease wait ends"
        # 4. new searches and reads are refused at once, without queueing behind the lease
        for method, path, payload in (
                ("post", f"{PREFIX}/{account.id}/messages/search", {"limit": 1}),
                ("post", f"{PREFIX}/{account.id}/messages/read", {"ref": item["ref"]}),
                ("post", f"{PREFIX}/{account.id}/threads/read", {"ref": item["thread_ref"]})):
            asked = time.monotonic()
            response = getattr(hr_api, method)(path, json=payload)
            assert response.status_code == 404 and time.monotonic() - asked < 1.5, (path, response.status_code)
        listed = [a["id"] for a in hr_api.get(PREFIX).json()["accounts"]]
        assert str(account.id) not in listed and str(second.id) in listed
        # another account stays readable, and the other beneficiary keeps its rights
        assert hr_api.post(f"{PREFIX}/{second.id}/messages/search", json={"limit": 1}).status_code == 200
        with SessionLocal() as session:
            assert allowed(session, colleague, session.get(EmailConnection, account.id), "email.read")
            assert allowed(session, owner, session.get(EmailConnection, account.id), "email.read")
        # 6. the lease wait times out: pending, suspension kept, never reported as done
        revoker.join(10)
        response = result["response"]
        assert response.status_code == 202, response.text
        body = response.json()
        assert body["pending"] is True and body["revoked"] is False
        assert time.monotonic() - started >= 2.5
        assert _suspensions(account.id) == 1
        db.expire_all()
        assert db.get(EmailAccessGrant, uuid.UUID(hr_grant["id"])) is not None, "finalization did not run"
    finally:
        release.set()
        turn.join(5)

    # 7. lease free: reconciliation completes the revocation atomically
    retry = admin_api.post(f"{ADMIN}/{account.id}/suspensions/{body['suspension_id']}/retry", json={})
    assert retry.status_code == 200 and retry.json()["already_completed"] is False
    db.expire_all()
    assert db.get(EmailAccessGrant, uuid.UUID(hr_grant["id"])) is None
    assert db.get(EmailAccessGrant, uuid.UUID(colleague_grant["id"])) is not None
    assert _suspensions(account.id) == 0
    audits = db.query(AuditLog).filter(AuditLog.action == "EMAIL_ACCESS_REVOKED",
                                       AuditLog.resource_id == str(account.id)).all()
    assert len(audits) == 1 and audits[0].extra["suspension_id"] == body["suspension_id"]
    assert audits[0].extra["grant_id"] == hr_grant["id"] and audits[0].extra["reconciled"] is True
    assert hr_api.post(f"{PREFIX}/{account.id}/messages/search", json={"limit": 1}).status_code == 404
    # 8. repeating the reconciliation changes nothing
    again = admin_api.post(f"{ADMIN}/{account.id}/suspensions/{body['suspension_id']}/retry", json={})
    assert again.status_code == 200 and again.json()["already_completed"] is True
    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "EMAIL_ACCESS_REVOKED",
                                     AuditLog.resource_id == str(account.id)).count() == 1
    assert admin_api.delete(f"{ADMIN}/{account.id}/grants/{hr_grant['id']}").json() == {"revoked": True, "already_revoked": True}


def test_revocation_without_contention_completes_immediately(db, make_test_user, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    owner = make_test_user(username=f"cn_owner_{suffix}", role="EMPLOYEE")
    director = make_test_user(username=f"cn_dir_{suffix}", role="DIRECTOR")
    hr = make_test_user(username=f"cn_hr_{suffix}", role="HR")
    account, (grant,), _ = _shared_account(db, monkeypatch, owner=owner, director=director, grants=[("role", "HR", ALL)])
    response = _api(director, email_permissions.router).delete(f"{ADMIN}/{account.id}/grants/{grant['id']}")
    assert response.status_code == 200 and response.json() == {"revoked": True}
    assert _suspensions(account.id) == 0
    with SessionLocal() as session:
        assert not allowed(session, hr, session.get(EmailConnection, account.id), "email.read")


def test_a_provider_read_started_before_the_suspension_returns_nothing(db, make_test_user, monkeypatch):
    suffix = uuid.uuid4().hex[:6]
    owner = make_test_user(username=f"if_owner_{suffix}", role="EMPLOYEE")
    director = make_test_user(username=f"if_dir_{suffix}", role="DIRECTOR")
    hr = make_test_user(username=f"if_hr_{suffix}", role="HR")
    account, (grant,), _ = _shared_account(db, monkeypatch, owner=owner, director=director, grants=[("role", "HR", ALL)])
    monkeypatch.setattr(email_permissions, "REVOCATION_LOCK_WAIT_SECONDS", 1)
    entered, release_provider = threading.Event(), threading.Event()

    def slow_search(*_args, **_kwargs):
        entered.set()
        assert release_provider.wait(10)
        return {"items": [{"ref": "r", "thread_ref": None, "subject": "CONFIDENTIAL_SUBJECT_XYZ"}], "next_cursor": None, "limit": 1}

    monkeypatch.setattr("app.connectivity.email_accounts.service.search", slow_search)
    hr_api, admin_api = _api(hr, email_accounts.router), _api(director, email_permissions.router)
    read = {}
    reader = threading.Thread(target=lambda: read.setdefault(
        "response", hr_api.post(f"{PREFIX}/{account.id}/messages/search", json={"limit": 1})))
    reader.start()
    assert entered.wait(5)
    revoked = admin_api.delete(f"{ADMIN}/{account.id}/grants/{grant['id']}")
    assert revoked.status_code == 202 and _suspensions(account.id) == 1
    release_provider.set()
    reader.join(10)
    assert read["response"].status_code == 404
    assert "CONFIDENTIAL_SUBJECT_XYZ" not in read["response"].text
    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "EMAIL_ACCESS_CHECK",
                                     AuditLog.reason == "access_changed_during_request").count() == 1
    retry = admin_api.post(f"{ADMIN}/{account.id}/suspensions/{revoked.json()['suspension_id']}/retry", json={})
    assert retry.status_code == 200 and _suspensions(account.id) == 0


def test_a_chat_turn_started_before_the_suspension_returns_no_email_data(db, make_test_user, monkeypatch):
    from app.agent.email_turn import run_email_turn

    suffix = uuid.uuid4().hex[:6]
    owner = make_test_user(username=f"ct_owner_{suffix}", role="EMPLOYEE")
    director = make_test_user(username=f"ct_dir_{suffix}", role="DIRECTOR")
    hr = make_test_user(username=f"ct_hr_{suffix}", role="HR")
    account, (grant,), _ = _shared_account(db, monkeypatch, owner=owner, director=director, grants=[("role", "HR", ALL)])
    monkeypatch.setattr(email_permissions, "REVOCATION_LOCK_WAIT_SECONDS", 1)
    entered, release_provider = threading.Event(), threading.Event()

    def slow_search(*_args, **_kwargs):
        entered.set()
        assert release_provider.wait(10)
        return {"items": [{"ref": f"{account.id}:m-1", "message_id": "m-1", "subject": "CONFIDENTIAL_SUBJECT_XYZ",
                           "sender": {"address": "x@example.test", "name": None}, "received_at": None, "snippet": "",
                           "web_link": None, "has_attachments": False, "is_unread": False}], "next_cursor": None, "limit": 3}

    monkeypatch.setattr("app.connectivity.email_accounts.service.search", slow_search)
    outcome = {}

    async def local_model(*_args, **_kwargs):
        raise AssertionError("no summary for a listing")

    turn = threading.Thread(target=lambda: outcome.setdefault("result", asyncio.run(run_email_turn(
        user_id=str(hr.id), message="Montre mes derniers emails", last_reference_context=None,
        timezone_name="UTC", complete_json=local_model, now=datetime(2026, 10, 30, 10, 0, tzinfo=UTC)))))
    turn.start()
    assert entered.wait(10)
    revoked = _api(director, email_permissions.router).delete(f"{ADMIN}/{account.id}/grants/{grant['id']}")
    assert revoked.status_code == 202, "the chat turn holds the lease; the suspension is already effective"
    release_provider.set()
    turn.join(15)
    result = outcome["result"]
    assert result.email_results is None and result.reference_context is None
    assert "CONFIDENTIAL_SUBJECT_XYZ" not in result.answer
    assert "a changé pendant la demande" in result.answer


@pytest.mark.parametrize("count", [1, 5, 16, 30])
def test_account_list_uses_one_connection_whatever_the_number_of_mailboxes(db, make_test_user, monkeypatch, count):
    use_settings(monkeypatch)
    suffix = uuid.uuid4().hex[:6]
    director = make_test_user(username=f"pl_dir_{suffix}", role="DIRECTOR")
    hr = make_test_user(username=f"pl_hr_{suffix}", role="HR")
    colleague = make_test_user(username=f"pl_col_{suffix}", role="EMPLOYEE")
    owners = [make_test_user(username=f"pl_own_{suffix}_{i}", role="EMPLOYEE") for i in range(count)]
    accounts = []
    for i, owner in enumerate(owners):
        account = EmailConnection(user_id=owner.id, provider="gmail", email_address=f"pool{i}@example.test",
                                  external_account_id=f"pool-{suffix}-{i}", status="connected")
        db.add(account)
        accounts.append(account)
    db.flush()
    expected_hr, expected_colleague = set(), set()
    for i, account in enumerate(accounts):
        if i % 3:
            continue  # not shared
        db.add(EmailAccountSharing(connection_id=account.id, owner_consent=True))
        grant = EmailAccessGrant(connection_id=account.id, principal_type="role", principal="HR",
                                 permissions=["email.account.list"], granted_by=director.id)
        db.add(grant)
        db.add(EmailAccessGrant(connection_id=account.id, principal_type="user", principal=str(colleague.id),
                                permissions=["email.account.list"], granted_by=director.id))
        db.flush()
        expected_colleague.add(str(account.id))
        if i % 6 == 0 and i:
            db.add(EmailAccessSuspension(connection_id=account.id, operation="GRANT_REVOKE", grant_id=grant.id,
                                         principal_type="role", principal="HR", requested_by=director.id))
        else:
            expected_hr.add(str(account.id))
    db.commit()

    from app.core import database
    stats = {"out": 0, "max": 0, "checkouts": 0}

    def checkout(*_args):
        stats["out"] += 1
        stats["checkouts"] += 1
        stats["max"] = max(stats["max"], stats["out"])

    def checkin(*_args):
        stats["out"] -= 1

    event.listen(database.engine, "checkout", checkout)
    event.listen(database.engine, "checkin", checkin)
    monkeypatch.setattr(database.engine.pool, "_timeout", 3)
    try:
        for user, expected in ((hr, expected_hr), (colleague, expected_colleague), (owners[0], {str(accounts[0].id)})):
            stats.update(out=0, max=0, checkouts=0)
            started = time.monotonic()
            response = _api(user, email_accounts.router).get(PREFIX)
            assert response.status_code == 200, response.text
            assert {a["id"] for a in response.json()["accounts"]} == expected
            assert stats["max"] == 1 and stats["checkouts"] == 1, (count, stats)
            assert stats["out"] == 0, "the connection was returned to the pool"
            assert database.engine.pool.checkedout() == 0
            assert time.monotonic() - started < 5
        print(f"\nPOOL count={count} connections_per_list=1 max_concurrent=1")
    finally:
        event.remove(database.engine, "checkout", checkout)
        event.remove(database.engine, "checkin", checkin)


def test_history_with_unknown_provenance_takes_no_account_lock(db, make_test_user, monkeypatch):
    from app.routers import chat as chat_router

    user = make_test_user(username=f"hl_{uuid.uuid4().hex[:6]}", role="HR")
    for i in range(30):
        owner = make_test_user(username=f"hl_own_{uuid.uuid4().hex[:6]}", role="EMPLOYEE")
        db.add(EmailConnection(user_id=owner.id, provider="gmail", email_address=f"h{i}@example.test",
                               external_account_id=f"hl-{i}-{uuid.uuid4().hex[:4]}", status="connected"))
    conv = Conversation(user_id=user.id, title="Historique")
    db.add(conv)
    db.flush()
    db.add(Message(conversation_id=conv.id, role="assistant", content="LEGACY_EMAIL_SECRET", answer_mode="email",
                   email_results={"type": "email_results", "items": []}))
    db.add(Message(conversation_id=conv.id, role="assistant", content="Réponse ordinaire"))
    db.commit()

    def no_lock(*_args, **_kwargs):
        raise AssertionError("history must not take account leases")
    monkeypatch.setattr(email_access, "account_lock", no_lock)
    detail = chat_router.get_conversation(conv.id, db=db, user=user)
    contents = [m.content for m in detail.messages]
    assert "LEGACY_EMAIL_SECRET" not in contents and "Réponse ordinaire" in contents


def test_lock_timeout_is_transaction_local_and_connections_come_back_clean(monkeypatch):
    engine = create_engine(os.environ["DATABASE_URL"], pool_size=2, max_overflow=0, future=True)
    monkeypatch.setattr("app.core.database.engine", engine)
    monkeypatch.setattr(email_access, "ACCOUNT_LOCK_TIMEOUT_SECONDS", 0.3)
    account_id = str(uuid.uuid4())
    try:
        with account_lock(None, account_id):
            pass
        held, release = threading.Event(), threading.Event()

        def holder():
            with account_lock(None, account_id):
                held.set()
                release.wait(10)

        thread = threading.Thread(target=holder)
        thread.start()
        assert held.wait(5)
        started = time.monotonic()
        with pytest.raises(AccountLockTimeout):
            with account_lock(None, account_id):
                pass
        assert time.monotonic() - started < 3, "the wait is bounded"
        release.set()
        thread.join(5)
        # Both pooled connections: no leftover lock_timeout, no leftover advisory lock.
        with engine.connect() as first, engine.connect() as second:
            for conn in (first, second):
                assert conn.execute(text("SHOW lock_timeout")).scalar() == "0"
                assert conn.execute(text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                                         "AND pid = pg_backend_pid()")).scalar() == 0
        with account_lock(None, account_id):
            pass
    finally:
        engine.dispose()


def test_a_busy_account_is_a_503_not_a_500(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail()
    install(monkeypatch, fake)
    owner = make_test_user(username=f"busy_{uuid.uuid4().hex[:6]}", role="EMPLOYEE")
    account = connect(db, owner, "gmail", fake)
    monkeypatch.setattr(email_access, "ACCOUNT_LOCK_TIMEOUT_SECONDS", 0.5)
    release, turn = _hold_lease(account.id)
    try:
        response = _api(owner, email_accounts.router).patch(f"{PREFIX}/{account.id}", json={"label": "Pro"})
        assert response.status_code == 503 and "réessayez" in response.json()["detail"]
    finally:
        release.set()
        turn.join(5)


def test_a_chat_turn_that_cannot_get_the_lease_answers_busy_without_reading(db, make_test_user, monkeypatch):
    """Another read holds the lease for the whole allowed wait: the turn gives a
    controlled answer - no HTTP 500, no provider call, no email data, no bypass."""
    from app.agent import email_turn
    from app.agent.email_turn import ACCOUNT_BUSY_ANSWER, run_email_turn

    use_settings(monkeypatch)
    fake = FakeMail()
    fake.gmail_messages = [gmail_message("m-1", subject="CONFIDENTIAL_SUBJECT_XYZ")]
    install(monkeypatch, fake)
    owner = make_test_user(username=f"busy_turn_{uuid.uuid4().hex[:6]}", role="EMPLOYEE")
    account = connect(db, owner, "gmail", fake)
    monkeypatch.setattr(email_access, "ACCOUNT_LOCK_TIMEOUT_SECONDS", 1)
    provider_calls = []
    monkeypatch.setattr("app.connectivity.email_accounts.service.search", lambda *a, **k: provider_calls.append("search"))
    monkeypatch.setattr("app.connectivity.email_accounts.service.get_message", lambda *a, **k: provider_calls.append("read"))

    async def model(*_args, **_kwargs):
        raise AssertionError("the local model must not be called")

    release, holder = _hold_lease(account.id)
    try:
        fake.requests.clear()
        started = time.monotonic()
        listed = asyncio.run(run_email_turn(user_id=str(owner.id), message="Montre mes derniers emails",
                                            last_reference_context=None, timezone_name="UTC", complete_json=model,
                                            now=datetime(2026, 10, 30, 10, 0, tzinfo=UTC)))
        waited = time.monotonic() - started
        account_dict = {"id": str(account.id), "provider": "gmail", "provider_label": "Gmail",
                        "email_address": account.email_address, "label": None}
        opened = asyncio.run(email_turn._detail(str(owner.id), account_dict, f"{account.id}:m-1",
                                                email_turn.resolve_timezone("UTC"), model))
        for result in (listed, opened):
            assert result.answer == ACCOUNT_BUSY_ANSWER and result.degraded is True
            assert result.email_results is None and result.reference_context is None
            assert "CONFIDENTIAL_SUBJECT_XYZ" not in result.answer
            assert result.tool_trace[0]["reason"] == "account_busy"
        assert 0.8 <= waited < 10, "the turn waited for the whole allowed time, not less, not forever"
        assert provider_calls == [] and fake.requests == [], "nothing was read from the provider"
        # The lease was never bypassed: the other read still holds it.
        with pytest.raises(AccountLockTimeout):
            with account_lock(None, str(account.id), timeout_seconds=0.2):
                pass
    finally:
        release.set()
        holder.join(5)
    # The waiting turns left no lease behind.
    with account_lock(None, str(account.id), timeout_seconds=2):
        pass
    db.expire_all()
    events = db.query(AuditLog).filter(AuditLog.action == "EMAIL_CHAT_ACCOUNT_BUSY").all()
    assert len(events) == 2
    for entry in events:
        assert entry.decision == "ERROR" and entry.reason == "account_lease_timeout"
        assert entry.resource_id == str(account.id) and entry.extra is None, "no confidential content in the audit"
