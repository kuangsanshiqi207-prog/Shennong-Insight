"""Textual name evidence, not botanical identity or substitution."""

import csv
import re
from collections import defaultdict
from functools import lru_cache

from app.services.vector.index import DATA

HEADING = re.compile(r"【释名】((?:（[^（）]*）|[^（。【])+)")


@lru_cache(maxsize=1)
def entry_map():
    mapping = defaultdict(list)
    with (DATA / "classic_entry_map.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            mapping[row["name"]].append(row["entry"])
    return {name: tuple(dict.fromkeys(values)) for name, values in mapping.items()}


def alias_index(retriever):
    if not getattr(retriever, "rows", None):
        return None
    index = getattr(retriever, "_alias_evidence", None)
    if index is None:
        index = retriever._alias_evidence = AliasIndex(retriever.rows)
    return index


def alias_lookup(question, scope, coordinator, mode):
    """Answer direct reverse lookups only from permitted, traceable passages."""
    match = re.fullmatch(
        r"(?:请问|古籍中的?|古书中的?|古人说的)*[“「]?([㐀-鿿]{2,8}?)[”」]?"
        r"(?:是(?:哪种|什么|哪味|哪一味)(?:药|中药|药材)?(?:的别名)?|是谁的别名|指什么|指的是哪种药材)[？?。]*",
        question.strip(),
    )
    if not match or match[1] == scope.name or getattr(coordinator, "preview", False):
        return None
    retriever = getattr(coordinator, "retriever", None)
    index = alias_index(retriever)
    if index is None:
        return None
    pending = mode in ("local", "course-llm") and getattr(retriever, "include_pending", False)
    return index.answer(scope.name, (), match[1], allow_pending=pending)


def candidates(row):
    text = row["text"]
    for match in HEADING.finditer(text):
        for name in re.sub("（[^（）]*）", "", match[1]).split("、"):
            if re.fullmatch("[㐀-鿿]{2,8}", name) and name in match[1]:
                yield name, match[0]
    for match in re.finditer(
        r"(?:一名|又名|亦名|别名|异名)[∶：]?([㐀-鿿]{2,8})(?=[，。、（；])", text
    ):
        yield match[1], match[0]


class AliasIndex:
    def __init__(self, rows):
        self.forward = defaultdict(list)
        self.reverse = defaultdict(set)
        by_id = {r["chunk_id"]: r for r in rows}
        with (DATA / "alias_sources.csv").open(encoding="utf-8-sig") as f:
            for source in csv.DictReader(f):
                row = by_id.get(source["chunk_id"])
                if not row or row["entry_name"] != source["entry"]:
                    continue
                found = dict(candidates(row))
                names = source["aliases"].split()
                if not set(names) <= found.keys():
                    raise ValueError("Check alias sources: " + source["chunk_id"])
                text = row["text"]
                start = min(text.index(found[n]) for n in names)
                end = max(text.index(found[n]) + len(found[n]) for n in names)
                quote = text[start:end]
                self.forward[source["entry"]].append((row, names, quote))
                for name in names:
                    self.reverse[name].add(source["entry"])

    def answer(self, entry, books, alias=None, *, allow_pending=False):
        citations, groups = [], {}
        for row, names, quote in self.forward.get(entry, ()):
            if row.get("license") not in ("公版", "授权") and not (allow_pending and row.get("license") == "pending"):
                continue
            if books and row["title"] not in books or alias and alias not in names:
                continue
            citation = {k: row[k] for k in ("doc_id", "title", "section", "chunk_id")}
            citations.append({**citation, "source_type": "VECTOR", "snippet": quote})
            for n in names:
                if not alias or n == alias:
                    groups.setdefault(n, []).append(len(citations))
        if not groups or set(books) - {c["title"] for c in citations}:
            return None
        grouped = defaultdict(list)
        for n, ids in groups.items():
            grouped[tuple(ids)].append(n)
        items = [
            "、".join(names) + "".join(f"[{i}]" for i in ids)
            for ids, names in grouped.items()
        ]
        answer = f"古籍中，{entry}还被称为" + "、".join(items) + "。"
        if alias:
            answer = f"“{alias}”这一称呼见于古籍的{entry}条目中。" + "".join(
                f"[{i + 1}]" for i in range(len(citations))
            )
        return {
            "entry": entry,
            "answer": answer,
            "refused": False,
            "route": "VECTOR",
            "reason": "OK",
            "evidence_count": len(citations),
            "citations": citations,
        }
