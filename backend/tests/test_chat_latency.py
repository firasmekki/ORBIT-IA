"""Latency work on the chat turn: concurrent page reads, page cache,
documents and web searched at the same time, one model call per web answer,
streamed answers (/api/chat/stream) and per-turn metrics. All HTTP mocked."""

import asyncio
import json
import threading
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.agent import llm_client, orchestrator, turn_stream
from app.agent import web_answer as web_answer_module
from app.agent.intent_router import GENERAL_KNOWLEDGE, Route
from app.agent.model_provider import OpenAICompatibleProvider
from app.agent.web_answer import run_web_turn
from app.core import turn_metrics
from app.core.deps import get_current_user
from app.routers import chat as chat_router
from app.websearch import fetcher, service
from app.websearch.config import WebSearchConfig
from app.websearch.fetcher import FetchedPage
from app.websearch.intent import HYBRID, SearchDecision
from app.websearch.providers import WebResult
from app.websearch.service import WebSearchOutcome

PUBLIC_IP = "93.184.216.34"


def _config(**overrides) -> WebSearchConfig:
    values = dict(
        enabled=True, provider="brave", trigger="auto", max_results=5, fetch_pages=3, timeout_seconds=5,
        language="fr", country="", cache_ttl_seconds=0, max_per_hour=100, fetch_max_bytes=200_000,
        google_engine_id="", brave_api_key="BRAVE-TEST-KEY-1234567890", google_api_key="",
    )
    values.update(overrides)
    return WebSearchConfig(**values)


THREE_RESULTS = {"web": {"results": [
    {"title": f"Page {i}", "url": f"https://site{i}.example/page", "description": f"extrait {i}"} for i in (1, 2, 3)
]}}


@pytest.fixture
def web(monkeypatch):
    """Mocked provider + pages; `page_hook(url)` runs inside each page read."""
    state = SimpleNamespace(requests=[], page_hook=None)

    def search(request):
        state.requests.append(str(request.url))
        return httpx.Response(200, json=THREE_RESULTS)

    def fetch(request):
        url = str(request.url)
        state.requests.append(url)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        if state.page_hook:
            state.page_hook(url)
        return httpx.Response(200, text=f"<title>{url}</title><p>Contenu de {url}.</p>",
                              headers={"content-type": "text/html"})

    monkeypatch.setattr(service, "provider_transport", httpx.MockTransport(search))
    monkeypatch.setattr(service, "fetch_transport", httpx.MockTransport(fetch))
    monkeypatch.setattr(service, "fetch_resolver", lambda host: [PUBLIC_IP])
    fetcher._robots_cache.clear()
    service.clear_cache()
    yield state
    service.clear_cache()


def test_result_pages_are_read_at_the_same_time(web):
    # Each page waits for the two others: read one by one, the barrier would break.
    barrier = threading.Barrier(3, timeout=3)
    web.page_hook = lambda url: barrier.wait()
    outcome = service.run_web_search(None, _config(), "réglementation énergie Tunisie", None)
    assert [page.status for page in outcome.pages.values()] == ["fetched"] * 3


def test_failed_reads_are_replaced_by_the_next_results_in_order(monkeypatch, web):
    def hook(url):
        if "site1" in url:
            raise httpx.ConnectError("down")
    web.page_hook = hook
    outcome = service.run_web_search(None, _config(fetch_pages=2), "réglementation énergie Tunisie", None)
    statuses = {url: page.status for url, page in outcome.pages.items()}
    assert statuses == {"https://site1.example/page": "network", "https://site2.example/page": "fetched",
                        "https://site3.example/page": "fetched"}


def test_a_page_read_recently_is_not_read_again_and_the_cache_is_measured(web):
    config = _config(cache_ttl_seconds=600)
    first = service.run_web_search(None, config, "réglementation énergie Tunisie", None)
    sent = len(web.requests)
    with turn_metrics.measure_turn() as metrics:
        second = service.run_web_search(None, config, "réglementation énergie Tunisie", None)
    assert len(web.requests) == sent  # neither the search nor the pages went out again
    assert second.cached and [p.status for p in second.pages.values()] == ["fetched"] * 3
    # the page keeps the time it was really read: never presented as read now
    assert [p.fetched_at for p in second.pages.values()] == [p.fetched_at for p in first.pages.values()]
    assert metrics.counters.get("external_requests", 0) == 0
    assert metrics.counters["cache_hits"] == metrics.counters["cache_lookups"] == 4  # 1 search + 3 pages
    assert "cache_hits=4/4" in metrics.summary()


