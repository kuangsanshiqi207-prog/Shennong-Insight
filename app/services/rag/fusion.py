"""Synthesize independently retrieved evidence, retaining the validated fallback."""
import asyncio
import json
import re

import httpx

from .generation import SYSTEM, prompt_ids, validate
from .router import Plan

WEB_PREFIX = "联网回答对应片段（模型概述）："
POLICY = """
资料按 subject（药材）、aspect（问题）分组。覆盖每组，避免混淆药材。
按用户关注的问题组织内容，不按检索渠道逐条复制。单味药首段点明药名，后文避免机械重复。
多味药比较时按相同维度分别说明。每段只写一味药并明确写出药名，不能跨药材合并引文。
同一主题的段落相邻。方剂、别名、性状分别成段，避免将互不相关的字段堆在一句话里。
KG 为图谱，VECTOR 为古籍，WEB 仅为联网检索概述。正文明确区分古籍记载和联网补充，
不得将网页概述作为网页原文或药典条文。不同来源有分歧时分别说明，不擅自裁决。
方剂只介绍已列出的名称，不推断配伍或治疗建议。"""


def collect(tasks, rows):
    records = []
    for (label, scope, _), (_, result) in zip(tasks, rows):
        for ref in result.get("citations", []):
            text = ref["snippet"].removeprefix(WEB_PREFIX).strip()
            if not text:
                continue
            row = dict(ref, text=text, subject=scope.name, aspect=label)
            del row["snippet"]
            if row not in records:
                records.append(row)
    return records


def group(row):
    return row["subject"], row["aspect"], row["source_type"]


def checked(raw, records):
    answer, refs = validate(raw, records, Plan("HYBRID"))
    if set(map(group, refs)) != set(map(group, records)):
        raise ValueError("Incomplete subject or source coverage")
    subjects = {r["subject"] for r in refs}
    for paragraph in answer.split("\n\n"):
        cited = [refs[int(n)-1] for n in re.findall(r"\[(\d+)\]", paragraph)]
        names = {r["subject"] for r in cited}
        if len(subjects) > 1 and names != {name for name in subjects if name in paragraph}:
            raise ValueError("Misattributed subject")
        if any(r["source_type"] == "WEB" for r in cited) and not re.search("联网|网页|网络资料", paragraph):
            raise ValueError("Unlabelled web summary")
    for ref in refs:
        ref.pop("subject")
        ref.pop("aspect")
        if ref["source_type"] == "WEB":
            ref["snippet"] = WEB_PREFIX + ref["snippet"]
    return answer, refs


async def synthesize(client, tasks, rows, fallback, *, deadline):
    if fallback["reason"] != "OK" or fallback["route"] != "HYBRID":
        return fallback
    if any(part.get("reason") == "PARTIAL" or "missing_cautions" in part.get("degraded_reasons", [])
           or any(ref["section"].endswith(("禁忌", "毒性")) for ref in part["citations"])
           for _, part in rows):
        return fallback
    budget = min(10, deadline - asyncio.get_running_loop().time() - 0.5)
    if budget < 1:
        return fallback
    records = collect(tasks, rows)
    selected = prompt_ids(records)
    if {group(records[i-1]) for i in selected} != set(map(group, records)):
        return fallback
    sources = [{k: row[k] for k in ("subject", "aspect", "source_type", "title", "section")}
               | dict(id=i, text=row["text"][:300])
               for i, row in enumerate(records, 1) if i in selected]
    payload = dict(questions=[q for _, _, q in tasks], sources=sources)
    try:
        async with asyncio.timeout(budget):
            raw = await client.chat([dict(role="system", content=SYSTEM + POLICY),
                                     dict(role="user", content=json.dumps(payload, ensure_ascii=False))],
                                    temperature=0, max_tokens=1300, disable_thinking=True)
        answer, refs = checked(raw, records)
    except (ValueError, TypeError, KeyError, IndexError, RuntimeError, httpx.HTTPError, TimeoutError):
        return dict(fallback, degraded=True, degraded_reasons=[*fallback["degraded_reasons"], "fusion_fallback"])
    reasons = [r for r in fallback["degraded_reasons"] if r != "llm_local_excerpts"]
    return dict(fallback, answer=answer, citations=refs, evidence_count=len(records),
                degraded=bool(reasons), degraded_reasons=reasons)
