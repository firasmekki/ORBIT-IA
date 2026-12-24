"""ORBIT Agents - final fixes: an approved memory backs a personal answer
(never a document, never outside agent mode), agent-mode messages never reach
the Director-readable audit or alerts, and Mon Agent resumes its own
conversations. Model and MCP faked; database real (orbitia_test_agents only)."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import text

import app.agent.orchestrator as orchestrator
import app.mcp.server as mcp_server
import app.routers.chat as chat_router
from app.core.security import mint_internal_token
from app.mcp import context as mcp_context
from app.models.alert import Alert
from app.models.audit import AuditLog
from app.models.chat import Conversation
from app.orbit_agents import chat as agent_chat
from app.orbit_agents import memory as mem
from app.policy.rules import Grant
from app.schemas.chat import ChatRequest
from tests.conftest import hot_vector

MARKER = f"PRIVATE-{uuid.uuid4().hex[:8].upper()}"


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
    monkeypatch.setattr(mem, "embed", lambda text_: hot_vector(3 if "code" in text_.lower() else 40))


def _employee_grant():
    return Grant(role="EMPLOYEE", departments=frozenset({"GENERAL"}), max_level="INTERNAL", max_level_rank=1,
                 tools=frozenset({"search_documents", "get_document"}))


def _install(monkeypatch, *, reply: str, tokens: list | None = None, prompts: list | None = None):
    @asynccontextmanager
    async def fake_session(token):
        yield object()

    async def fake_call_tool(session, name, arguments):
        return {"results": []}  # no company document mentions the value

    async def fake_llm(messages, tools=None):
        if prompts is not None:
            prompts.append(list(messages))
        return {"content": reply, "tool_calls": None}

    def mint(**kwargs):
        if tokens is not None:
            tokens.append(kwargs)
        return "fake-token"

    monkeypatch.setattr(orchestrator, "open_mcp_session", fake_session)
    monkeypatch.setattr(orchestrator, "mint_internal_token", mint)
    monkeypatch.setattr(orchestrator, "call_tool", fake_call_tool)
    monkeypatch.setattr(orchestrator, "chat_completion", fake_llm)


# --- Fix 1: an approved memory in a real (documents-route) agent turn ---------------------------------

async def test_an_approved_memory_backs_a_personal_answer_never_a_source(monkeypatch):
    _install(monkeypatch, reply="D'après vos notes, votre code projet préféré est ZEBRA-48213.")
    turn = agent_chat.AgentTurnContext("<<CONTEXTE AGENT>>\n- Mon code projet préféré est ZEBRA-48213\n<<FIN>>",
                                       ("Mon code projet préféré est ZEBRA-48213",))
    with agent_chat.agent_context(turn):
        result = await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(),
                                                   message="Quel est mon code projet préféré ?", history=[])
    assert "48213" in result.answer
    assert result.sources == [], "a personal memory is never cited as a company document"


async def test_the_verifier_is_unchanged_outside_agent_mode_and_for_unshown_notes(monkeypatch):
    _install(monkeypatch, reply="Votre code projet préféré est ZEBRA-48213.")
    result = await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(),
                                               message="Quel est mon code projet préféré ?", history=[])
    assert "48213" not in result.answer  # no agent mode: the hallucination check still strips it
    other = agent_chat.AgentTurnContext("<<CONTEXTE AGENT>>\n<<FIN>>", ("Mon code projet préféré est ZEBRA-11111",))
    with agent_chat.agent_context(other):
        result = await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(),
                                                   message="Quel est mon code projet préféré ?", history=[])
    assert "48213" not in result.answer  # only the notes shown this turn back a value


async def test_the_notes_sit_next_to_the_retrieval_result_in_agent_mode_only(monkeypatch):
    """The documents route tells the model to answer from the excerpts only; in
    agent mode the owner's notes come right after, as notes - not documents."""
    prompts: list = []
    _install(monkeypatch, reply="Réponse.", prompts=prompts)
    question = "Quel est mon code de badge ?"
    with agent_chat.agent_context(agent_chat.AgentTurnContext("<<CONTEXTE AGENT>>\n<<FIN>>", ("Mon code de badge est KIWI-1",))):
        await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(), message=question, history=[])
    with agent_chat.agent_context(agent_chat.AgentTurnContext("<<CONTEXTE AGENT>>\n<<FIN>>")):
        await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(), message=question, history=[])
    await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(), message=question, history=[])

    with_notes, without_notes, plain = (p[-1]["content"] for p in prompts)
    # one retrieval instruction, with the notes as a narrow exception inside it
    assert with_notes.startswith("Aucun extrait autorisé") and "ce ne sont PAS des documents" in with_notes
    assert "- Mon code de badge est KIWI-1" in with_notes
    assert "Si, et seulement si" in with_notes and "applique les consignes ci-dessus" in with_notes
    assert with_notes.count("Je ne dispose pas") == 1  # the no-data sentence is not repeated by the notes
    assert without_notes == plain and "Notes personnelles" not in plain


