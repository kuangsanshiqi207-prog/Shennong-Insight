"""Build the model input and define which evidence IDs are visible."""

import json

from app.core.config.rag import PROMPT_SOURCE_CHARS, PROMPT_SOURCE_LIMITS

from ..understanding.fields import FIELDS, OVERVIEW_FIELDS
from .templates import prompt

SYSTEM = prompt("answer")


def prompt_ids(records):
    priority = {"禁忌": 0, "毒性": 1, "功效": 2, "主治": 3, "性味": 4, "归经": 5}
    graph = [i for i, r in enumerate(records, 1) if r["source_type"] == "KG"]
    graph.sort(
        key=lambda i: priority.get(records[i - 1]["section"].rsplit("·", 1)[-1], 6)
    )
    books = [i for i, r in enumerate(records, 1) if r["source_type"] == "VECTOR"]
    web = [i for i, r in enumerate(records, 1) if r["source_type"] == "WEB"]
    # Never hide the origin behind the normal six-source cutoff on a full overview.
    limit = PROMPT_SOURCE_LIMITS["KG"]
    labels = {records[i - 1]["section"].rsplit("·", 1)[-1] for i in graph}
    if labels == {FIELDS[k][0] for k in OVERVIEW_FIELDS}:
        limit = max(limit, len(OVERVIEW_FIELDS))
    return set(
        graph[:limit]
        + books[: PROMPT_SOURCE_LIMITS["VECTOR"]]
        + web[: PROMPT_SOURCE_LIMITS["WEB"]]
    )


def messages(question, scope, records, *, limit=PROMPT_SOURCE_CHARS):
    chosen = prompt_ids(records)
    sources = [
        dict(row, id=i, text=row["text"][:limit])
        for i, row in enumerate(records, 1)
        if i in chosen
    ]
    payload = {"question": question, "name": scope.name, "sources": sources}
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
