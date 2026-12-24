"""ORBIT Agents - the sources of a mission: retrieved (consulted), cited, and
verified against the document's own text, kept apart. Model and MCP faked;
database real (orbitia_test_agents only)."""
import uuid

import pytest
from sqlalchemy import text

from app.models.agent import AgentMission
from app.orbit_agents import memory as mem
from app.orbit_agents import missions as mis
from app.orbit_agents.mission_sources import CITED_UNVERIFIED, CONSULTED, VERIFIED, cited_passages, classify_sources
from app.routers import agents as agents_router
from tests.conftest import hot_vector
from tests.test_orbit_agents_b2_b7 import _client, _fake_execution, _fake_planner, _fresh, _plan, _plan_now, _run_next

QUESTION = ("À partir des documents RH disponibles, prépare une synthèse structurée de la procédure de recrutement "
            "et de la politique de congés.")
DOCS = [
    ("Rapport annuel RH - climat social", "Rapport annuel RH. Le taux de satisfaction des équipes progresse ; "
     "le télétravail deux jours par semaine est apprécié. Turnover en baisse sur l'année."),
    ("Procédure de recrutement", "Procédure de recrutement interne. Toute ouverture de poste est validée par la "
     "direction avant publication. Le processus comprend : tri des CV par le service RH, entretien RH, entretien "
     "technique avec l'équipe, entretien final avec la direction pour les postes seniors. Délai cible : 4 semaines."),
    ("Politique de congés", "Politique de congés payés - Orbitia. Chaque employé à temps plein bénéficie de 25 jours "
     "de congés payés par an, plus 2 jours de RTT par trimestre. Les congés doivent être posés au moins 2 semaines "
     "à l'avance via le portail RH et validés par le manager direct. Le report de congés non pris est limité à 5 "
     "jours vers l'année suivante, sauf accord exceptionnel du service RH. Les congés maladie sont à déclarer sous "
     "48h avec justificatif."),
    ("Guide d'onboarding", "Guide d'onboarding. Le premier jour, le nouvel arrivant reçoit son matériel et rencontre "
     "son parrain. Une formation sécurité est obligatoire la première semaine."),
    ("Charte de l'entreprise", "Charte de l'entreprise. Nos valeurs : respect, transparence, exigence. Chaque "
     "collaborateur s'engage à protéger les informations confidentielles."),
]
REPORT = """### 1. Processus de recrutement
Les étapes clés, telles qu'indiquées dans la Procédure de recrutement [2], sont les suivantes :
- Validation de l'ouverture de poste par la direction, avant publication.
- Tri des CV par le service RH.
- Entretien RH, puis entretien technique avec l'équipe.
- Entretien final avec la direction pour les postes seniors.
Délai cible : 4 semaines.

### 2. Politique de congés
Selon la Politique de congés [3] :
- 25 jours de congés payés par an pour un temps plein.
- 2 jours de RTT par trimestre (calcul : soit 8 jours par an).
- Demande au moins 2 semaines à l'avance via le portail RH, validée par le manager direct.
- Report limité à 5 jours, sauf accord exceptionnel du service RH ; congés maladie déclarés sous 48h avec justificatif.

### 3. Sources utilisées
- [2] Procédure de recrutement
- [3] Politique de congés

### 4. Informations manquantes
- Les congés des employés à temps partiel, les congés parentaux et les absences de longue durée ne sont pas décrits.
"""


def _items():
    return [{"document_id": str(uuid.uuid4()), "title": title, "page": None, "excerpt": body} for title, body in DOCS]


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
    monkeypatch.setattr(mem, "embed", lambda text_: hot_vector(40))


# --- Test A: five retrieved, two cited -> only those two are verified ------------------------------------

