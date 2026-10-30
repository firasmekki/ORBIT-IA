import asyncio
import threading
import time
import uuid
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.database import SessionLocal
from app.core.deps import get_current_user
from app.models.email_access import EmailAccessGrant, EmailAccessSuspension
from app.models.chat import Conversation, Message
from app.routers import email_accounts, email_permissions
from email_support import FakeMail, connect, gmail_message, install, use_settings


def _client(db, user):
    app = FastAPI()
    app.include_router(email_accounts.router)
    app.include_router(email_permissions.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_personal_account_requires_owner_consent_and_grant_is_account_scoped(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="mail_owner", role="EMPLOYEE")
    director = make_test_user(username="mail_director", role="DIRECTOR")
    hr = make_test_user(username="mail_hr", role="HR")
    first = connect(db, owner, "gmail", fake)
    second = connect(db, owner, "outlook", fake)
    admin = _client(db, director)

    rejected = admin.post(f"/api/admin/email-accounts/{first.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search", "email.read", "email.summarize"]})
    assert rejected.status_code == 409

    owner_client = _client(db, owner)
    assert owner_client.put(f"/api/connectivity/email-accounts/{first.id}/sharing-consent", json={"owner_consent": True}).status_code == 200
    created = admin.post(f"/api/admin/email-accounts/{first.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search", "email.read", "email.summarize"]})
    assert created.status_code == 200, created.text

    hr_client = _client(db, hr)
    from app.connectivity.email_accounts import service
    monkeypatch.setattr(service, "get_thread", lambda *_args, **_kwargs: {"messages": []})
    listed = hr_client.get("/api/connectivity/email-accounts").json()["accounts"]
    assert [a["id"] for a in listed] == [str(first.id)]
    assert hr_client.post(f"/api/connectivity/email-accounts/{second.id}/messages/search", json={}).status_code == 404
    search = hr_client.post(f"/api/connectivity/email-accounts/{first.id}/messages/search", json={"limit": 1})
    assert search.status_code == 200
    item = search.json()["items"][0]
    assert hr_client.post(f"/api/connectivity/email-accounts/{first.id}/messages/read", json={"ref": item["ref"]}).status_code == 200
    assert hr_client.post(f"/api/connectivity/email-accounts/{first.id}/threads/read", json={"ref": item["thread_ref"]}).status_code == 200
    assert hr_client.patch(f"/api/connectivity/email-accounts/{first.id}", json={"label": "Takeover"}).status_code == 404
    assert hr_client.delete(f"/api/connectivity/email-accounts/{first.id}").status_code == 404

    assert admin.delete(f"/api/admin/email-accounts/{first.id}/grants/{created.json()['id']}").status_code == 200
    assert hr_client.get("/api/connectivity/email-accounts").json()["accounts"] == []
    assert hr_client.post(f"/api/connectivity/email-accounts/{first.id}/messages/search", json={"limit": 1}).status_code == 404
    assert hr_client.post(f"/api/connectivity/email-accounts/{first.id}/messages/read", json={"ref": item["ref"]}).status_code == 404
    assert hr_client.post(f"/api/connectivity/email-accounts/{first.id}/threads/read", json={"ref": item["thread_ref"]}).status_code == 404


