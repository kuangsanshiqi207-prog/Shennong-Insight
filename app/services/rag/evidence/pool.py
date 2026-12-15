"""Request-scoped evidence. Source text and citation metadata stay server-owned."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import zip_longest

from app.core.config.rag import EVIDENCE_LIMITS

from ..understanding.fields import ALIAS, FIELDS, requested_fields
from ..validation.grounding import compact
from ..validation.safety import unsafe

WEB_PREFIX = "联网回答对应片段（模型概述）："
_ALIAS = re.compile(r"【释名】|一名|又名|亦名|别名|异名")
_LIMITS = EVIDENCE_LIMITS


def unique(records):
    """Collapse formatting variants within a source, retaining independent witnesses."""
    seen = set()
    for row in records:
        key = (
            row.get("subject"),
            row.get("aspect"),
            row["source_type"],
            row["doc_id"],
            row["title"],
            row["section"],
            compact(row["text"]).rstrip("。"),
        )
        if key not in seen:
            seen.add(key)
            yield row


def group(row):
    return row["subject"], row["aspect"], row["source_type"]


def alias_passage(text):
    # Never construct a quotation from separate parts of a book.
    match = _ALIAS.search(text)
    if not match:
        return ""
    start = (
        max(text.rfind("。", 0, match.start()), text.rfind("\n", 0, match.start())) + 1
    )
    if match[0] == "【释名】":
        start = match.start()
    # A pronunciation note can contain a full stop inside the alias list.
    depth = 0
    for pos in range(start, len(text)):
        char = text[pos]
        if char in "（(":
            depth += 1
        elif char in "）)":
            depth = max(0, depth - 1)
        elif depth == 0 and char == "。":
            return text[start : pos + 1].strip()
        elif depth == 0 and char == "【" and pos > match.start():
            return text[start:pos].strip()
    return text[start:].strip()


@dataclass
class EvidencePool:
    records: list[dict] = field(default_factory=list)

    def add(self, subject, label, question, records):
        fields = {FIELDS[k][0] for k in requested_fields(question)}
        for record in records:
            kind = record["source_type"]
            text = record["text"]
            aspect = label
            if kind == "KG":
                aspect = record["section"].rsplit("·", 1)[-1]
                if fields and aspect not in fields and aspect != "方剂条目":
                    continue
            elif kind == "VECTOR" and ALIAS.search(question):
                aspect = "别名"
                text = alias_passage(text)
            if not text.strip() or unsafe(text):
                continue
            if kind == "WEB":
                labels = [
                    name
                    for name, _ in FIELDS.values()
                    if name in text and name in fields
                ]
                if labels:
                    aspect = "、".join(labels)
            self.records.append(dict(record, subject=subject, aspect=aspect, text=text))

    def supplements(self, subject, label, question, refs):
        # Verified web summaries and graph appearance bypass the passage retriever.
        for ref in refs:
            if ref["source_type"] == "WEB":
                if not ref.get("url") or not ref["snippet"].startswith(WEB_PREFIX):
                    continue
                text = ref["snippet"].removeprefix(WEB_PREFIX)
                if subject not in text:
                    continue
            elif ref["source_type"] == "KG" and ref["section"].endswith("·性状"):
                text = ref["snippet"]
            else:
                continue
            row = {key: value for key, value in ref.items() if key != "snippet"}
            self.add(subject, label, question, [dict(row, text=text)])

    def select(self):
        """Allocate one slot per subject/field/channel before filling extra slots."""
        buckets = defaultdict(list)
        for row in unique(self.records):
            buckets[group(row)].append(row)
        counts = defaultdict(int)
        chosen = []
        for batch in zip_longest(*buckets.values()):
            for row in batch:
                if row and counts[row["source_type"]] < _LIMITS[row["source_type"]]:
                    chosen.append(row)
                    counts[row["source_type"]] += 1
        if set(map(group, chosen)) != set(buckets):
            return []
        return chosen
