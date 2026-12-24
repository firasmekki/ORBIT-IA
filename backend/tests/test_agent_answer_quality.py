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