def test_access_revoke_and_audit_are_one_atomic_change(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="atomic_owner", role="EMPLOYEE")
    director = make_test_user(username="atomic_director", role="DIRECTOR")
    account = connect(db, owner, "gmail", fake)
    owner_client = _client(db, owner)
    owner_client.put(f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": True})
    admin = _client(db, director)
    grant = admin.post(f"/api/admin/email-accounts/{account.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.search", "email.read"]}).json()
    hr = make_test_user(username="atomic_hr", role="HR")
    hr_client = _client(db, hr)
    initial_search = hr_client.post(f"/api/connectivity/email-accounts/{account.id}/messages/search", json={"limit": 1})
    assert initial_search.status_code == 200
    item = initial_search.json()["items"][0]
    independent = make_test_user(username="atomic_independent", role="EMPLOYEE")
    other_grant = admin.post(f"/api/admin/email-accounts/{account.id}/grants", json={
        "principal_type": "user", "principal": str(independent.id), "permissions": ["email.read"]}).json()

    def audit_failure(*_args, **_kwargs):
        raise RuntimeError("simulated audit insert failure")

    with monkeypatch.context() as failing:
        failing.setattr(email_permissions, "_audit", audit_failure)
        admin = TestClient(admin.app, raise_server_exceptions=False)
        response = admin.delete(f"/api/admin/email-accounts/{account.id}/grants/{grant['id']}")
    assert response.status_code == 503
    assert "pu être confirmée" in response.json()["detail"]
    assert "suspension reste active" in response.json()["detail"]
    db.expire_all()
    assert db.get(EmailAccessGrant, grant["id"]) is not None
    AuditLog = __import__("app.models.audit", fromlist=["AuditLog"]).AuditLog
    assert not db.query(AuditLog).filter_by(
        action="EMAIL_ACCESS_REVOKED", resource_id=str(account.id)).first()
    pending = db.query(EmailAccessSuspension).filter_by(connection_id=account.id).one()
    from app.policy.email_access import allowed
    assert not allowed(db, hr, account, "email.read")
    assert allowed(db, independent, account, "email.read")
    assert allowed(db, owner, account, "email.account.list")
    assert hr_client.get("/api/connectivity/email-accounts").json()["accounts"] == []
    assert hr_client.post(f"/api/connectivity/email-accounts/{account.id}/messages/search", json={}).status_code == 404
    assert hr_client.post(f"/api/connectivity/email-accounts/{account.id}/messages/read", json={"ref": item["ref"]}).status_code == 404
    assert hr_client.post(f"/api/connectivity/email-accounts/{account.id}/threads/read", json={"ref": item["thread_ref"]}).status_code == 404
    assert admin.get("/api/admin/email-accounts").json()["accounts"][0]["pending_suspensions"][0]["id"] == str(pending.id)
    retried = admin.post(f"/api/admin/email-accounts/{account.id}/suspensions/{pending.id}/retry", json={})
    assert retried.status_code == 200
    assert retried.json()["already_completed"] is False
    repeated_retry = admin.post(f"/api/admin/email-accounts/{account.id}/suspensions/{pending.id}/retry", json={})
    assert repeated_retry.status_code == 200
    assert repeated_retry.json()["already_completed"] is True
    db.expire_all()
    assert db.get(EmailAccessGrant, grant["id"]) is None
    assert db.get(EmailAccessGrant, other_grant["id"]) is not None
    assert allowed(db, independent, account, "email.read")
    assert db.get(EmailAccessSuspension, pending.id) is None
    assert db.query(AuditLog).filter_by(action="EMAIL_ACCESS_REVOKED", resource_id=str(account.id)).count() == 1
    repeated = admin.delete(f"/api/admin/email-accounts/{account.id}/grants/{grant['id']}")
    assert repeated.status_code == 200 and repeated.json() == {"revoked": True, "already_revoked": True}


