"""Timings and counters for one chat turn, logged as a single line at its end.

    with measure_turn() as metrics:        # routers/chat.py, once per turn
        with stage("web_search"): ...      # anywhere below, including threads
        count("external_requests")

Stages: classification, document_retrieval, web_search, web_extraction,
llm_answer (and any other name a caller times). Counters: llm_calls,
external_requests, cache_hits / cache_lookups. `llm_first_token` is the
time from the start of the turn to the first answer token the model
streamed - the moment the user can start reading.

Outside a measured turn (workers, tests) every helper is a no-op. The
metrics object is shared, not copied, by asyncio.to_thread and by the page
fetch pool (which runs each job in a copied context), so a thread's counts
land in the turn that started it. Never records a prompt, an answer, a URL
or a query - only names, durations and counts.
"""

import contextvars
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

logger = logging.getLogger("orbitia.metrics")


@dataclass
class TurnMetrics:
    started: float = field(default_factory=time.monotonic)
    stages: dict[str, float] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    llm_seconds: float = 0.0
    llm_first_token: float | None = None
    route: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add_stage(self, name: str, seconds: float) -> None:
        with self._lock:
            self.stages[name] = self.stages.get(name, 0.0) + seconds

    def add(self, name: str, n: int = 1) -> None:
        with self._lock:
            self.counters[name] = self.counters.get(name, 0) + n

    def summary(self) -> str:
        total = time.monotonic() - self.started
        stages = " ".join(f"{name}={seconds:.2f}s" for name, seconds in self.stages.items()) or "-"
        lookups = self.counters.get("cache_lookups", 0)
        cache = f"{self.counters.get('cache_hits', 0)}/{lookups}" if lookups else "-"
        ttft = f"{self.llm_first_token:.2f}s" if self.llm_first_token is not None else "-"
        return (
            f"route={self.route or '-'} total={total:.2f}s ttft={ttft} llm_calls={self.counters.get('llm_calls', 0)} "
            f"llm_time={self.llm_seconds:.2f}s external_requests={self.counters.get('external_requests', 0)} "
            f"cache_hits={cache} stages[{stages}]"
        )


_current: contextvars.ContextVar[TurnMetrics | None] = contextvars.ContextVar("orbitia_turn_metrics", default=None)


def current() -> TurnMetrics | None:
    return _current.get()


@contextmanager
def measure_turn() -> Iterator[TurnMetrics]:
    metrics = TurnMetrics()
    token = _current.set(metrics)
    try:
        yield metrics
    finally:
        _current.reset(token)


@contextmanager
def stage(name: str) -> Iterator[None]:
    metrics = _current.get()
    started = time.monotonic()
    try:
        yield
    finally:
        if metrics is not None:
            metrics.add_stage(name, time.monotonic() - started)


def count(name: str, n: int = 1) -> None:
    metrics = _current.get()
    if metrics is not None:
        metrics.add(name, n)


def cache_lookup(hit: bool) -> None:
    metrics = _current.get()
    if metrics is not None:
        metrics.add("cache_lookups")
        if hit:
            metrics.add("cache_hits")


def llm_call(seconds: float) -> None:
    metrics = _current.get()
    if metrics is not None:
        metrics.add("llm_calls")
        with metrics._lock:
            metrics.llm_seconds += seconds


def first_token() -> None:
    """The first streamed answer token of the turn (later ones are ignored)."""
    metrics = _current.get()
    if metrics is not None and metrics.llm_first_token is None:
        metrics.llm_first_token = time.monotonic() - metrics.started


def set_route(intent: str) -> None:
    metrics = _current.get()
    if metrics is not None:
        metrics.route = intent
