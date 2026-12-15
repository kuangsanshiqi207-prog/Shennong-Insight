"""Build the model input and define which evidence IDs are visible."""

import json

from app.core.config.rag import PROMPT_SOURCE_CHARS, PROMPT_SOURCE_LIMITS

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
    return set(
        graph[: PROMPT_SOURCE_LIMITS["KG"]]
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
