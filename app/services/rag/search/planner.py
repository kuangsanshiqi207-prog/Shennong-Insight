"""One immutable retrieval plan per subject and compatible set of fields."""

from ..contracts import QueryPlan
from ..evidence.classics import focus_keys
from ..understanding.fields import requested_fields, subqueries
from .router import plan


async def prepare(coordinator, question, scope, exclude_chunks=()):
    lookup = getattr(coordinator, "resolve_for_query", None)
    scope, card, error = await lookup(scope) if lookup else (scope, None, "")
    decision = plan(question, scope)
    fields = tuple(requested_fields(question))
    focus = (
        focus_keys(question, fields) if decision.route in {"VECTOR", "HYBRID"} else ()
    )
    return QueryPlan(
        question,
        scope,
        decision,
        fields,
        tuple(exclude_chunks),
        card,
        error,
        focus,
    )


def tasks_for(scope, question, *, comparing=False):
    """Keep the same field split for single questions and every comparison member."""
    parts = subqueries(question, scope.name)
    if not parts:
        return [(scope.name, scope, question)]
    prefix = scope.name + "·" if comparing else ""
    return [(prefix + label, scope, text) for label, text in parts]
