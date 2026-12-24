"""Regressions found by the quality bench of Mon Agent (real local Qwen, demo
documents): three ways the shared chat engine lost a correct answer."""
from contextlib import asynccontextmanager

import pytest

import app.agent.orchestrator as orchestrator
from app.agent.intent import detect_section_request
from app.agent.intent_router import has_document_signal, is_general_question
from app.policy.rules import Grant

POLICY = ("Politique de congés payés - Orbitia. Chaque employé à temps plein bénéficie de 25 jours de congés payés "
          "par an. Le report de congés non pris est limité à 5 jours vers l'année suivante, sauf accord exceptionnel "
          "du service RH.")


def _hr_grant():
    return Grant(role="HR", departments=frozenset({"HR", "GENERAL"}), max_level="CONFIDENTIAL", max_level_rank=2,
                 tools=frozenset({"search_documents", "get_document"}))


async def test_the_retrieval_score_never_reaches_the_model_so_a_cited_answer_is_kept(monkeypatch):
    """The model used to copy "score 0.666" from the excerpt header; the
    grounding then dropped that untraceable number with the whole line."""
    prompts = []

    @asynccontextmanager
    async def session(token):
        yield object()

    async def call_tool(_session, name, arguments):
        return {"results": [{"document_id": "doc-conges", "title": "Politique de congés", "department": "GENERAL",
                             "confidentiality": "INTERNAL", "score": 0.666, "page": None, "section": None,
                             "excerpt": POLICY}]}

    async def llm(messages, tools=None):
        prompts.append(messages)
        header = next(m["content"] for m in messages if m["role"] == "system" and "Extraits de documents" in m["content"])
        cited = header.split("- [", 1)[1].split("]", 1)[0]  # the model echoes the header, as it did
        return {"content": f"Selon **[{cited}]**, le report de congés non pris est limité à **5 jours** vers l'année "
                           "suivante, sauf accord exceptionnel du service RH.", "tool_calls": None}

    monkeypatch.setattr(orchestrator, "open_mcp_session", session)
    monkeypatch.setattr(orchestrator, "mint_internal_token", lambda **kwargs: "t")
    monkeypatch.setattr(orchestrator, "call_tool", call_tool)
    monkeypatch.setattr(orchestrator, "chat_completion", llm)
    result = await orchestrator.run_agent_turn(user_id="u1", grant=_hr_grant(), history=[],
                                               message="Combien de jours de congés non pris peut-on reporter sur l'année suivante ?")
    assert "5 jours" in result.answer and "Je ne dispose pas" not in result.answer
    assert not any("score" in m["content"] for m in prompts[0] if m["role"] == "system" and "Extraits" in m["content"])


@pytest.mark.parametrize("question", [
    "Dans quel délai un arrêt maladie doit-il être déclaré ?",
    "Pourquoi trois départs ont-ils eu lieu dans l'équipe commerciale, et quelle action a été lancée ?",
    "Combien de jours de RTT par trimestre ?",
    "Quel est le taux de turnover 2025 ?",
    "Comment se passe l'onboarding d'un nouvel arrivant ?",
    "Quelle est la procédure pour accéder aux serveurs de production ?",
    "Pourquoi l'entreprise a-t-elle lancé un plan d'accompagnement ?",
])
def test_the_companys_own_rules_are_looked_up_in_its_documents(question):
    assert has_document_signal(question) is not None


@pytest.mark.parametrize("question", [
    "Explique le principe de la photosynthèse",
    "Quelle est la différence entre un onduleur et un redresseur ?",
    "Pourquoi le ciel est-il bleu ?",
])
def test_general_knowledge_stays_general(question):
    assert has_document_signal(question) is None and is_general_question(question)


@pytest.mark.parametrize("message", [
    "Que contient la formation de la deuxième semaine d'un nouvel arrivant ?",
    "Quel est le budget du premier trimestre 2025 ?",
    "Que se passe-t-il à la troisième étape du recrutement ?",
    "Qui mène le deuxième entretien ?",
])
def test_an_ordinal_period_or_step_is_not_a_reference_to_a_previous_list(message):
    assert detect_section_request(message) is None


@pytest.mark.parametrize(("message", "nth"), [
    ("ouvre le deuxième résultat", 2), ("le deuxième", 2), ("montre la troisième occurrence", 3), ("le 2e document", 2),
])
def test_real_follow_ups_still_pick_an_item(message, nth):
    request = detect_section_request(message)
    assert request is not None and request.nth_choice == nth


