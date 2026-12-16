"""Check requested fields against cited sections, never against generated prose."""

import asyncio
import json
import re

import httpx

from app.core.config.rag import INTENT_TIMEOUT_S
from app.core.exceptions import QaTimeout, RagUnavailable

from ..generation.templates import prompt

from ..evidence.records import citations_of
from ..evidence.classics import PATTERNS
from ..evidence.pool import alias_passage
from ..understanding.fields import ALIAS, FIELDS
from ..understanding.traits import observations, target_parts, trait_key


HERB_LABELS = {label for label, _ in FIELDS.values()} | {"别名"}
REVIEW = prompt("relevance")


async def review_open_answer(request, result, client, deadline):
    """Only review ambiguous, open-ended answers. A reviewer cannot add facts."""
    if (request.fields or request.decision.formulas or request.decision.compat
            or ALIAS.search(request.question) or public_fields(request.question)
            or not client):
        return None
    remainder = request.question.replace(request.scope.name, "").strip(" ？?。的")
    if not remainder or re.fullmatch(r"(?:请|介绍|一下|概述|简介|看看|是什么|怎么样|呢)+", remainder):
        return None
    budget = min(INTENT_TIMEOUT_S, deadline - asyncio.get_running_loop().time() - 1)
    if budget <= 0:
        return None
    payload = {"question": request.question, "subject": request.scope.name,
               "answer": result["answer"][:900],
               "evidence": [r["snippet"][:180] for r in result["citations"][:6]]}
    try:
        async with asyncio.timeout(budget):
            raw = await client.chat(
                [{"role": "system", "content": REVIEW},
                 {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                temperature=0, max_tokens=24, disable_thinking=True,
            )
        data = json.loads(raw)
        if isinstance(data, dict) and type(data.get("relevant")) is bool:
            return data["relevant"]
    except (TimeoutError, TypeError, ValueError, RuntimeError, httpx.HTTPError, QaTimeout, RagUnavailable):
        pass
    return None


def graph_label(ref):
    if ref["source_type"] == "KG":
        return ref["section"].rsplit("·", 1)[-1]


def missing_fields(request, citations):
    if (
        request.decision.formulas
        or request.decision.compat
        or request.decision.route not in {"KG", "HYBRID"}
    ):
        return ()
    covered = {graph_label(ref) for ref in citations}
    return tuple(key for key in request.fields if FIELDS[key][0] not in covered)


def public_fields(question):
    """Additional public topics without a dedicated KG field."""
    labels = []
    for label, pattern in (
        ("成分", "化学成分|主要成分|有效成分|成分|含有什么"),
        ("果期", "果期|什么时候结果|结果时间"),
        ("花期", "花期|何时开花|什么时候开花"),
        ("产地", "产地|产区|哪里出产"),
        ("分布", "分布|生长在哪里"),
        ("生长环境", "生长环境|生境"),
    ):
        if re.search(pattern, question):
            labels.append(label)
    return labels


def evidence_gaps(request, citations):
    """Return uncovered fields and whether any citation answers the question."""
    citations = [
        ref for ref in citations
        if (ref.get("snippet") or "").strip()
        and not (
            graph_label(ref) in HERB_LABELS
            and request.scope.herb_id and ref.get("doc_id")
            and ref["doc_id"] != request.scope.herb_id
        )
    ]
    if request.decision.formulas:
        return (), not any(graph_label(r) == "方剂条目" for r in citations)
    if not request.fields:
        if ALIAS.search(request.question):
            return (), not any(
                graph_label(r) == "别名" or alias_passage(r.get("snippet", ""))
                for r in citations
            )
        topics = public_fields(request.question)
        if topics:
            return (), not any(
                label in r.get("snippet", "") for label in topics for r in citations
            )
        # Broad introductions can use any substantive, subject-bound passage.
        subjects = (request.scope.name, *request.scope.entries)
        return (), not any(
            (ref.get("doc_id") and ref["doc_id"] == request.scope.herb_id)
            or any(name and name in " ".join(
                ref.get(key) or "" for key in ("title", "section", "snippet")
            ) for name in subjects)
            for ref in citations
        )
    gaps = []
    for key in request.fields:
        trait = trait_key(request.question) if key == "appearance" else None
        if trait:
            targets = target_parts(request)
            covered = any(
                next(observations(r.get("snippet", ""), trait, targets), None)
                for r in citations
            )
        else:
            pattern = PATTERNS.get(key)
            covered = any(
                graph_label(r) == FIELDS[key][0]
                or (key == "appearance" and r["source_type"] == "PLANT")
                or (r["source_type"] == "VECTOR" and (
                    FIELDS[key][0] in r.get("snippet", "")
                    or (pattern and pattern.search(r.get("snippet", "")))
                ))
                for r in citations
            )
        if not covered:
            gaps.append(key)
    return tuple(gaps), len(gaps) == len(request.fields)


def complete_local(request, records, answer, citations):
    """Restore requested graph fields omitted by generation using exact local evidence."""
    available = {
        graph_label(record): record
        for record in records
        if record["source_type"] == "KG"
    }
    for key in missing_fields(request, citations):
        label = FIELDS[key][0]
        if label in available and key != "contraindications":
            ref = citations_of([available[label]])[0]
            citations.append(ref)
            answer += f"\n\n{label}：{ref['snippet']}[{len(citations)}]"
    return answer


def mark_partial(result, missing):
    if not missing or result.get("refused"):
        return result
    labels = [FIELDS[key][0] for key in missing if key != "contraindications"]
    if labels and "partial_channel_kg" not in result.get("degraded_reasons", []):
        prefix = (
            "图谱中"
            if any(r["source_type"] == "VECTOR" for r in result["citations"])
            else ""
        )
        result["answer"] += (
            "\n\n" + prefix + "暂未找到可核对的" + "、".join(labels) + "资料。"
        )
    if "contraindications" in missing and "missing_cautions" not in result.get("degraded_reasons", []):
        result["answer"] += "\n\n暂未查到可核实的用药注意事项，不能据此判断用药安全。"
    if "toxicity" in missing:
        result["answer"] += "缺少毒性记录不能说明无毒。"
    result.update(reason="PARTIAL", degraded=True)
    result["degraded_reasons"] = list(
        dict.fromkeys(
            [
                *result.get("degraded_reasons", []),
                *("missing_field_" + key for key in missing),
            ]
        )
    )
    return result


def remaining_web_fields(keys, name, refs):
    return tuple(
        key
        for key in keys
        if not any(
            ref.get("source_type") == "WEB"
            and name in ref["snippet"]
            and FIELDS[key][0] in ref["snippet"]
            for ref in refs
        )
    )


def channel_notice(decision, records, missing_books, failures, reasons):
    """Identify absent sources only after licensing and field filters have run."""
    available = {row["source_type"] for row in records}
    notices = []
    if decision.route == "HYBRID":
        for channel, label in (("KG", "现代药典图谱"), ("VECTOR", "古籍原文")):
            if channel in available:
                continue
            reasons.extend(["partial_channel", "partial_channel_" + channel.lower()])
            error = failures.get(channel)
            if error:
                notices.append(
                    label
                    + ("检索超时" if error == "UPSTREAM_TIMEOUT" else "检索暂时不可用")
                )
            else:
                notices.append("未检索到可核实的" + label + "证据")
    if missing_books and "VECTOR" in available:
        notices.append("未取得《" + "》《".join(missing_books) + "》的可核实条目")
        reasons.append("missing_books_partial")
    if not notices:
        return ""
    return "，".join(notices) + "。以上仅列出本次可核实的资料。"


def warning_matches(text, kind):
    """A general precaution cannot answer a question about food or drug interactions."""
    if kind == "food":
        return bool(re.search("饮食|食物|食材|食品|忌口|忌食|忌吃", text))
    return bool(
        re.search("同用|同服|合用|并用|相反|相克|配伍|不宜与|不可与|不能与", text)
    )