def test_a_measured_search_counts_its_external_requests_and_stages(web):
    with turn_metrics.measure_turn() as metrics:
        service.run_web_search(None, _config(), "réglementation énergie Tunisie", None)
    assert metrics.counters["external_requests"] == 4  # the search + 3 pages
    assert {"web_search", "web_extraction"} <= set(metrics.stages)
    summary = metrics.summary()
    assert "external_requests=4" in summary
    for private in ("réglementation", "site1.example", "BRAVE"):
        assert private not in summary  # names and numbers only


def test_hybrid_searches_documents_and_web_at_the_same_time(monkeypatch):
    web_started, local_started = threading.Event(), threading.Event()
    seen = {}
    page = WebResult("Loi", "https://energie.example/loi", "energie.example", "extrait")
    outcome = WebSearchOutcome(status="ok", provider="brave", provider_label="Brave Search", query="q",
                               results=[page], pages={page.url: FetchedPage(url=page.url, status="fetched",
                               text="La loi impose un audit.", title="Loi", fetched_at="2026-12-21T10:00:00+00:00")})

    def search(*args, **kwargs):
        web_started.set()
        seen["web_saw_local"] = local_started.wait(2)
        return outcome

    async def call_tool(session, name, arguments):
        local_started.set()
        seen["local_saw_web"] = await asyncio.to_thread(web_started.wait, 2)
        return {"results": [{"document_id": "d1", "title": "CCTP", "excerpt": "Audit tous les 10 ans."}]}

    async def answer(messages, **kwargs):
        return {"content": "Le CCTP prévoit un audit tous les 10 ans [D1], la loi un audit [W1]."}

    monkeypatch.setattr(web_answer_module, "_search", search)
    trace = []
    result = asyncio.run(run_web_turn(
        session=None, decision=SearchDecision(HYBRID, True, False, "hybride"), config=_config(),
        message="Compare les exigences de ma consultation avec la dernière loi sur l'audit énergétique",
        user_id="u1", tool_trace=trace, call_tool=call_tool,
        record_tool_call=lambda t, name, args, res: t.append({"tool": name, "decision": "ALLOW"}) or "ALLOW",
        chat_completion=answer,
    ))
    assert seen == {"web_saw_local": True, "local_saw_web": True}
    assert [t["tool"] for t in trace] == ["search_documents", "web_search"]
    assert {s["kind"] for s in result.sources} == {"web", "local"}


# --- streaming ------------------------------------------------------------------------------------------------


def _sse_body(*parts: str) -> bytes:
    chunks = [f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n\n" for p in parts]
    return ("".join(chunks) + "data: [DONE]\n\n").encode()


def test_the_answer_call_is_streamed_and_measured(monkeypatch):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=_sse_body("Bon", "jour", " !"), headers={"content-type": "text/event-stream"})

    provider = OpenAICompatibleProvider("http://llm.test", "qwen", transport=httpx.MockTransport(handler))
    monkeypatch.setattr(llm_client, "_text_provider", lambda: provider)
    events = []

    async def run():
        with turn_metrics.measure_turn() as metrics, turn_stream.stream_to(events.append):
            with turn_stream.answer_phase():
                reply = await llm_client.chat_completion([{"role": "user", "content": "Salut"}], max_tokens=50)
        return reply, metrics

    reply, metrics = asyncio.run(run())
    assert sent[0]["stream"] is True and sent[0]["max_tokens"] == 50
    assert reply["content"] == "Bonjour !"
    assert [e["text"] for e in events if e["type"] == "delta"] == ["Bon", "jour", " !"]
    assert metrics.llm_first_token is not None and metrics.counters["llm_calls"] == 1