def test_five_retrieved_two_cited_only_the_two_are_verified_with_their_own_numbers():
    items = _items()
    sources, summary = classify_sources(REPORT, items, question=QUESTION)
    assert [(s["ref"], s["title"], s["status"]) for s in sources] == [
        (1, "Rapport annuel RH - climat social", CONSULTED),
        (2, "Procédure de recrutement", VERIFIED),
        (3, "Politique de congés", VERIFIED),
        (4, "Guide d'onboarding", CONSULTED),
        (5, "Charte de l'entreprise", CONSULTED),
    ]
    # the numbering is the one the report uses: [2] is the excerpt handed out as number 2
    assert [s["document_id"] for s in sources] == [it["document_id"] for it in items]
    assert summary == {"sources_count": 5, "verified_refs": [2, 3], "unverified_refs": [], "unknown_refs": []}


def test_a_citation_belongs_to_its_passage_until_the_next_heading():
    passages = cited_passages(REPORT)
    assert set(passages) == {2, 3}
    assert any("Entretien final avec la direction" in p for p in passages[2])
    assert not any("congés payés" in p for p in passages[2])


# --- Test B: unknown, ambiguous or unbacked citations are never confirmed ----------------------------------

def test_unknown_unbacked_or_title_only_citations_are_never_confirmed():
    report = (
        "### Budget\nLe budget formation est de 999 000 euros [4].\n\n"   # [4] exists but says nothing of the kind
        "### Sources\n- [5] Charte de l'entreprise\n"                       # naming a document is not using it
        "- [9] Rapport inconnu\n"                                           # never handed out
        "### Recrutement\nSelon [2, 12] : tri des CV par le service RH, entretien technique avec l'équipe, "
        "entretien final avec la direction pour les postes seniors.\n"
    )
    sources, summary = classify_sources(report, _items(), question=QUESTION)
    status = {s["ref"]: s["status"] for s in sources}
    assert status == {1: CONSULTED, 2: VERIFIED, 3: CONSULTED, 4: CITED_UNVERIFIED, 5: CITED_UNVERIFIED}
    assert summary["unknown_refs"] == [9, 12] and summary["unverified_refs"] == [4, 5]


def test_a_report_without_any_citation_confirms_nothing():
    sources, summary = classify_sources(REPORT.replace("[2]", "").replace("[3]", ""), _items(), question=QUESTION)
    assert {s["status"] for s in sources} == {CONSULTED} and summary["verified_refs"] == []


def test_the_chat_verifier_alone_would_have_confirmed_every_document():
    """Why the citation is required: on a long report the overlap test of the
    chat verifier matches every RH document - the original defect."""
    from app.agent.grounding import Evidence, verify_answer
    evidence = Evidence()
    candidates = {}
    for it in _items():
        evidence.add(it["excerpt"], document_id=it["document_id"], title=it["title"])
        candidates[it["document_id"]] = {"title": it["title"]}
    broad = verify_answer(REPORT + "\nLes valeurs, le télétravail, le matériel et la formation sécurité ne sont pas "
                          "détaillés pour les recrutements.", evidence, candidates, question=QUESTION)
    assert len(broad.sources) > 2


# --- Test D: the workflow, end to end, with the events really recorded ------------------------------------

def test_the_worker_keeps_every_retrieved_document_but_confirms_only_the_cited_ones(db, make_test_user, monkeypatch):
    user = make_test_user(username="src_rh", role="HR")
    _fake_planner(monkeypatch, _plan("document_analysis", "reporting"))
    mission = _plan_now(db, user, QUESTION)
    assert mission.status == "draft"
    mis.approve_mission(db, user, mission.id)
    seen = _fake_execution(monkeypatch, results=_items(), answer=REPORT)
    mission_id, outcome = _run_next()
    assert outcome == "completed"

    done = _fresh(AgentMission, mission_id)
    assert [(s["ref"], s["status"]) for s in done.sources] == [
        (1, CONSULTED), (2, VERIFIED), (3, VERIFIED), (4, CONSULTED), (5, CONSULTED)]
    _, events = mis.get_mission(db, user, mission_id)
    kinds = [e.kind for e in events]
    assert kinds == ["planned", "approved", "started", "step_started", "step_completed", "step_started", "step_completed",
                     "sources_retrieved", "completed"]
    completed = events[-1].detail
    assert completed["verified_refs"] == [2, 3] and completed["unknown_refs"] == [] and completed["sources_count"] == 5
    assert events[kinds.index("sources_retrieved")].detail == {"count": 5}  # the same 5 excerpts, numbered once

    # the API carries the number and the kind of each source
    body = _client(agents_router.router, db, user).get(f"/api/agents/me/missions/{mission_id}").json()
    assert [(s["ref"], s["title"], s["status"]) for s in body["sources"]][1:3] == [
        (2, "Procédure de recrutement", VERIFIED), (3, "Politique de congés", VERIFIED)]

    # the prompt asks to tell facts, calculations and gaps apart, and no meta sentence
    system = " ".join(m["content"] for m in seen["prompts"][-1] if m["role"] == "system")  # the final report
    assert "calcul :" in system and "information manquante" in system and "Fin du rapport" in system
    assert "extraits numérotés fournis" not in system


