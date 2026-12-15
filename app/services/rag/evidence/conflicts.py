"""Conservative detection of explicit, opposing temperature descriptions."""

import re

from ..validation.grounding import compact
from ..validation.safety import unsafe
from .pool import WEB_PREFIX

# Deliberately ignore qualified, mixed, processed or ambiguous descriptions.
_NATURE = re.compile(
    r"(?:味)?[甘酸苦辛咸淡涩、，,]*(?:性|气)?(?:微|大)?([寒凉温热])(?:[。；;]|$)"
)


def _description(row):
    text = row["text"]
    if row["source_type"] == "KG" and row["section"].endswith("·性味"):
        excerpt = text
    elif row["source_type"] == "VECTOR":
        match = re.search(r"【气味】[^。\n【]{1,30}(?:。|$)", text)
        if not match:
            return None
        excerpt = match[0]
    elif row["source_type"] == "WEB":
        excerpt = text
        if not text.startswith(row["subject"] + "的性味"):
            return None
    else:
        return None
    value = (
        compact(excerpt)
        .removeprefix("【气味】")
        .removeprefix(row["subject"] + "的性味")
    )
    match = _NATURE.fullmatch(value.lstrip("为:"))
    if not match or unsafe(excerpt):
        return None
    return match[1] in "寒凉", excerpt


def opposing_descriptions(subject, records):
    sides = {}
    for row in records:
        if row.get("subject", subject) != subject:
            continue
        description = _description(dict(row, subject=subject))
        if description:
            side, snippet = description
            sides.setdefault(side, (row, snippet))
    if len({(r["source_type"], r["doc_id"]) for r, _ in sides.values()}) < 2:
        return []
    return list(sides.values())


def flag_differences(subject, records, result):
    sides = opposing_descriptions(subject, records)
    if not sides or result.get("refused"):
        return result
    refs = list(result["citations"])
    parts = []
    for row, snippet in sides:
        ref = {k: v for k, v in row.items() if k not in {"subject", "aspect", "text"}}
        web = row["source_type"] == "WEB"
        ref["snippet"] = (WEB_PREFIX if web else "") + snippet
        if ref not in refs:
            refs.append(ref)
        source = "联网资料概述" if web else "《" + row["title"].strip("《》") + "》"
        parts.append(f"{source}记作“{snippet.rstrip('。')}”[{refs.index(ref) + 1}]")
    notice = f"{subject}的性味记载有差异，" + "，".join(parts) + "。"
    if (
        len(refs) == 2
        and result.get("reason") != "PARTIAL"
        and all(
            any(r["snippet"].endswith(snippet) for r in refs) for _, snippet in sides
        )
    ):
        answer = notice
    else:
        answer = result["answer"] + "\n\n" + notice
    return dict(
        result,
        answer=answer,
        citations=refs,
        evidence_count=max(result.get("evidence_count", 0), len(refs)),
        degraded=True,
        reason="PARTIAL",
        degraded_reasons=[*result.get("degraded_reasons", []), "source_disagreement"],
    )