def test_only_the_answer_call_is_streamed(monkeypatch):
    used = []

    class Provider:
        async def chat(self, payload):
            used.append("chat")
            return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

        async def chat_stream(self, payload, on_delta):
            used.append("stream")
            return 200, "x"

    monkeypatch.setattr(llm_client, "_text_provider", lambda: Provider())

    async def run():
        await llm_client.chat_completion([{"role": "user", "content": "q"}])  # e.g. the tool loop
        await llm_client.complete_json([{"role": "user", "content": "q"}], {"type": "object"})  # the classifier
        with turn_stream.answer_phase():
            await llm_client.chat_completion([{"role": "user", "content": "q"}], tools=[{"type": "function"}])
            await llm_client.chat_completion([{"role": "user", "content": "q"}])

    asyncio.run(run())
    assert used == ["chat", "chat", "chat", "stream"]


def test_a_streamed_server_error_is_the_same_user_message(monkeypatch):
    provider = OpenAICompatibleProvider(
        "http://llm.test", "qwen", transport=httpx.MockTransport(lambda request: httpx.Response(503, text="loading")))
    monkeypatch.setattr(llm_client, "_text_provider", lambda: provider)

    async def run():
        with turn_stream.answer_phase():
            await llm_client.chat_completion([{"role": "user", "content": "q"}])

    with pytest.raises(llm_client.LLMServiceError) as error:
        asyncio.run(run())
    assert error.value.kind == "loading"


def test_general_answers_are_written_in_the_answer_phase(monkeypatch):
    phases = []

    async def chat_completion(messages, tools=None, *, max_tokens=None):
        phases.append(turn_stream.in_answer_phase())
        return {"role": "assistant", "content": "Un fusible fond, un disjoncteur se réarme."}

    monkeypatch.setattr(orchestrator, "chat_completion", chat_completion)
    stages = []

    async def run():
        with turn_stream.stream_to(stages.append):
            return await orchestrator._answer_from_model(Route(GENERAL_KNOWLEDGE, False, False, "test"), [], "Fusible ?")

    result = asyncio.run(run())
    assert phases == [True] and result.answer_mode == "general"
    assert {"type": "stage", "label": "Rédaction de la réponse…"} in stages


def _stream_client(monkeypatch, fake_chat):
    app = FastAPI()
    app.include_router(chat_router.router)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="user-1")

    class Session:
        def get(self, model, ident):
            return SimpleNamespace(id=ident)

        def close(self):
            pass

    monkeypatch.setattr(chat_router, "SessionLocal", Session)
    monkeypatch.setattr(chat_router, "chat", fake_chat)
    return TestClient(app)


def _events(body: str) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in body.splitlines() if line.startswith("data: ")]


def test_stream_endpoint_sends_stages_text_then_the_final_answer(monkeypatch):
    async def fake_chat(payload, db, user):
        assert user.id == "user-1" and payload.message == "Dernière version ISO 9001 ?"
        turn_stream.emit_stage("Recherche sur Internet…")
        await asyncio.to_thread(turn_stream.emit_stage, "Lecture des sources…")  # from a worker thread too
        turn_stream.emit_delta("ISO 9001")
        return {"conversation_id": "c-1", "message": {"content": "ISO 9001:2015 [W1]"}}

    response = _stream_client(monkeypatch, fake_chat).post("/api/chat/stream", json={"message": "Dernière version ISO 9001 ?"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    events = _events(response.text)
    assert [e["type"] for e in events] == ["stage", "stage", "delta", "done"]
    assert events[1]["label"] == "Lecture des sources…"
    assert events[-1]["response"] == {"conversation_id": "c-1", "message": {"content": "ISO 9001:2015 [W1]"}}


def test_stream_endpoint_reports_refusals_like_the_chat_endpoint(monkeypatch):
    async def refused(payload, db, user):
        raise HTTPException(status_code=404, detail="Conversation introuvable.")

    events = _events(_stream_client(monkeypatch, refused).post("/api/chat/stream", json={"message": "x"}).text)
    assert events == [{"type": "error", "status": 404, "detail": "Conversation introuvable."}]

    async def broken(payload, db, user):
        raise RuntimeError("database password=hunter2 unreachable")

    events = _events(_stream_client(monkeypatch, broken).post("/api/chat/stream", json={"message": "x"}).text)
    assert events == [{"type": "error", "status": 500, "detail": chat_router.STREAM_ERROR}]  # no internal detail