# --- P2: the four-round limit and source labels copied by the model ------------------------------------

async def test_out_of_tool_rounds_the_model_answers_from_what_it_already_read(monkeypatch):
    """« Analyse ce document de test… »: the model used its four rounds on
    invalid calls although the search had found the right excerpt; the turn
    now ends with an answer from those excerpts instead of giving up."""
    calls = iter(range(100))

    @asynccontextmanager
    async def session(token):
        yield object()

    async def call_tool(_session, name, arguments):
        if name == "search_documents":
            return {"results": [{"document_id": "doc-conges", "title": "Politique de congés", "department": "GENERAL",
                                 "confidentiality": "INTERNAL", "score": 0.7, "page": None, "section": None,
                                 "excerpt": POLICY}]}
        return {"error": {"code": "NOT_FOUND", "message": "section introuvable"}}

    finals = []

    async def llm(messages, tools=None):
        if tools:  # always one more (invalid) tool call while tools are offered
            n = next(calls)
            return {"content": None, "tool_calls": [{"id": f"c{n}", "type": "function", "function": {
                "name": "get_document_section", "arguments": {"document_id": "doc-conges", "section": f"Partie {n}"}}}]}
        finals.append(messages[-1]["content"])
        return {"content": "Le report de congés non pris est limité à 5 jours vers l'année suivante, sauf accord "
                           "exceptionnel du service RH (Politique de congés).", "tool_calls": None}

    monkeypatch.setattr(orchestrator, "open_mcp_session", session)
    monkeypatch.setattr(orchestrator, "mint_internal_token", lambda **kwargs: "t")
    monkeypatch.setattr(orchestrator, "call_tool", call_tool)
    monkeypatch.setattr(orchestrator, "chat_completion", llm)
    result = await orchestrator.run_agent_turn(user_id="u1", grant=_hr_grant(), history=[],
                                               message="Analyse ce document de test et résume les règles de report.")
    assert "5 jours" in result.answer and not result.degraded
    assert "trop d'étapes" not in result.answer
    assert len(finals) == 1 and "nombre maximal d'appels d'outils" in finals[0]
    assert [s.get("title") for s in result.sources] == ["Politique de congés"]


def test_a_number_in_a_copied_source_label_is_not_a_claim_but_one_elsewhere_still_is():
    from app.agent.grounding import Evidence, verify_answer
    evidence = Evidence()
    evidence.add(POLICY, document_id="doc-conges", title="Politique de congés")
    kept = verify_answer("Selon [Politique de congés | GENERAL | INTERNAL | score 0.666], le report est limité à 5 jours.",
                         evidence, {}, question="report des congés")
    assert "limité à 5 jours" in kept.answer and kept.unsupported == []
    # an invented figure outside such a label is still removed
    invented = verify_answer("Le report est limité à 5 jours. Le budget formation est de 999 000 euros.",
                             evidence, {}, question="report des congés")
    assert "999 000" not in invented.answer and "limité à 5 jours" in invented.answer
    # a bracket with a single "|" is not a source label: its number must be backed
    fake = verify_answer("Le budget est [Budget | 777 000 euros] selon la direction.", evidence, {}, question="budget")
    assert "777 000" not in fake.answer


@pytest.mark.parametrize(("message", "intent"), [
    ("Rédige un court message pour prévenir mon manager que je pose 3 jours de congés en mars.", "DIRECT_LOCAL"),
    ("Reformule ce texte : je serai en congés la semaine prochaine.", "DIRECT_LOCAL"),
    ("Rédige un mail qui résume la politique de congés.", "LOCAL_DOCUMENTS"),
    ("Écris un message à l'équipe pour annoncer le budget marketing 2025.", "LOCAL_DOCUMENTS"),
    ("Rédige une note sur notre procédure de recrutement.", "LOCAL_DOCUMENTS"),
])
async def test_a_writing_task_uses_the_documents_only_when_it_asks_for_company_data(message, intent):
    from app.agent.intent_router import route_question
    from app.websearch.intent import decide_search_mode

    async def no_classifier(*args, **kwargs):
        return None

    route = await route_question(message, web_decision=decide_search_mode(message, enabled=False),
                                 complete_json=no_classifier)
    assert route.intent == intent