def test_failed_owner_consent_revoke_keeps_suspension_through_recovery_failure(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="suspend_owner", role="EMPLOYEE")
    director = make_test_user(username="suspend_director", role="DIRECTOR")
    hr = make_test_user(username="suspend_hr", role="HR")
    account = connect(db, owner, "gmail", fake)
    owner_client, admin = _client(db, owner), _client(db, director)
    owner_client.put(f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": True})
    grant = admin.post(f"/api/admin/email-accounts/{account.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search", "email.read"]}).json()

    def audit_failure(*_args, **_kwargs):
        raise RuntimeError("synthetic audit storage failure")

    with monkeypatch.context() as failing:
        failing.setattr(email_permissions, "_audit", audit_failure)
        failed = TestClient(owner_client.app, raise_server_exceptions=False).put(
            f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": False})
    assert failed.status_code == 503
    assert "suspension reste active" in failed.json()["detail"]
    db.expire_all()
    pending = db.query(EmailAccessSuspension).filter_by(connection_id=account.id).one()
    from app.policy.email_access import allowed
    assert not allowed(db, hr, account, "email.read")
    assert allowed(db, owner, account, "email.account.list")

    with monkeypatch.context() as failing:
        failing.setattr(email_permissions, "_audit", audit_failure)
        failed_retry = TestClient(admin.app, raise_server_exceptions=False).post(
            f"/api/admin/email-accounts/{account.id}/suspensions/{pending.id}/retry", json={})
    assert failed_retry.status_code == 503
    db.expire_all()
    assert db.get(EmailAccessSuspension, pending.id) is not None
    assert db.get(EmailAccessGrant, grant["id"]) is not None
    assert not allowed(db, hr, account, "email.read")

    recovered = admin.post(f"/api/admin/email-accounts/{account.id}/suspensions/{pending.id}/retry", json={})
    assert recovered.status_code == 200
    db.expire_all()
    assert db.get(EmailAccessSuspension, pending.id) is None
    assert db.get(EmailAccessGrant, grant["id"]) is None
    assert not allowed(db, hr, account, "email.read")


def test_permission_database_failure_never_becomes_an_allow(make_test_user):
    from types import SimpleNamespace
    from app.policy.email_access import allowed

    user = make_test_user(username="db_outage_hr", role="HR")
    account = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), disconnected_at=None, is_enabled=True)

    class UnavailableDatabase:
        def scalars(self, *_args, **_kwargs):
            raise RuntimeError("synthetic permissions database outage")

    try:
        allowed(UnavailableDatabase(), user, account, "email.read")
    except RuntimeError as exc:
        assert "database outage" in str(exc)
    else:
        raise AssertionError("permission-store failure must never return an allow")