def test_turn_notes_are_the_owners_active_current_memories_only(db, make_test_user):
    alice = make_test_user(username="fx_alice", role="EMPLOYEE")
    bob = make_test_user(username="fx_bob", role="EMPLOYEE")
    kept = mem.create_memory(db, alice, category="project_context", content="Mon code projet préféré est ZEBRA-1")
    mem.update_memory(db, alice, kept.id, content="Mon code projet préféré est ZEBRA-2")
    mem.propose_memory(db, alice, category="project_context", content="Mon code pending est PENDING-9")
    refused = mem.propose_memory(db, alice, category="project_context", content="Mon code refusé est REJECTED-9")
    mem.reject_memory(db, alice, refused.id)
    mem.create_memory(db, bob, category="project_context", content="Le code de Bob est BOB-7")

    turn = agent_chat.build_turn_context(db, alice, "Quel est mon code projet préféré ?")
    joined = " ".join(turn.notes)
    assert "ZEBRA-2" in joined and "ZEBRA-1 " not in joined + " "
    assert "PENDING-9" not in turn.text + joined and "REJECTED-9" not in turn.text + joined
    assert "BOB-7" not in turn.text + joined
    assert turn.text == agent_chat.build_context(db, alice, "Quel est mon code projet préféré ?")
    with agent_chat.agent_context(turn):
        assert agent_chat.current_agent_notes() == turn.notes
    assert agent_chat.current_agent_notes() == ()
    with agent_chat.agent_context("<<CONTEXTE AGENT>>\n<<FIN>>"):  # a bare text carries no note
        assert agent_chat.current_agent_notes() == ()


async def test_every_chat_turn_and_mission_mints_a_private_mcp_identity(monkeypatch):
    tokens: list = []
    _install(monkeypatch, reply="Réponse.", tokens=tokens)
    with agent_chat.agent_context(agent_chat.AgentTurnContext("<<CONTEXTE AGENT>>\n<<FIN>>")):
        await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(), message="Quel est le budget du projet ?", history=[])
    await orchestrator.run_agent_turn(user_id="u1", grant=_employee_grant(), message="Quel est le budget du projet ?", history=[])
    assert [t.get("private") for t in tokens] == [True, True]  # agent mode or not
    import inspect
    from app.orbit_agents import missions
    assert "private=True" in inspect.getsource(missions.execute_mission)


# --- Fix 2: the audit and the alerts never hold an agent-mode message -----------------------------------

def _fake_ctx(token: str):
    return SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(headers={"x-internal-auth": token})))


def test_the_mcp_audit_keeps_typed_text_out_of_private_calls(monkeypatch):
    rows: list[dict] = []
    monkeypatch.setattr(mcp_server, "log_event", lambda **kwargs: rows.append(kwargs))
    common = {"user_id": str(uuid.uuid4()), "role": "EMPLOYEE", "departments": ["GENERAL"], "max_level": "INTERNAL"}

    identity = mcp_context.extract_identity(_fake_ctx(mint_internal_token(**common, private=True)))
    assert identity.private and mcp_context.is_private_call()
    mcp_server._audit(None, user=None, role="EMPLOYEE", action="MCP_SEARCH_DOCUMENTS", decision="ALLOW", reason="ok",
                      extra={"query": f"mon code {MARKER}", "result_count": 2, "out_of_scope_hint": None})
    mcp_server._audit(None, user=None, role="EMPLOYEE", action="MCP_GENERATE_CHART", decision="ALLOW", reason="ok",
                      extra={"chart_type": "bar", "title": MARKER, "row_count": 3})
    assert MARKER not in str(rows)
    assert rows[0]["extra"]["result_count"] == 2 and rows[0]["extra"]["private_content"] is True
    assert rows[1]["extra"]["chart_type"] == "bar"

    # private is the default of every minted token; only an explicit False keeps the text
    assert mcp_context.extract_identity(_fake_ctx(mint_internal_token(**common))).private
    identity = mcp_context.extract_identity(_fake_ctx(mint_internal_token(**common, private=False)))
    assert not identity.private and not mcp_context.is_private_call()  # reset on every call
    mcp_server._audit(None, user=None, role="EMPLOYEE", action="MCP_SEARCH_DOCUMENTS", decision="ALLOW", reason="ok",
                      extra={"query": f"mon code {MARKER}", "result_count": 2})
    assert rows[2]["extra"]["query"] == f"mon code {MARKER}"  # an explicitly non-private call


