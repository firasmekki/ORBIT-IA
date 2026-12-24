"""ORBIT Agents B1 - agent registry, isolation, suspension, API validation and
schema bootstrap. Runs on orbitia_test_agents only (docs/test-databases.md)."""
import threading
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal, get_db
from app.core.deps import get_current_user
from app.models.agent import AgentProfile
from app.models.audit import AuditLog
from app.orbit_agents.profiles import AgentProfileError, get_or_create_profile, set_agent_status
from app.routers import agents


def _client(db, user):
    app = FastAPI()
    app.include_router(agents.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _profiles(db, user) -> list[AgentProfile]:
    db.expire_all()
    return db.scalars(select(AgentProfile).where(AgentProfile.user_id == user.id)).all()


# --- registry -----------------------------------------------------------------------------------

def test_profile_is_created_on_first_request_then_reused(db, make_test_user):
    user = make_test_user(username="agent_first", role="EMPLOYEE")
    client = _client(db, user)
    first = client.get("/api/agents/me")
    second = client.get("/api/agents/me")
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    body = first.json()
    assert body["display_name"] == user.full_name
    assert body["work_context"] == "" and body["preferences"] == {}
    assert body["learning_mode"] == "suggest" and body["status"] == "active"
    assert set(body) == {"id", "display_name", "job_title", "work_context", "preferences", "learning_mode", "status",
                         "status_reason", "created_at", "updated_at", "owner_name", "departments", "model"}
    # B2 shows the owner's name, their Grant's departments (read-only) and the
    # shared model - still no user id, role, tool or level is returned.
    assert not set(body) & {"user_id", "role", "tools", "max_level", "allowed_tools", "max_confidentiality"}
    assert len(_profiles(db, user)) == 1
    assert db.query(AuditLog).filter_by(action="AGENT_PROFILE_CREATED", resource_id=str(user.id)).count() == 1


def test_concurrent_first_requests_create_exactly_one_profile(db, make_test_user):
    user = make_test_user(username="agent_race", role="EMPLOYEE")
    _ = (user.id, user.full_name, user.username, user.role)  # loaded before the threads use it
    barrier = threading.Barrier(8)
    ids, errors = [], []

    def provision():
        session = SessionLocal()
        try:
            barrier.wait(5)
            ids.append(get_or_create_profile(session, user).id)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=provision) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert errors == []
    assert len(ids) == 8 and len(set(ids)) == 1
    assert len(_profiles(db, user)) == 1
    assert db.query(AuditLog).filter_by(action="AGENT_PROFILE_CREATED", resource_id=str(user.id)).count() == 1


