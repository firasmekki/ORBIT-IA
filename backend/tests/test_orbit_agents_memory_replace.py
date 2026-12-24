"""ORBIT Agents - a proposal that contradicts an active memory: the owner is
shown the likely duplicate and may approve the new one in its place. The
database is real (orbitia_test_agents only); embeddings are faked."""
import pytest
from sqlalchemy import text

from app.models.agent import AgentMemory
from app.orbit_agents import chat as agent_chat
from app.orbit_agents import memory as mem
from app.routers import agents as agents_router
from tests.conftest import hot_vector
from tests.test_orbit_agents_b2_b7 import _client, _fresh


@pytest.fixture(autouse=True)
def _database_is_the_agents_test_database(db):
    assert db.execute(text("select current_database()")).scalar() == "orbitia_test_agents"
    yield
    for table in ("agent_mission_events", "agent_missions", "agent_playbooks", "agent_memory_versions",
                  "agent_memories", "agent_skill_policies", "agent_profiles"):
        db.execute(text(f"DELETE FROM {table}"))
    db.commit()


@pytest.fixture(autouse=True)
def _embeddings(monkeypatch):
    # same subject -> same vector; anything else far away
    monkeypatch.setattr(mem, "embed", lambda text_: hot_vector(3 if "code projet" in text_.lower() else 40))


def test_a_contradicting_proposal_lists_only_the_owners_active_lookalikes(db, make_test_user):
    owner = make_test_user(username="rep_owner", role="HR")
    other = make_test_user(username="rep_other", role="HR")
    old = mem.create_memory(db, owner, category="project_context", content="Mon code projet préféré est ZEBRA-1")
    mem.create_memory(db, owner, category="project_context", content="Mes entretiens annuels ont lieu en mars")
    mem.create_memory(db, other, category="project_context", content="Mon code projet préféré est BOB-7")
    proposal = mem.propose_memory(db, owner, category="instructions", content="Mon code projet préféré est ORYX-2")

    listed = {m["content"]: m for m in mem.list_memories(db, owner)}
    similar = listed["Mon code projet préféré est ORYX-2"]["similar"]
    assert [s["id"] for s in similar] == [old.id]  # not the unrelated one, never another user's
    assert "similar" not in listed["Mon code projet préféré est ZEBRA-1"]  # only proposals carry it
    body = _client(agents_router.router, db, owner).get("/api/agents/me/memories?status=proposed").json()
    assert body[0]["id"] == str(proposal.id) and body[0]["similar"] == [{"id": str(old.id), "content": "Mon code projet préféré est ZEBRA-1"}]


def test_approving_in_place_of_the_old_one_stops_using_it_and_keeps_its_history(db, make_test_user):
    owner = make_test_user(username="rep_swap", role="HR")
    old = mem.create_memory(db, owner, category="project_context", content="Mon code projet préféré est ZEBRA-1")
    proposal = mem.propose_memory(db, owner, category="instructions", content="Mon code projet préféré est ORYX-2")
    client = _client(agents_router.router, db, owner)

    r = client.post(f"/api/agents/me/memories/{proposal.id}/approve", json={"replaces": [str(old.id)]})
    assert r.status_code == 200 and r.json()["status"] == "active"
    replaced = _fresh(AgentMemory, old.id)
    assert replaced.status == "rejected" and replaced.reason == "Remplacée par une mémoire plus récente"
    assert [v["content"] for v in mem.memory_versions(db, owner, old.id)] == ["Mon code projet préféré est ZEBRA-1"]
    turn = agent_chat.build_turn_context(db, owner, "Quel est mon code projet préféré ?")
    assert "ORYX-2" in " ".join(turn.notes) and "ZEBRA-1" not in turn.text + " ".join(turn.notes)


def test_another_users_memory_or_a_refused_one_cannot_be_replaced(db, make_test_user):
    owner = make_test_user(username="rep_guard", role="HR")
    other = make_test_user(username="rep_victim", role="HR")
    foreign = mem.create_memory(db, other, category="project_context", content="Mon code projet préféré est BOB-7")
    proposal = mem.propose_memory(db, owner, category="instructions", content="Mon code projet préféré est ORYX-2")
    client = _client(agents_router.router, db, owner)

    assert client.post(f"/api/agents/me/memories/{proposal.id}/approve", json={"replaces": [str(foreign.id)]}).status_code == 404
    assert _fresh(AgentMemory, foreign.id).status == "active"  # untouched
    assert _fresh(AgentMemory, proposal.id).status == "proposed"  # nothing half-done
    refused = mem.propose_memory(db, owner, category="instructions", content="Mon code projet préféré est OLD-0")
    mem.reject_memory(db, owner, refused.id)
    assert client.post(f"/api/agents/me/memories/{proposal.id}/approve", json={"replaces": [str(refused.id)]}).status_code == 409
    # the edit route does not take "replaces"
    active = mem.create_memory(db, owner, category="preferences", content="Je préfère des réponses courtes")
    assert client.patch(f"/api/agents/me/memories/{active.id}", json={"replaces": [str(foreign.id)]}).status_code == 422


def test_a_reworded_note_is_caught_by_its_subject_not_any_close_note(db, make_test_user, monkeypatch):
    """0.29 apart: too far for meaning alone (0.25), caught only when the
    subject before "est" is the same."""
    import math
    diagonal = lambda i, j: [x / math.sqrt(2) for x in (a + b for a, b in zip(hot_vector(i), hot_vector(j)))]  # noqa: E731
    vectors = {"Mon manager est Paul Durand": hot_vector(5), "Mon manager direct est Claire Martin": diagonal(5, 6),
               "Mon code projet préféré est ZEBRA-1": hot_vector(8), "Mon code de badge est KIWI-12": diagonal(8, 9)}
    monkeypatch.setattr(mem, "embed", lambda text_: vectors.get(text_, hot_vector(40)))
    owner = make_test_user(username="rep_subject", role="HR")
    manager = mem.create_memory(db, owner, category="professional_context", content="Mon manager est Paul Durand")
    mem.create_memory(db, owner, category="project_context", content="Mon code projet préféré est ZEBRA-1")
    reworded = mem.propose_memory(db, owner, category="professional_context", content="Mon manager direct est Claire Martin")
    other_subject = mem.propose_memory(db, owner, category="project_context", content="Mon code de badge est KIWI-12")
    assert [s["id"] for s in mem.similar_active_memories(db, owner, reworded)] == [manager.id]
    assert mem.similar_active_memories(db, owner, other_subject) == []
