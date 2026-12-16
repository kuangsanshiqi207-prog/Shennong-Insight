"""Synthesize independently retrieved evidence, retaining the validated fallback."""

import asyncio
import json
import re

import httpx

from app.core.config.rag import FUSION_BUDGET_S, FUSION_MAX_TOKENS, FUSION_SOURCE_CHARS
from app.core.exceptions import QaTimeout, RagUnavailable

from ..contracts import Plan
from ..evidence.pool import WEB_PREFIX, EvidencePool, group
from ..observability.trace import step
from ..understanding.comparison import PAIR_FIELDS, PAIR_QUERY
from ..validation.citation import validate
from .generator import request_draft
from .messages import SYSTEM
from .templates import prompt

POLICY = prompt("fusion")


def checked(raw, records):
    answer, refs = validate(raw, records, Plan("HYBRID"))
    if set(map(group, refs)) != set(map(group, records)):
        raise ValueError("Incomplete subject or source coverage")
    subjects = {r["subject"] for r in refs}
    for paragraph in answer.split("\n\n"):
        cited = [refs[int(n) - 1] for n in re.findall(r"\[(\d+)\]", paragraph)]
        names = {r["subject"] for r in cited}
        if len(subjects) > 1 and names != {
            name for name in subjects if name in paragraph
        }:
            raise ValueError("Misattributed subject")
        web = any(r["source_type"] == "WEB" for r in cited)
        if web != bool(re.search("联网|网页|网络资料", paragraph)):
            raise ValueError("Incorrect web attribution")
    for ref in refs:
        ref.pop("subject")
        ref.pop("aspect")
        if ref["source_type"] == "WEB":
            ref["snippet"] = WEB_PREFIX + ref["snippet"]
    return answer, refs


async def synthesize(client, tasks, rows, fallback, *, deadline, pool=None):
    if fallback["reason"] not in {"OK", "DEGRADED"} or fallback["route"] != "HYBRID":
        return fallback
    if any(
        part.get("reason") == "PARTIAL"
        or "missing_cautions" in part.get("degraded_reasons", [])
        or any(ref["section"].endswith(("禁忌", "毒性")) for ref in part["citations"])
        for _, part in rows
    ):
        return fallback
    budget = min(FUSION_BUDGET_S, deadline - asyncio.get_running_loop().time() - 0.5)
    if budget < 1:
        return fallback
    records = pool.select() if pool else []
    step("fusion", selected=len(records))
    expected = {
        (scope.name, ref["source_type"])
        for (_, scope, _), (_, part) in zip(tasks, rows, strict=True)
        for ref in part["citations"]
    }
    if not records or not expected.issubset(
        {(r["subject"], r["source_type"]) for r in records}
    ):
        return fallback
    sources = [
        {k: row[k] for k in ("subject", "aspect", "source_type", "title", "section")}
        | {"id": i, "text": row["text"][:FUSION_SOURCE_CHARS]}
        for i, row in enumerate(records, 1)
    ]
    payload = {"questions": [q for _, _, q in tasks], "sources": sources}
    try:
        async with asyncio.timeout(budget):
            chat = [
                {"role": "system", "content": SYSTEM + "\n" + POLICY},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ]
            raw = await request_draft(client, chat, max_tokens=FUSION_MAX_TOKENS)
        answer, refs = checked(raw, records)
        step("validate", accepted=True)
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RuntimeError,
        httpx.HTTPError,
        TimeoutError,
    ):
        step("fusion_fallback")
        return dict(
            fallback,
            degraded=True,
            degraded_reasons=[*fallback["degraded_reasons"], "fusion_fallback"],
        )
    reasons = [r for r in fallback["degraded_reasons"] if r != "llm_local_excerpts"]
    return dict(
        fallback,
        answer=answer,
        citations=refs,
        evidence_count=len(records),
        reason="DEGRADED" if reasons else "OK",
        degraded=bool(reasons),
        degraded_reasons=reasons,
    )


