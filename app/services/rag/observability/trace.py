"""Opt-in per-turn diagnostics. Never serialize questions, identities or source text."""

import json
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

from app.core.config import settings

_log = logging.getLogger("shennong.qa.trace")
_log.propagate = False
if not _log.handlers:
    _log.addHandler(logging.StreamHandler())
_log.setLevel(logging.INFO)

_current = ContextVar("qa_trace", default=None)
_ROUTES = frozenset(
    [
        "KG",
        "VECTOR",
        "HYBRID",
        "REFUSE",
        "GENERAL",
        "CHAT",
        "SYSTEM",
        "CONCEPT",
        "TEXT_ID",
        "WEB",
    ]
)


def step(stage, *, route=None, **counts):
    """Callers supply a constant stage name and numeric counters only."""
    state = _current.get()
    if state is None:
        return
    started, events = state
    event = {"stage": stage, "ms": round((perf_counter() - started) * 1000, 1)}
    if route in _ROUTES:
        event["route"] = route
    event.update(
        {key: value for key, value in counts.items() if type(value) in (bool, int)}
    )
    events.append(event)


@contextmanager
def trace_turn():
    if not settings.qa_trace:
        yield
        return
    events = []
    token = _current.set((perf_counter(), events))
    try:
        yield
    except BaseException:
        step("interrupted")
        raise
    finally:
        _current.reset(token)
        _log.info(
            "qa_trace %s",
            json.dumps(
                {"turn": uuid4().hex[:12], "events": events}, separators=(",", ":")
            ),
        )
