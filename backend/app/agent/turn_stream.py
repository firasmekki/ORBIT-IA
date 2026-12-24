"""Live progress of a chat turn, for /api/chat/stream (routers/chat.py).

    with stream_to(sink):                   # the streaming endpoint only
        ... run_agent_turn(...) ...
    emit_stage("Recherche sur Internet…")   # a short, user-facing step label
    with answer_phase():                    # this model call writes the answer:
        await chat_completion(...)          # its tokens go out as "delta" events

Events handed to the sink: {"type": "stage", "label"} and {"type":
"delta", "text"}. Only labels written for users and the answer's own text
ever go out - never a tool argument, a query, a document excerpt or an
internal status. Streamed text is provisional: the endpoint always ends
with the final, verified answer (URLs, citations and numbers checked by
web_answer / grounding), which replaces it.

The sink is called from the event loop or from worker threads (web page
reads); stream_to makes it thread-safe. Without a sink every emit is a
no-op, so /api/chat behaves exactly as before.
"""

import asyncio
import contextvars
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_sink: contextvars.ContextVar[Callable[[dict], None] | None] = contextvars.ContextVar("orbitia_turn_sink", default=None)
_answer: contextvars.ContextVar[bool] = contextvars.ContextVar("orbitia_answer_phase", default=False)


@contextmanager
def stream_to(sink: Callable[[dict], None]) -> Iterator[None]:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    def deliver(event: dict) -> None:
        if loop is None or _in_loop_thread(loop):
            sink(event)
        else:
            loop.call_soon_threadsafe(sink, event)

    token = _sink.set(deliver)
    try:
        yield
    finally:
        _sink.reset(token)


def _in_loop_thread(loop: asyncio.AbstractEventLoop) -> bool:
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


def emit_stage(label: str) -> None:
    sink = _sink.get()
    if sink is not None:
        sink({"type": "stage", "label": label})


def emit_delta(text: str) -> None:
    sink = _sink.get()
    if sink is not None and text:
        sink({"type": "delta", "text": text})


@contextmanager
def answer_phase() -> Iterator[None]:
    """The model call inside writes the user's answer: llm_client streams it."""
    token = _answer.set(True)
    try:
        yield
    finally:
        _answer.reset(token)


def in_answer_phase() -> bool:
    return _answer.get()