def combine(rows, *, comparing=True):
    refs, blocks, missing, reasons = [], [], [], []
    for name, result in rows:
        citations = result.get("citations", [])
        if result.get("refused") or not citations:
            missing.append(name)
            continue
        offset = len(refs)
        text = re.sub(
            r"\[(\d+)\]",
            lambda m, offset=offset: f"[{offset + int(m[1])}]",
            result["answer"],
        )
        subject = result.get("entry") or name.split("·")[0]
        if text.startswith((subject + "的", name + "：")) or (
            subject in text and text.startswith(("《", "图谱中与"))
        ):
            blocks.append(text)
        else:
            blocks.append(name + "｜" + text)
        refs.extend(citations)
        reasons.extend(result.get("degraded_reasons", []))
    if missing:
        blocks.append(
            "、".join(missing)
            + "缺少可核对的资料"
            + ("，暂时无法完整比较。" if comparing else "。")
        )
    partial = bool(missing) or any(part.get("reason") == "PARTIAL" for _, part in rows)
    routes = {r["source_type"] for r in refs}
    route = next(iter(routes)) if len(routes) == 1 else "HYBRID"
    return {
        "answer": "\n\n".join(blocks),
        "citations": refs,
        "refused": not refs,
        "route": route if refs else "REFUSE",
        "evidence_count": len(refs),
        "reason": ("PARTIAL" if refs else "EVIDENCE_NOT_FOUND") if partial else "OK",
        "degraded": bool(reasons or partial),
        "degraded_reasons": list(dict.fromkeys(reasons)),
    }


def _pair_by_field(rows, fallback):
    """Reorder verified graph excerpts and their references together."""
    if fallback["route"] != "KG" or any(
        part.get("refused") or any(
            reason.startswith("web_") for reason in part.get("degraded_reasons", [])
        )
        for _, part in rows
    ):
        return fallback
    columns = []
    for name, part in rows:
        refs = part.get("citations", [])
        fields = {r["section"].rsplit("·", 1)[-1]: r for r in refs}
        if not fields or len(fields) != len(refs) or not fields.keys() <= set(PAIR_FIELDS):
            return fallback
        columns.append((name, fields))
    blocks, citations = [], []
    for field in PAIR_FIELDS:
        if not any(field in fields for _, fields in columns):
            continue
        lines = [field]
        for name, fields in columns:
            ref = fields.get(field)
            if not ref:
                lines.append(f"{name}：暂无可核对的记录")
                continue
            text = ref["snippet"].rstrip("。")
            if field == "基原":
                family = re.match(r"^(?:本品为|为)?([㐀-鿿]{1,10}科)植物", text)
                if family:
                    text = family[1] + "植物"
            citations.append(ref)
            lines.append(f"{name}：{text}[{len(citations)}]")
        blocks.append("\n".join(lines))
    return dict(fallback, answer="\n\n".join(blocks), citations=citations)


async def answer_parts(service, tasks, web_mode, deadline, *, comparing):
    step("multi", tasks=len(tasks), comparing=comparing)
    rows = []
    pool = EvidencePool()
    for label, scope, query in tasks:
        try:
            part = await service.answer_scope(
                scope,
                query,
                web_mode=web_mode,
                extract_only=True,
                pool=pool,
                aspect=label,
                deadline=deadline,
            )
        except (QaTimeout, RagUnavailable, httpx.TimeoutException):
            part = {}
        rows.append((label, dict(part, entry=scope.name)))
    fallback = combine(rows, comparing=comparing)
    if comparing and len(tasks) == 2 and all(
        query == scope.name + PAIR_QUERY for _, scope, query in tasks
    ):
        fallback = _pair_by_field(rows, fallback)
    if service.mode == "course-llm":
        return await synthesize(
            service.llm, tasks, rows, fallback, pool=pool, deadline=deadline
        )
    return fallback
