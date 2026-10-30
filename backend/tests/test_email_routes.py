"""HTTP layer of personal mailboxes (routers/email_accounts.py) and the chat
persistence of mailbox answers: browser-bound OAuth cookie, readable
callback outcomes, 404 across users, no send route, no secret in responses,
email results stored with an expiry."""

from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.deps import get_current_user
from app.routers import connectivity, email_accounts
from email_support import SECRET_VALUES, FakeMail, connect, install, use_settings


@pytest.fixture
def fake(monkeypatch):
    use_settings(monkeypatch)
    mail = FakeMail()
    install(monkeypatch, mail)
    monkeypatch.setattr(email_accounts, "log_event", lambda **_: None)
    return mail


def client_for(db, current):
    app = FastAPI()
    app.include_router(email_accounts.router)
    app.include_router(connectivity.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    return TestClient(app, follow_redirects=False)


def test_providers_are_listed_and_yahoo_stays_disabled(db, make_test_user, fake):
    user = make_test_user(username="routes_providers", role="EMPLOYEE")
    body = client_for(db, {"user": user}).get("/api/connectivity/email-providers").json()
    providers = {p["provider"]: p for p in body["providers"]}
    assert set(providers) == {"gmail", "outlook", "yahoo", "imap"}
    assert providers["gmail"]["configured"] and providers["outlook"]["configured"]
    assert providers["yahoo"]["enabled"] is False and providers["yahoo"]["status"] == "not_configured"


def test_imap_account_is_verified_encrypted_private_and_disconnectable(db, make_test_user, fake, monkeypatch):
    from app.connectivity.email_accounts import crypto, imap
    from app.models.email_connection import EmailConnection
    from sqlalchemy import select

    class FakeIMAP:
        def logout(self): return "BYE", []

    monkeypatch.setattr(imap, "connect", lambda *_args, **_kwargs: FakeIMAP())
    owner = make_test_user(username="imap_owner", role="EMPLOYEE")
    other = make_test_user(username="imap_other", role="HR")
    client = client_for(db, {"user": owner})
    secret = "unit-test-app-password"
    response = client.post("/api/connectivity/email-accounts/imap", json={
        "email_address": "owner@example.test", "label": "Work", "host": "imap.example.test",
        "port": 993, "tls_mode": "implicit_tls", "username": "owner@example.test", "password": secret,
    })
    assert response.status_code == 200, response.text
    account = response.json()["account"]
    assert account["provider"] == "imap"
    assert secret not in response.text
    row = db.scalars(select(EmailConnection).where(EmailConnection.id == account["id"])).one()
    assert secret not in row.secret_ciphertext
    credentials = crypto.decrypt(crypto.context(row.id, row.user_id, "imap"), row.secret_ciphertext)
    assert credentials["password"] == secret
    assert client_for(db, {"user": other}).post(
        f"/api/connectivity/email-accounts/{account['id']}/imap/search", json={}).status_code == 404
    disconnected = client.delete(f"/api/connectivity/email-accounts/{account['id']}")
    assert disconnected.status_code == 200
    assert db.get(EmailConnection, row.id).secret_ciphertext is None


def test_oauth_round_trip_sets_and_clears_the_browser_binding_cookie(db, make_test_user, fake):
    user = make_test_user(username="routes_oauth", role="EMPLOYEE")
    client = client_for(db, {"user": user})
    start = client.post("/api/connectivity/email-accounts/gmail/oauth/start")
    assert start.status_code == 200
    cookie = start.headers["set-cookie"]
    assert "orbit_email_oauth=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    state = parse_qs(urlparse(start.json()["url"]).query)["state"][0]
    done = client.get(f"/api/connectivity/gmail/callback?state={state}&code=auth-code-xyz")
    assert done.status_code == 303
    assert done.headers["location"] == "http://localhost:8081/connectivity?email_oauth=connected&provider=gmail"
    assert 'orbit_email_oauth=""' in done.headers["set-cookie"] or "Max-Age=0" in done.headers["set-cookie"]
    accounts = client.get("/api/connectivity/email-accounts").json()["accounts"]
    assert [a["email_address"] for a in accounts] == ["jean@gmail.example"]
    assert not any(v in str(accounts) for v in SECRET_VALUES)


@pytest.mark.parametrize("query,outcome", [
    ("state=forged&code=x", "oauth_state_invalid"),
    ("code=x", "oauth_state_invalid"),
    ("state=" + "a" * 5000, "oauth_state_invalid"),
    ("error=access_denied&state=forged", "oauth_state_invalid"),
])
def test_bad_callbacks_redirect_with_a_code_never_a_500(db, fake, query, outcome):
    client = client_for(db, {"user": None})
    response = client.get(f"/api/connectivity/gmail/callback?{query}")
    assert response.status_code == 303 and response.headers["location"].endswith(f"email_oauth={outcome}&provider=gmail")


def test_callback_from_another_browser_is_refused(db, make_test_user, fake):
    """The account-confusion attack: A starts, B finishes in B's browser."""
    attacker = make_test_user(username="routes_attacker", role="EMPLOYEE")
    client = client_for(db, {"user": attacker})
    start = client.post("/api/connectivity/email-accounts/gmail/oauth/start")
    state = parse_qs(urlparse(start.json()["url"]).query)["state"][0]
    victim_browser = client_for(db, {"user": None})  # no binding cookie
    response = victim_browser.get(f"/api/connectivity/gmail/callback?state={state}&code=auth-code-xyz")
    assert response.headers["location"].endswith("email_oauth=oauth_browser_mismatch&provider=gmail")
    assert client.get("/api/connectivity/email-accounts").json()["accounts"] == []


def test_another_users_connection_is_a_404_everywhere(db, make_test_user, fake):
    owner = make_test_user(username="routes_owner", role="EMPLOYEE")
    other = make_test_user(username="routes_other", role="EMPLOYEE")
    conn = connect(db, owner, "gmail", fake)
    current = {"user": owner}
    client = client_for(db, current)
    ref = client.post(f"/api/connectivity/email-accounts/{conn.id}/messages/search", json={"limit": 1}).json()["items"][0]["ref"]
    current["user"] = other
    base = f"/api/connectivity/email-accounts/{conn.id}"
    for method, path, body in (("patch", base, {"is_enabled": False}), ("delete", base, None),
                               ("post", f"{base}/test", {}), ("post", f"{base}/refresh-status", {}),
                               ("post", f"{base}/messages/search", {"limit": 1}),
                               ("post", f"{base}/messages/read", {"ref": ref})):
        response = getattr(client, method)(path, json=body) if body is not None else getattr(client, method)(path)
        assert response.status_code == 404, (method, path, response.status_code)
    assert client.post("/api/connectivity/email-accounts/not-a-uuid/test").status_code == 404


def test_old_send_routes_no_longer_exist(db, make_test_user, fake):
    user = make_test_user(username="routes_nosend", role="EMPLOYEE")
    client = client_for(db, {"user": user})
    for path in ("/api/connectivity/gmail/send/prepare", "/api/connectivity/gmail/send",
                 "/api/connectivity/gmail/accounts"):
        assert client.post(path, json={}).status_code in (404, 405)
    paths = {getattr(r, "path", "") for r in email_accounts.router.routes} | {getattr(r, "path", "") for r in connectivity.router.routes}
    assert not [p for p in paths if "gmail/send" in p or "outlook/send" in p]


def test_provider_errors_are_readable_http_errors(db, make_test_user, fake):
    user = make_test_user(username="routes_errors", role="EMPLOYEE")
    conn = connect(db, user, "gmail", fake)
    fake.fail_with, fake.fail_times = 503, 100
    response = client_for(db, {"user": user}).post(f"/api/connectivity/email-accounts/{conn.id}/messages/search", json={})
    assert response.status_code == 424 and "Fournisseur indisponible" in response.json()["detail"]


def test_chat_persists_email_results_with_an_expiry(db, make_test_user, fake, monkeypatch):
    import app.routers.chat as chat_router
    from app.agent.orchestrator import AgentTurnResult
    from app.models.chat import Conversation, Message

    user = make_test_user(username="routes_chat", role="EMPLOYEE")
    conv = Conversation(user_id=user.id, title="t")
    db.add(conv)
    db.commit()
    monkeypatch.setattr(chat_router, "log_event", lambda **_: None)
    result = AgentTurnResult(answer="1 email", answer_mode="email",
                             email_results={"type": "email_results", "items": [], "notices": []})
    out = chat_router._persist_assistant_turn(db, conv=conv, user=user, original_message="mes emails", result=result)
    assert out.message.email_results == {"type": "email_results", "items": [], "notices": []}
    stored = db.get(Message, out.message.id)
    assert stored.answer_mode == "email" and stored.email_results_expires_at > datetime.now(UTC)


def test_provider_setup_help_shows_callback_and_variable_status_never_values(db, make_test_user, fake):
    user = make_test_user(username="routes_setup", role="EMPLOYEE")
    response = client_for(db, {"user": user}).get("/api/connectivity/email-providers")
    body = response.json()
    providers = {p["provider"]: p for p in body["providers"]}
    assert providers["gmail"]["setup"]["redirect_uri"] == "http://localhost:8081/api/connectivity/gmail/callback"
    assert providers["outlook"]["setup"]["redirect_uri"] == "http://localhost:8081/api/connectivity/outlook/callback"
    assert providers["outlook"]["setup"]["authority"] == "common"
    assert [s["name"] for s in providers["gmail"]["setup"]["settings"]] == [
        "GMAIL_OAUTH_CLIENT_ID", "GMAIL_OAUTH_CLIENT_SECRET", "GMAIL_OAUTH_REDIRECT_URI", "EMAIL_TOKEN_ENCRYPTION_KEY"]
    assert all(s["ok"] for s in providers["gmail"]["setup"]["settings"])
    from email_support import GMAIL_CLIENT, OUTLOOK_CLIENT, TEST_KEY
    for value in (*SECRET_VALUES, TEST_KEY, GMAIL_CLIENT, OUTLOOK_CLIENT):
        assert value not in response.text


def test_missing_oauth_credentials_are_named_and_block_the_connect_button(db, make_test_user, monkeypatch):
    from email_support import use_settings

    use_settings(monkeypatch, gmail_oauth_client_id="", gmail_oauth_client_secret="", outlook_oauth_client_id="",
                 outlook_oauth_client_secret="")
    monkeypatch.setattr(email_accounts, "log_event", lambda **_: None)
    user = make_test_user(username="routes_missing", role="EMPLOYEE")
    client = client_for(db, {"user": user})
    providers = {p["provider"]: p for p in client.get("/api/connectivity/email-providers").json()["providers"]}
    for provider, missing in (("gmail", {"GMAIL_OAUTH_CLIENT_ID", "GMAIL_OAUTH_CLIENT_SECRET"}),
                              ("outlook", {"OUTLOOK_OAUTH_CLIENT_ID", "OUTLOOK_OAUTH_CLIENT_SECRET"})):
        p = providers[provider]
        assert p["configured"] is False and p["status"] == "config_required"
        assert {s["name"] for s in p["setup"]["settings"] if not s["ok"]} == missing
        start = client.post(f"/api/connectivity/email-accounts/{provider}/oauth/start")
        assert start.status_code == 503 and "Configuration OAuth" in start.json()["detail"]
        assert "set-cookie" not in start.headers
