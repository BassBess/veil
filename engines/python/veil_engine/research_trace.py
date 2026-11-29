"""Bounded, process-local observation. The sidecar exposes no trace action."""
from contextlib import contextmanager
from contextvars import ContextVar

ACTIVE = ContextVar("veil_research_trace", default=None)
COMPONENT = ContextVar("veil_research_component", default="pipeline")


class Trace:
    def __init__(self, limit=40_000):
        self.limit = limit
        self.events = []
        self.dropped = 0

    def add(self, stage, start, end, *, category=None, native=None, score=None,
            reason=None, position=None, word=None, window=None, alternative=None,
            alternative_score=None, alternative_category=None, source=None):
        if len(self.events) == self.limit:
            self.dropped += 1
            return
        self.events.append((COMPONENT.get(), stage, start, end, category, native, score,
                            reason, position, word, window, alternative, alternative_score,
                            alternative_category, source))


@contextmanager
def capture(limit=40_000):
    trace = Trace(limit)
    token = ACTIVE.set(trace)
    try:
        yield trace
    finally:
        ACTIVE.reset(token)


@contextmanager
def component(name):
    token = COMPONENT.set(name)
    try:
        yield
    finally:
        COMPONENT.reset(token)


def spans(stage, items):
    trace = ACTIVE.get()
    if trace is not None:
        for item in items:
            trace.add(stage, item["start"], item["end"], category=item.get("entity_type"),
                      score=item.get("confidence"), source=item.get("source"))