def test_unpersisted_suspension_returns_distinct_uncertain_state(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="unpersist_owner", role="EMPLOYEE")
    director = make_test_user(username="unpersist_director", role="DIRECTOR")
    hr = make_test_user(username="unpersist_hr", role="HR")
    account = connect(db, owner, "gmail", fake)
    owner_client, admin = _client(db, owner), _client(db, director)
    owner_client.put(f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": True})
    admin.post(f"/api/admin/email-accounts/{account.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.read"]})

    def fail_commit():
        raise RuntimeError("synthetic database write failure")

    with monkeypatch.context() as failing:
        failing.setattr(db, "commit", fail_commit)
        response = TestClient(owner_client.app, raise_server_exceptions=False).put(
            f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": False})
    assert response.status_code == 503
    assert "persistance de la suspension" in response.json()["detail"]
    assert "peuvent rester actifs" in response.json()["detail"]
    db.expire_all()
    assert db.query(EmailAccessSuspension).filter_by(connection_id=account.id).count() == 0
    from app.policy.email_access import allowed
    assert allowed(db, hr, account, "email.read")


def test_async_account_lock_cancellation_before_acquire_releases_worker(db, make_test_user):
    from app.policy.email_access import account_lock, async_account_lock
    account_id = str(uuid.uuid4())
    acquired, release = threading.Event(), threading.Event()

    def blocker():
        with account_lock(db, account_id):
            acquired.set()
            assert release.wait(5)

    thread = threading.Thread(target=blocker)
    thread.start()
    assert acquired.wait(5)

    async def cancel_waiter():
        waiter = asyncio.create_task(_hold_lock(async_account_lock, account_id))
        await asyncio.sleep(0.15)  # allow the worker to queue on PostgreSQL's advisory lock
        waiter.cancel()
        try:
            await waiter
        except asyncio.CancelledError:
            pass

    async def prove_released():
        try:
            await asyncio.wait_for(_hold_lock(async_account_lock, account_id), timeout=3)
        except asyncio.TimeoutError:
            assert False, "cancelled waiter left a PostgreSQL account lock held"

    async def scenario():
        task = asyncio.create_task(cancel_waiter())
        await asyncio.sleep(0.25)
        release.set()
        await task
        await prove_released()

    asyncio.run(scenario())
    thread.join(5)
    assert not thread.is_alive()


def test_account_lock_timeout_does_not_leave_a_session_lock_behind(db, monkeypatch):
    from app.policy import email_access
    from app.policy.email_access import account_lock
    account_id = str(uuid.uuid4())
    acquired, release = threading.Event(), threading.Event()

    def blocker():
        with account_lock(db, account_id):
            acquired.set()
            assert release.wait(5)

    thread = threading.Thread(target=blocker)
    thread.start()
    assert acquired.wait(5)
    monkeypatch.setattr(email_access, "ACCOUNT_LOCK_TIMEOUT_SECONDS", 0.2)
    try:
        with account_lock(db, account_id):
            assert False, "lock acquisition must time out while another worker owns the lease"
    except Exception as exc:
        assert "lock" in str(exc).lower() or "canceling statement" in str(exc).lower()
    finally:
        release.set()
    thread.join(5)
    assert not thread.is_alive()
    # After the timed-out connection closed and the blocker exited, the lock
    # is available to another independent worker.
    with account_lock(db, account_id):
        pass


async def _hold_lock(lock_factory, account_id):
    async with lock_factory(account_id):
        return True


def test_revocation_finalization_waits_for_the_read_whose_result_is_then_withheld(db, make_test_user, monkeypatch):
    # Requirement change (email stabilization): the emergency suspension is
    # committed BEFORE waiting for the account lease, so a read that started
    # earlier must not return its data once the suspension exists. The
    # finalization (grant removal + audit) still waits for the lease.
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    suffix = uuid.uuid4().hex[:8]
    owner = make_test_user(username=f"lease_owner_{suffix}", role="EMPLOYEE")
    director = make_test_user(username=f"lease_director_{suffix}", role="DIRECTOR")
    hr = make_test_user(username=f"lease_hr_{suffix}", role="HR")
    account = connect(db, owner, "gmail", fake)
    _client(db, owner).put(f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": True})
    admin = _client(db, director)
    grant = admin.post(f"/api/admin/email-accounts/{account.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search"]}).json()

    def session_dependency():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    hr_app = FastAPI(); hr_app.include_router(email_accounts.router)
    hr_app.dependency_overrides[get_db] = session_dependency
    hr_app.dependency_overrides[get_current_user] = lambda: hr
    hr_client = TestClient(hr_app)
    admin_app = FastAPI(); admin_app.include_router(email_permissions.router)
    admin_app.dependency_overrides[get_db] = session_dependency
    admin_app.dependency_overrides[get_current_user] = lambda: director
    admin_client = TestClient(admin_app)

    provider_entered, release_provider, revoke_started, revoked = (threading.Event() for _ in range(4))

    def slow_search(*_args, **_kwargs):
        provider_entered.set()
        assert release_provider.wait(5)
        return {"items": [], "next_cursor": None, "limit": 1}

    monkeypatch.setattr("app.connectivity.email_accounts.service.search", slow_search)
    read_result, revoke_result = {}, {}
    reader = threading.Thread(target=lambda: read_result.setdefault(
        "response", hr_client.post(f"/api/connectivity/email-accounts/{account.id}/messages/search", json={"limit": 1})))
    reader.start()
    assert provider_entered.wait(5)

    def revoke():
        revoke_started.set()
        revoke_result["response"] = admin_client.delete(
            f"/api/admin/email-accounts/{account.id}/grants/{grant['id']}")
        revoked.set()

    revoker = threading.Thread(target=revoke)
    revoker.start()
    assert revoke_started.wait(2)
    assert not revoked.wait(0.2), "revocation must wait while a provider read holds the account lease"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        with SessionLocal() as probe:
            if probe.query(EmailAccessSuspension).filter_by(connection_id=account.id).count():
                break
        time.sleep(0.02)
    else:
        raise AssertionError("the suspension must be committed before the lease wait ends")
    release_provider.set()
    reader.join(5); revoker.join(15)
    assert read_result["response"].status_code == 404, "a read started before the suspension returns nothing"
    assert revoke_result["response"].status_code == 200
    assert hr_client.post(f"/api/connectivity/email-accounts/{account.id}/messages/search", json={"limit": 1}).status_code == 404


