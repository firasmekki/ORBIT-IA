"""Email connectivity regression checks. Database fixtures are orbitia_test only."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.connectivity import registry
from app.core.database import get_db
from app.core.deps import get_current_user
from app.routers.connectivity import router


def client_for(db, user):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_shared_mailbox_and_smtp_routes_are_retired(db, make_test_user):
    director = make_test_user(username="connectivity_admin", role="DIRECTOR")
    client = client_for(db, director)
    snapshot = client.get("/api/admin/connectivity").json()
    ids = {item["id"] for item in snapshot["connectors"]}
    assert "email_imap" not in ids
    assert {"google_gmail", "microsoft_outlook", "yahoo_mail"} <= ids
    paths = {route.path for route in router.routes}
    assert not any("/connectivity/email/" in path and "email-accounts" not in path for path in paths)
    assert not any("smtp" in path.lower() for path in paths)


def test_unknown_and_future_connectors_are_never_reported_as_connected(db, make_test_user):
    """Connectors still in development (registry.FUTURE_CONNECTORS: WhatsApp
    Business, Calendar...) and Yahoo are listed, but never as connected,
    configured, enabled or tool-bearing; unconfigured personal mailboxes are
    not configured; no card claims a connection without a real successful call."""
    future_ids = {card["id"] for card in registry.FUTURE_CONNECTORS}
    assert {"whatsapp_business", "calendar"} <= future_ids
    director = make_test_user(username="connectivity_future_admin", role="DIRECTOR")
    employee = make_test_user(username="connectivity_future_employee", role="EMPLOYEE")
    expected = {
        # Director: the full registry.
        "/api/admin/connectivity": {"web_search", "google_gmail", "microsoft_outlook", "yahoo_mail"} | future_ids,
        # Employee: the personal overview lists only these cards (routers/connectivity.py).
        "/api/connectivity/overview": {"google_gmail", "microsoft_outlook", "yahoo_mail", "whatsapp_business"},
    }
    for user, path in ((director, "/api/admin/connectivity"), (employee, "/api/connectivity/overview")):
        response = client_for(db, user).get(path)
        assert response.status_code == 200, path
        cards = {item["id"]: item for item in response.json()["connectors"]}
        assert set(cards) == expected[path], path
        for card_id in (future_ids | {"yahoo_mail"}) & set(cards):
            card = cards[card_id]
            assert card["state"] == "development", (path, card_id)
            assert card["tools"] == [] and card["permissions"] == [], (path, card_id)
            assert not card.get("enabled") and not card.get("configured"), (path, card_id)
        assert "whatsapp_business" in cards and "yahoo_mail" in cards, path
        # No OAuth client configured in the test environment.
        for card_id in ("google_gmail", "microsoft_outlook"):
            assert cards[card_id]["state"] == "not_configured" and cards[card_id]["tools"] == [], (path, card_id)
        if "web_search" in cards:
            assert cards["web_search"]["state"] in ("disabled", "not_configured"), path
        # Nothing - known or not - is "connected" without a real successful call.
        assert not [card_id for card_id, card in cards.items() if card["state"] == "connected"], path


def test_personal_overview_contains_no_shared_credentials_or_email_config(db, make_test_user):
    user = make_test_user(username="connectivity_employee", role="EMPLOYEE")
    response = client_for(db, user).get("/api/connectivity/overview")
    assert response.status_code == 200
    body = response.json()
    assert "email" not in body
    assert "history" in body and body["history"] == []


def test_web_provider_status_behavior_is_preserved(db, monkeypatch):
    config = SimpleNamespace(enabled=True, provider="brave", trigger="auto")
    monkeypatch.setattr(registry, "load_config", lambda _: config)
    monkeypatch.setattr(registry, "make_provider", lambda _: SimpleNamespace(configured=lambda: (True, None)))
    status = {"connection": "invalid_key", "error": "credential rejected"}
    monkeypatch.setattr(registry, "web_last_status", lambda: status)
    card = next(item for item in registry.list_connectors(db) if item["id"] == "web_search")
    assert card["state"] == "auth_expired"
    status.clear()
    card = next(item for item in registry.list_connectors(db) if item["id"] == "web_search")
    assert card["state"] == "configured"