def test_user_id_is_unique_in_the_database(db, make_test_user):
    user = make_test_user(username="agent_unique", role="EMPLOYEE")
    get_or_create_profile(db, user)
    db.add(AgentProfile(user_id=user.id, display_name="duplicate"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    assert len(_profiles(db, user)) == 1


def test_profile_update_changes_only_editable_fields_and_audits_no_content(db, make_test_user):
    user = make_test_user(username="agent_edit", role="EMPLOYEE")
    client = _client(db, user)
    created = client.get("/api/agents/me").json()
    secret_context = "Je prépare les paies de PERSON_SECRET_XYZ"
    response = client.put("/api/agents/me", json={"display_name": "  Mon assistant  ", "work_context": secret_context,
                                                   "preferences": {"language": "fr", "tone": "formal"}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == created["id"]
    assert body["display_name"] == "Mon assistant" and body["work_context"] == secret_context
    assert body["preferences"] == {"language": "fr", "tone": "formal"}
    assert body["learning_mode"] == "suggest" and body["status"] == "active"
    db.expire_all()
    event = db.query(AuditLog).filter_by(action="AGENT_PROFILE_UPDATED", resource_id=str(user.id)).one()
    assert event.extra == {"fields": ["display_name", "work_context", "preferences"]}
    dump = db.execute(text("select string_agg(coalesce(reason,'') || coalesce(extra::text,''), ' ') from audit_logs")).scalar()
    assert "PERSON_SECRET_XYZ" not in (dump or ""), "no confidential content in the audit trail"
    # unchanged values: no write, no audit row
    assert client.put("/api/agents/me", json={"display_name": "Mon assistant"}).status_code == 200
    assert db.query(AuditLog).filter_by(action="AGENT_PROFILE_UPDATED", resource_id=str(user.id)).count() == 1


def test_administrative_suspension_is_director_only_and_blocks_the_agent(db, make_test_user):
    user = make_test_user(username="agent_suspend", role="EMPLOYEE")
    director = make_test_user(username="agent_suspend_dir", role="DIRECTOR")
    hr = make_test_user(username="agent_suspend_hr", role="HR")
    client = _client(db, user)
    assert client.get("/api/agents/me/skills").json()["skills"]

    with pytest.raises(AgentProfileError) as refused:
        set_agent_status(db, hr, user.id, "suspended", "not allowed")
    assert refused.value.status == 403
    assert db.query(AuditLog).filter_by(action="AGENT_STATUS_CHANGE", decision="DENY").count() == 1

    set_agent_status(db, director, user.id, "suspended", "Revue de sécurité")
    profile = client.get("/api/agents/me").json()
    assert profile["status"] == "suspended" and profile["status_reason"] == "Revue de sécurité"
    skills = client.get("/api/agents/me/skills").json()
    assert skills["agent_status"] == "suspended" and skills["skills"] == []
    assert {item["reason"] for item in skills["unavailable"]} == {"agent_suspended"}
    blocked = client.put("/api/agents/me", json={"work_context": "x"})
    assert blocked.status_code == 409
    assert client.put("/api/agents/me", json={"status": "active"}).status_code == 422, "the employee cannot lift it"

    set_agent_status(db, director, user.id, "active")
    assert client.get("/api/agents/me/skills").json()["skills"]
    db.expire_all()
    assert db.query(AuditLog).filter_by(action="AGENT_STATUS_CHANGED", resource_id=str(user.id)).count() == 2
    with pytest.raises(AgentProfileError) as invalid:
        set_agent_status(db, director, user.id, "deleted")
    assert invalid.value.status == 422


def test_suspending_a_user_without_profile_records_the_director_as_actor(db, make_test_user):
    user = make_test_user(username="agent_noprofile", role="EMPLOYEE")
    director = make_test_user(username="agent_noprofile_dir", role="DIRECTOR")
    set_agent_status(db, director, user.id, "suspended")
    created = db.query(AuditLog).filter_by(action="AGENT_PROFILE_CREATED", resource_id=str(user.id)).one()
    assert created.username == director.username


# --- isolation ----------------------------------------------------------------------------------

def test_each_employee_only_ever_reaches_their_own_agent(db, make_test_user):
    alice = make_test_user(username="agent_alice", role="EMPLOYEE")
    bob = make_test_user(username="agent_bob", role="EMPLOYEE")
    director = make_test_user(username="agent_iso_dir", role="DIRECTOR")
    alice_client, bob_client, director_client = _client(db, alice), _client(db, bob), _client(db, director)
    alice_profile = alice_client.put("/api/agents/me", json={"work_context": "ALICE_PRIVATE_CONTEXT"}).json()

    for client, owner in ((bob_client, bob), (director_client, director)):
        own = client.get("/api/agents/me", params={"user_id": str(alice.id), "agent_id": alice_profile["id"]}).json()
        assert own["id"] != alice_profile["id"], "query values never select another agent"
        assert "ALICE_PRIVATE_CONTEXT" not in str(own)
        cross = client.put("/api/agents/me", json={"user_id": str(alice.id), "work_context": "hijack"})
        assert cross.status_code == 422, "an id in the body is refused, never used"
    db.expire_all()
    alice_row = db.get(AgentProfile, uuid.UUID(alice_profile["id"]))
    assert alice_row.work_context == "ALICE_PRIVATE_CONTEXT"
    assert {p.user_id for p in db.scalars(select(AgentProfile))} == {alice.id, bob.id, director.id}


def test_no_route_exposes_another_employee_agent():
    app = FastAPI()
    app.include_router(agents.router)
    paths = app.openapi()["paths"]
    # B3-B5 added memories, missions and playbooks: every route stays under
    # the caller's own /me (Director routes live in agents_admin, by role).
    assert {"/api/agents/me", "/api/agents/me/skills"} <= set(paths)
    assert all(path.startswith("/api/agents/me") for path in paths)
    for path, operations in paths.items():
        for operation in operations.values():
            params = {p["name"] for p in operation.get("parameters", [])}
            assert not params & {"user_id", "agent_id", "id"}, (path, params)


# --- API ----------------------------------------------------------------------------------------

def test_authentication_is_required():
    app = FastAPI()
    app.include_router(agents.router)
    client = TestClient(app)
    for method, path in (("get", "/api/agents/me"), ("put", "/api/agents/me"), ("get", "/api/agents/me/skills")):
        response = getattr(client, method)(path, **({"json": {"display_name": "x"}} if method == "put" else {}))
        assert response.status_code == 401, (method, path)


@pytest.mark.parametrize("payload", [
    {},
    {"user_id": "00000000-0000-0000-0000-000000000000"},
    {"role": "DIRECTOR"},
    {"status": "active"},
    {"status_reason": "x"},
    {"learning_mode": "auto"},
    {"permissions": ["search_database"]},
    {"skills": ["financial_analysis"]},
    {"id": "00000000-0000-0000-0000-000000000000"},
    {"display_name": None},
    {"display_name": ""},
    {"display_name": "   "},
    {"display_name": "a" * 81},
    {"display_name": "Agent\nX"},
    {"work_context": "x" * 4001},
    {"work_context": "bad\x00value"},
    {"preferences": None},
    {"preferences": {"tone": "evil"}},
    {"preferences": {"language": "de"}},
    {"preferences": {"permissions": ["search_database"]}},
    {"preferences": {"role": "DIRECTOR"}},
    {"preferences": "fr"},
])
def test_invalid_or_forbidden_updates_are_refused(db, make_test_user, payload):
    user = make_test_user(username=f"agent_val_{uuid.uuid4().hex[:6]}", role="EMPLOYEE")
    client = _client(db, user)
    before = client.get("/api/agents/me").json()
    response = client.put("/api/agents/me", json=payload)
    assert response.status_code == 422, (payload, response.text)
    assert client.get("/api/agents/me").json() == before, "nothing changed"


def test_work_context_keeps_newlines_and_preferences_are_replaced(db, make_test_user):
    user = make_test_user(username="agent_prefs", role="EMPLOYEE")
    client = _client(db, user)
    client.put("/api/agents/me", json={"preferences": {"language": "en", "answer_length": "short"}})
    body = client.put("/api/agents/me", json={"work_context": "Ligne 1\nLigne 2\tTab",
                                              "preferences": {"tone": "friendly"}}).json()
    assert body["work_context"] == "Ligne 1\nLigne 2\tTab"
    assert body["preferences"] == {"tone": "friendly"}


# --- schema bootstrap ---------------------------------------------------------------------------

def test_bootstrap_creates_agent_tables_and_is_idempotent_without_touching_data(engine, db, make_test_user):
    from app.core.migrations import bootstrap_schema

    user = make_test_user(username="agent_migration", role="EMPLOYEE")
    profile_id = get_or_create_profile(db, user).id
    # Like the real startup: no other session holds a transaction while the
    # schema bootstrap runs (its ALTER TABLE needs an exclusive lock).
    db.commit()
    for _ in range(2):
        with engine.begin() as conn:
            bootstrap_schema(conn)
    with engine.connect() as conn:
        assert conn.execute(text("select current_database()")).scalar().startswith("orbitia_test")
        tables = set(inspect(conn).get_table_names())
        assert {"agent_profiles", "agent_skill_policies"} <= tables
        uniques = {u["name"] for u in inspect(conn).get_unique_constraints("agent_profiles")}
        assert "uq_agent_profiles_user_id" in uniques
        policy_uniques = {u["name"] for u in inspect(conn).get_unique_constraints("agent_skill_policies")}
        assert "uq_agent_skill_policies_scope_principal_skill" in policy_uniques
    db.expire_all()
    assert db.get(AgentProfile, profile_id) is not None and len(_profiles(db, user)) == 1