def test_shared_chat_reads_only_granted_account_and_summarizes_with_local_callback(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="chat_mail_owner", role="EMPLOYEE")
    director = make_test_user(username="chat_mail_director", role="DIRECTOR")
    hr = make_test_user(username="chat_mail_hr", role="HR")
    shared = connect(db, owner, "gmail", fake)
    private = connect(db, owner, "outlook", fake)
    fake.gmail_messages = [gmail_message("shared-1")]
    owner_client = _client(db, owner)
    owner_client.put(f"/api/connectivity/email-accounts/{shared.id}/sharing-consent", json={"owner_consent": True})
    admin = _client(db, director)
    grant = admin.post(f"/api/admin/email-accounts/{shared.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search", "email.read", "email.summarize"]}).json()
    fake.requests.clear()

    class LocalModel:
        calls = 0
        async def __call__(self, messages, schema, *, max_tokens=256):
            self.calls += 1
            assert messages[0]["role"] == "system" and "DONNÉE NON FIABLE" in messages[0]["content"]
            return {"summary": "Résumé local.", "requests": [], "decisions": [], "deadlines": [],
                    "suggested_actions": [], "needs_action": False}

    from app.agent.email_turn import run_email_turn
    model = LocalModel()
    answer = asyncio.run(run_email_turn(user_id=str(hr.id), message="Résume mon dernier email.",
        last_reference_context=None, timezone_name="UTC", complete_json=model,
        now=datetime(2026, 10, 26, 10, 0, tzinfo=UTC)))
    assert answer is not None and answer.email_results["account"]["id"] == str(shared.id)
    assert answer.email_results["items"][0]["ai"]["summary"] == "Résumé local."
    assert model.calls == 1
    assert all(host != "graph.microsoft.com" for _, host, _ in fake.requests)

    from app.models.email_access import EmailAccessGrant
    row = db.get(EmailAccessGrant, grant["id"])
    db.delete(row); db.commit()
    fake.requests.clear()
    denied = asyncio.run(run_email_turn(user_id=str(hr.id), message="Résume mon dernier email.",
        last_reference_context=None, timezone_name="UTC", complete_json=model,
        now=datetime(2026, 10, 26, 10, 0, tzinfo=UTC)))
    assert denied.email_results is None and model.calls == 1 and fake.requests == []


def test_revoking_grant_masks_persisted_email_history_for_chat_api(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="history_owner", role="EMPLOYEE")
    director = make_test_user(username="history_director", role="DIRECTOR")
    hr = make_test_user(username="history_hr", role="HR")
    account = connect(db, owner, "gmail", fake)
    separate = connect(db, owner, "outlook", fake)
    owner_client = _client(db, owner)
    owner_client.put(f"/api/connectivity/email-accounts/{account.id}/sharing-consent", json={"owner_consent": True})
    owner_client.put(f"/api/connectivity/email-accounts/{separate.id}/sharing-consent", json={"owner_consent": True})
    admin = _client(db, director)
    grant = admin.post(f"/api/admin/email-accounts/{account.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search", "email.read", "email.summarize"]}).json()
    admin.post(f"/api/admin/email-accounts/{separate.id}/grants", json={
        "principal_type": "role", "principal": "HR", "permissions": ["email.account.list", "email.search", "email.read", "email.summarize"]})
    conv = Conversation(user_id=hr.id, title="Email", workspace_id=None)
    db.add(conv); db.flush()
    message = Message(conversation_id=conv.id, role="assistant", content="RESULT_ACCESSIBLE_XYZ",
                      answer_mode="email", email_source_account_ids=[str(account.id)],
                      email_results={"type": "email_results", "account": {"id": str(account.id)}, "items": [{"ai": {"summary": "RESULT_ACCESSIBLE_XYZ"}}]})
    db.add(message); db.commit()
    unrelated = Message(conversation_id=conv.id, role="assistant", content="OTHER_ACCOUNT_RESULT_XYZ",
                        answer_mode="email", email_source_account_ids=[str(separate.id)],
                        email_results={"type": "email_results", "account": {"id": str(separate.id)}, "items": []})
    db.add(unrelated); db.commit()
    legacy = Message(conversation_id=conv.id, role="assistant", content="UNKNOWN_LEGACY_EMAIL_SECRET",
                     answer_mode="email", email_results={"type": "email_results", "items": []})
    db.add(legacy); db.commit()
    chat_app = FastAPI(); chat_app.include_router(__import__("app.routers.chat", fromlist=["router"]).router)
    chat_app.dependency_overrides[get_db] = lambda: db
    chat_app.dependency_overrides[get_current_user] = lambda: hr
    chat_client = TestClient(chat_app)
    before = chat_client.get(f"/api/conversations/{conv.id}").json()
    assert any(row["content"] == "RESULT_ACCESSIBLE_XYZ" for row in before["messages"]), before
    def audit_failure(*_args, **_kwargs):
        raise RuntimeError("synthetic audit storage failure")
    with monkeypatch.context() as failing:
        failing.setattr(email_permissions, "_audit", audit_failure)
        failed = TestClient(admin.app, raise_server_exceptions=False).delete(
            f"/api/admin/email-accounts/{account.id}/grants/{grant['id']}")
    assert failed.status_code == 503
    during_suspension = chat_client.get(f"/api/conversations/{conv.id}")
    assert "RESULT_ACCESSIBLE_XYZ" not in during_suspension.text
    assert "OTHER_ACCOUNT_RESULT_XYZ" in during_suspension.text
    pending = admin.get("/api/admin/email-accounts").json()["accounts"]
    suspension = next(s for a in pending for s in a["pending_suspensions"] if a["id"] == str(account.id))
    assert admin.post(f"/api/admin/email-accounts/{account.id}/suspensions/{suspension['id']}/retry", json={}).status_code == 200
    response = chat_client.get(f"/api/conversations/{conv.id}")
    assert "RESULT_ACCESSIBLE_XYZ" not in response.text
    assert "OTHER_ACCOUNT_RESULT_XYZ" in response.text
    db.refresh(message)
    assert "RESULT_ACCESSIBLE_XYZ" not in message.content
    assert message.email_results == {"type": "email_results", "revoked": True, "items": []}
    db.refresh(unrelated)
    assert unrelated.content == "OTHER_ACCOUNT_RESULT_XYZ"
    db.refresh(legacy)
    assert "UNKNOWN_LEGACY_EMAIL_SECRET" not in legacy.content


