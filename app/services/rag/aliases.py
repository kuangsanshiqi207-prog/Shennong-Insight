"""Textual name evidence, not botanical identity or substitution."""

import csv
import re
from collections import defaultdict

from app.services.vector.index import DATA

HEADING = re.compile(r"【释名】((?:（[^（）]*）|[^（。【])+)")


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

    def answer(self, entry, books, alias=None):
        citations, groups = [], {}
        for row, names, quote in self.forward.get(entry, ()):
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
            answer = f"在已核对的古籍中，“{alias}”是{entry}的别名。" + "".join(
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
