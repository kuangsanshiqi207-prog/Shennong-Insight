"""One immutable retrieval plan per subject and compatible set of fields."""

from ..contracts import QueryPlan
from ..evidence.classics import focus_keys
from ..understanding.fields import OVERVIEW_FIELDS, herb_overview, requested_fields, subqueries
from ..understanding.traits import trait_key
from .router import plan


async def prepare(coordinator, question, scope, exclude_chunks=()):
    lookup = getattr(coordinator, "resolve_for_query", None)
    original = scope
    scope, card, error = await lookup(scope) if lookup else (scope, None, "")
    if trait_key(question) and scope.name != original.name:
        scope, card = original, None
    decision = plan(question, scope)
    overview = herb_overview(question, original.name)
    fields = OVERVIEW_FIELDS if overview else tuple(requested_fields(question))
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
        overview=overview,
    )


def tasks_for(scope, question, *, comparing=False):
    """Keep the same field split for single questions and every comparison member."""
    parts = subqueries(question, scope.name)
    if not parts:
        return [(scope.name, scope, question)]
    prefix = scope.name + "·" if comparing else ""
    return [(prefix + label, scope, text) for label, text in parts]