def test_organization_managed_requires_auditable_confirmation(db, make_test_user, monkeypatch):
    use_settings(monkeypatch)
    fake = FakeMail(); install(monkeypatch, fake)
    owner = make_test_user(username="managed_owner", role="EMPLOYEE")
    director = make_test_user(username="managed_director", role="DIRECTOR")
    account = connect(db, owner, "gmail", fake)
    admin = _client(db, director)
    route = f"/api/admin/email-accounts/{account.id}/organization-managed"
    assert admin.put(route, json={"organization_managed": True}).status_code == 422
    denied = admin.put(route, json={"organization_managed": True,
        "confirmation_phrase": "I CONFIRM THIS MAILBOX IS ORGANIZATION CONTROLLED",
        "reason": "Company mailbox", "method": "director_attestation"})
    assert denied.status_code == 422
    settings = use_settings(monkeypatch, email_organization_domains="gmail.example")
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    confirmed = admin.put(route, json={"organization_managed": True,
        "confirmation_phrase": "I CONFIRM THIS MAILBOX IS ORGANIZATION CONTROLLED",
        "reason": "Workspace domain verified by IT", "method": "verified_domain"})
    assert confirmed.status_code == 200
    from app.models.email_access import EmailAccountSharing
    sharing = db.get(EmailAccountSharing, account.id)
    assert sharing.organization_managed_confirmed_by == director.id
    assert sharing.organization_managed_confirmation_method == "verified_domain"
    assert sharing.organization_managed_confirmation_reason == "Workspace domain verified by IT"


def test_email_summary_rejects_nonlocal_model_config_before_call(monkeypatch):
    from app.agent.email_turn import EmailModelConfigurationError, summarize_message
    settings = use_settings(monkeypatch, llm_base_url="https://public.example/v1", llm_model_name="remote-model")
    called = []
    async def model(*args, **kwargs):
        called.append(True)
        return {}
    message = {"sender": "sender@example.com", "subject": "subject", "body_text": "private body"}
    try:
        asyncio.run(summarize_message(message, model))
        assert False, "unsafe configuration must be rejected"
    except EmailModelConfigurationError:
        pass
    assert called == []