# --- Test C: another user sees neither the mission nor its sources ----------------------------------------

def test_another_user_cannot_read_a_mission_or_its_sources(db, make_test_user, monkeypatch):
    owner = make_test_user(username="src_owner", role="HR")
    other = make_test_user(username="src_other", role="HR")
    director = make_test_user(username="src_dir", role="DIRECTOR")
    _fake_planner(monkeypatch, _plan("document_analysis"))
    mission = _plan_now(db, owner, QUESTION)
    mis.approve_mission(db, owner, mission.id)
    _fake_execution(monkeypatch, results=_items(), answer=REPORT)
    mission_id, _ = _run_next()

    for intruder in (other, director):
        client = _client(agents_router.router, db, intruder)
        assert client.get(f"/api/agents/me/missions/{mission_id}").status_code == 404
        assert all(m["id"] != str(mission_id) for m in client.get("/api/agents/me/missions").json())
        assert client.post(f"/api/agents/me/missions/{mission_id}/cancel").status_code == 404


# --- P3: missions carried out step by step -----------------------------------------------------------------

def test_a_cancel_during_a_step_stops_the_mission_before_the_next_one(db, make_test_user, monkeypatch):
    from app.core.database import SessionLocal
    user = make_test_user(username="src_cancel", role="HR")
    _fake_planner(monkeypatch, _plan("document_analysis", "reporting", "hr_process_analysis"))
    mission = _plan_now(db, user, QUESTION)
    mis.approve_mission(db, user, mission.id)
    seen = _fake_execution(monkeypatch, results=_items(), answer=REPORT)
    searched = mis.mcp_client.call_tool

    async def call_tool(session, name, arguments):  # the owner cancels while step 1 searches
        result = await searched(session, name, arguments)
        other = SessionLocal()
        try:
            other.get(AgentMission, mission.id).cancel_requested = True
            other.commit()
        finally:
            other.close()
        return result

    monkeypatch.setattr(mis.mcp_client, "call_tool", call_tool)
    mission_id, outcome = _run_next()
    assert outcome == "cancelled" and _fresh(AgentMission, mission_id).status == "cancelled"
    assert len(seen["tool_calls"]) == 1, "step 2 never started"
    kinds = [e.kind for e in mis.get_mission(db, user, mission_id)[1]]
    assert kinds.count("step_completed") == 1 and kinds[-1] == "cancelled" and "completed" not in kinds


def test_a_step_without_documents_is_marked_as_part_of_the_final_synthesis(db, make_test_user, monkeypatch):
    user = make_test_user(username="src_synth", role="HR")
    _fake_planner(monkeypatch, _plan("document_analysis", "task_management"))
    mission = _plan_now(db, user, QUESTION)
    mis.approve_mission(db, user, mission.id)
    seen = _fake_execution(monkeypatch, results=_items(), answer=REPORT)
    mission_id, outcome = _run_next()
    assert outcome == "completed"
    steps = [e.detail for e in mis.get_mission(db, user, mission_id)[1] if e.kind == "step_completed"]
    assert [(s["index"], s["mode"]) for s in steps] == [(1, "documents"), (2, "synthesis")]
    assert steps[1]["refs"] == [] and steps[1]["notes"] == ""
    assert len(seen["tool_calls"]) == 1 and len(seen["prompts"]) == 2  # notes of step 1 + final report