async def test_an_agent_turn_leaves_no_message_argument_or_memory_in_audit_or_alerts(db, make_test_user, monkeypatch):
    user = make_test_user(username="fx_private", role="EMPLOYEE")
    trace = [
        {"tool": "search_documents", "arguments": {"query": MARKER}, "decision": "ALLOW", "reason": "ok"},
        {"tool": "get_document_section", "arguments": {"section": MARKER}, "decision": "ERROR",
         "reason": f"section « {MARKER} » introuvable", "code": "NOT_FOUND"},
        {"tool": "get_document", "arguments": {"document_id": MARKER}, "decision": "DENY",
         "reason": "Accès refusé par la politique.", "code": chat_router.ACCESS_DENIED},
    ]

    async def fake_turn(**kwargs):
        return orchestrator.AgentTurnResult(answer="Réponse.", tool_trace=[dict(t) for t in trace])

    monkeypatch.setattr(chat_router, "run_agent_turn", fake_turn)
    reply = await chat_router.chat(ChatRequest(message=f"Quel est mon code {MARKER} ?", agent=True), db=db, user=user)

    rows = db.query(AuditLog).filter(AuditLog.username == user.username).all()
    alerts = db.query(Alert).filter(Alert.username == user.username).all()
    assert {r.action for r in rows} >= {"CHAT_MESSAGE", "CHAT_TOOL_ERROR"} and alerts, "operations stay audited"
    assert MARKER not in str([(r.reason, r.extra) for r in rows]) + str([(a.title, a.description) for a in alerts])
    message = next(r for r in rows if r.action == "CHAT_MESSAGE")
    assert message.extra["private_content"] is True and message.resource_id == str(reply.conversation_id)
    assert [(t["tool"], t["decision"]) for t in message.extra["tool_trace"]] == [
        ("search_documents", "ALLOW"), ("get_document_section", "ERROR"), ("get_document", "DENY")]
    assert all("arguments" not in t for t in message.extra["tool_trace"])
    assert message.extra["tool_trace"][2]["reason"] == "Accès refusé par la politique."  # the policy's words only
    # the owner still reads their own conversation, in full
    stored = db.query(Conversation).filter_by(id=reply.conversation_id).one()
    assert stored.user_id == user.id and MARKER in stored.messages[0].content


async def test_the_assistant_audit_hides_the_question_too(db, make_test_user, monkeypatch):
    """Policy chosen on 2026-12-24: the question is masked everywhere, not only in agent mode."""
    user = make_test_user(username="fx_plain", role="EMPLOYEE")

    async def fake_turn(**kwargs):
        return orchestrator.AgentTurnResult(answer="Réponse.", tool_trace=[
            {"tool": "search_documents", "arguments": {"query": MARKER}, "decision": "ALLOW", "reason": "ok"}])

    monkeypatch.setattr(chat_router, "run_agent_turn", fake_turn)
    reply = await chat_router.chat(ChatRequest(message=f"Question {MARKER}"), db=db, user=user)
    message = db.query(AuditLog).filter(AuditLog.username == user.username, AuditLog.action == "CHAT_MESSAGE").one()
    assert MARKER not in str(message.extra) and message.extra["private_content"] is True
    assert message.extra["message_preview"] == chat_router.MESSAGE_OMITTED
    assert message.extra["tool_trace"] == [{"tool": "search_documents", "decision": "ALLOW", "code": None}]
    # the employee still reads the question in their own conversation
    stored = db.query(Conversation).filter_by(id=reply.conversation_id).one()
    assert MARKER in stored.messages[0].content


# --- Fix 4: Mon Agent resumes its own conversations --------------------------------------------------------

async def test_agent_conversations_are_labelled_and_listed_for_their_owner_only(db, make_test_user, monkeypatch):
    alice = make_test_user(username="fx_conv_a", role="EMPLOYEE")
    bob = make_test_user(username="fx_conv_b", role="EMPLOYEE")

    async def fake_turn(**kwargs):
        return orchestrator.AgentTurnResult(answer="Réponse.")

    monkeypatch.setattr(chat_router, "run_agent_turn", fake_turn)
    agent = await chat_router.chat(ChatRequest(message="Bonjour agent", agent=True), db=db, user=alice)
    plain = await chat_router.chat(ChatRequest(message="Bonjour assistant"), db=db, user=alice)
    await chat_router.chat(ChatRequest(message="Bonjour agent de Bob", agent=True), db=db, user=bob)
    follow = await chat_router.chat(ChatRequest(message="Et ensuite ?", agent=True, conversation_id=agent.conversation_id),
                                    db=db, user=alice)
    assert follow.conversation_id == agent.conversation_id

    mine = chat_router.list_conversations(workspace_id=None, agent=True, db=db, user=alice)
    assert [c.id for c in mine] == [agent.conversation_id]
    everything = chat_router.list_conversations(workspace_id=None, agent=None, db=db, user=alice)
    assert {c.id for c in everything} == {agent.conversation_id, plain.conversation_id}  # assistant history unchanged
    assert [c.id for c in chat_router.list_conversations(workspace_id=None, agent=False, db=db, user=alice)] == [
        plain.conversation_id]
    detail = chat_router.get_conversation(agent.conversation_id, db=db, user=alice)
    assert [m.role for m in detail.messages] == ["user", "assistant", "user", "assistant"]
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        chat_router.get_conversation(agent.conversation_id, db=db, user=bob)
    assert error.value.status_code == 404
