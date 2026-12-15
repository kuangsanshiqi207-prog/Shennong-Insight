"""Select verbatim passages for offline course QA."""

import re

from app.core.config.rag import QUOTE_MAX_CHARS, QUOTE_MIN_CHARS

from ..evidence.classics import PATTERNS
from ..validation.citation import (
    MAX_ANSWER_CHARS,
    MAX_REFS,
    Draft,
    Paragraph,
    Reference,
    whole_single_field,
)
from ..validation.safety import unsafe

TOPICS = (
    ("别名|什么名字|叫什么|异名|又叫|又称|别称|古称", "【释名】|一名|又名|别名|亦名"),
    ("性味|气味", "【气味】|味[甘辛苦酸咸淡]"),
    ("生长|长在哪|产地|分布", "生于|生在|生[山谷川阴河]|【集解】.{0,36}生"),
    ("形态|长什么样", "茎|叶|形如"),
    ("主治|功效|有什么作用", "【主治】|^主"),
    (
        "性状|鉴别|辨别|辨认|分辨",
        "本品|横切面|表面|断面|质硬|气微|味甜|木栓层|韧皮部"
        "|形如|状如|茎叶|叶似|叶如|根如|花如|叶形|茎赤|蔓延生|春生.*苗",
    ),
)

# 泛问（“怎么记载/介绍一下”）时按方面各取一句，避免只答性味。
FACETS = (
    ("别名", re.compile(r"一名|又名|亦名|别名|【释名】")),
    ("性味", re.compile(r"【气味】|^味[甘辛苦酸咸淡]")),
    ("功效主治", re.compile(r"【主治】|^主[^，。]{2,30}(?:，|。|$)")),
    ("产地生长", re.compile(r"生于|生在|生[山谷川阴河]|生河西|生山|生川谷")),
    ("形态", re.compile(r"茎赤|叶似|形如|蔓延生|其茎|其叶")),
    ("采收", re.compile(r"采根|采叶|采花|曝干|二月|八月.*采|采挖|采时")),
)


def _sentences(text):
    return [
        p.strip() for p in re.findall(r"(?:（[^（）]*）|[^（。！？])+[。！？]?", text)
    ]


def _usable(quote):
    return (
        QUOTE_MIN_CHARS <= len(quote) <= QUOTE_MAX_CHARS
        and not quote.endswith("？")
        and not unsafe(quote)
        and not re.search(r"\[|\]|https?://", quote)
    )


def _generic_claims(records, decision):
    """按方面轮转、每本书每方面至多一句，避免第一本书占满引用配额。"""
    claims = []
    total = 0
    prepared = []
    for i, row in enumerate(records, 1):
        sentences = [s for s in _sentences(row["text"]) if _usable(s)]
        prepared.append((i, row, sentences))
    seen_quotes = set()
    facet_title_done = set()
    for facet, pattern in FACETS:
        for i, row, sentences in prepared:
            if (facet, row["title"]) in facet_title_done:
                continue
            quote = next((s for s in sentences if pattern.search(s)), None)
            if not quote or quote.strip() in seen_quotes:
                continue
            facet_title_done.add((facet, row["title"]))
            seen_quotes.add(quote.strip())
            label = "古籍摘录" if row["source_type"] == "VECTOR" else "图谱摘录"
            text = f"{label}《{row['title']}》：{quote}"
            if total + len(text) > MAX_ANSWER_CHARS or len(claims) >= MAX_REFS:
                continue
            if any(
                ref.id == i and q == quote.strip()
                for _, ref in claims
                for q in [ref.quote]
            ):
                continue
            claims.append((text, Reference(id=i, quote=quote)))
            total += len(text)
            if len(claims) >= MAX_REFS:
                break
    if getattr(decision, "route", "") in ("HYBRID", "VECTOR", "KG"):
        # 通用兜底：保证除首选通道外、可用记录里存在的另一类通道至少有一条摘录，
        # 避免 HYBRID 只飘古籍引用被判 Incomplete evidence，也避免单类问题漏图谱。
        claimed_ids = {ref.id for _, ref in claims}
        claimed_kinds = {records[ref.id - 1]["source_type"] for _, ref in claims}
        seen_q = {ref.quote.strip() for _, ref in claims}
        for i, row, sentences in prepared:
            if row["source_type"] in claimed_kinds or i in claimed_ids or not sentences:
                continue
            quote = sentences[0]
            if quote.strip() in seen_q:
                continue
            seen_q.add(quote.strip())
            label = "古籍摘录" if row["source_type"] == "VECTOR" else "图谱摘录"
            text = f"{label}《{row['title']}》：{quote}"
            if total + len(text) > MAX_ANSWER_CHARS or len(claims) >= MAX_REFS:
                continue
            claims.append((text, Reference(id=i, quote=quote)))
            total += len(text)
            claimed_ids.add(i)
            claimed_kinds.add(row["source_type"])
        # 总览/泛问兜底补齐：方面模式对图谱短字段（性味“甘，平”等）匹配不到时，
        # 逐条补入各记录首句（去重、守字数），避免只剩采收一句撑起整篇介绍。
        if len(claims) < 6:
            seen_q2 = {ref.quote.strip() for _, ref in claims}
            seen_ids2 = {ref.id for _, ref in claims}
            for i, row, sentences in prepared:
                if len(claims) >= 6:
                    break
                if i in seen_ids2 or not sentences:
                    continue
                quote = sentences[0]
                if quote.strip() in seen_q2:
                    continue
                label = "古籍摘录" if row["source_type"] == "VECTOR" else "图谱摘录"
                text = f"{label}《{row['title']}》：{quote}"
                if total + len(text) > MAX_ANSWER_CHARS:
                    continue
                claims.append((text, Reference(id=i, quote=quote)))
                total += len(text)
                seen_q2.add(quote.strip())
                seen_ids2.add(i)
    return claims


def structured_excerpts(request, records):
    """Keep graph fields separate and quote only topic-matching historical passages."""
    question, decision = request.question, request.decision
    fields = ("功效", "主治", "性味", "归经", "禁忌", "毒性")
    graph = [(i, r) for i, r in enumerate(records, 1) if r["source_type"] == "KG"]
    if (
        not graph
        or decision.formulas
        or any(r["section"].endswith("方剂条目") for _, r in graph)
    ):
        return None
    ordered = {label: index for index, label in enumerate(fields)}
    graph.sort(key=lambda pair: ordered.get(pair[1]["section"].split("·")[-1], 9))
    parts = []
    seen = set()
    for i, row in graph:
        field = row["section"].split("·")[-1]
        quote = row["text"].strip()
        if len(parts) >= (4 if decision.route == "HYBRID" else 6):
            break
        if (
            field in seen
            or not (_usable(quote) or whole_single_field(row, quote))
            or field == "毒性"
            and quote == "无毒"
        ):
            continue
        seen.add(field)
        parts.append(
            Paragraph(text=f"{field}：{quote}", refs=[Reference(id=i, quote=quote)])
        )
    if decision.route == "HYBRID":
        topics = (
            [PATTERNS[k] for k in request.focus]
            or [p for q, p in TOPICS if re.search(q, question)]
            or [r"【主治】|^主[^，。]{2,16}，|【气味】"]
        )
        for i, row in enumerate(records, 1):
            if row["source_type"] != "VECTOR" or row["title"] in seen:
                continue
            quote = next(
                (
                    s
                    for s in _sentences(row["text"])
                    if _usable(s) and any(re.search(p, s) for p in topics)
                ),
                None,
            )
            if quote:
                seen.add(row["title"])
                parts.append(
                    Paragraph(
                        text=f"《{row['title']}》记载：“{quote}”",
                        refs=[Reference(id=i, quote=quote)],
                    )
                )
                if len(parts) >= 6:
                    break
    return Draft(paragraphs=parts).model_dump_json() if parts else None


def _claims_draft(claims):
    # Bind markers before rendering instead of estimating positions from punctuation.
    return Draft(
        paragraphs=[Paragraph(text=text, refs=[ref]) for text, ref in claims]
    ).model_dump_json()


def excerpts(request, records):
    question, decision = request.question, request.decision
    grounded = structured_excerpts(request, records)
    if grounded:
        return grounded
    focus = request.focus
    pattern = "|".join(PATTERNS[k].pattern for k in focus) or next(
        (p for q, p in TOPICS if re.search(q, question)), None
    )
    if not pattern and "原文" not in question:
        return _claims_draft(_generic_claims(records, decision))
    claims = []
    total_len = 0
    seen = set()
    seen_quotes = set()
    for i, row in enumerate(records, 1):
        kind = row["source_type"]
        key = row["title"] if decision.books and kind == "VECTOR" else kind
        if focus and kind == "VECTOR":
            key = (
                row["title"],
                tuple(k for k in focus if PATTERNS[k].search(row["text"])),
            )
            if "contraindications" in focus:
                key += (bool(PATTERNS["pair"].search(row["text"])),)
        if key in seen:
            continue
        for part in _sentences(row["text"]):
            quote = part.strip()
            if not _usable(quote):
                continue
            if quote in seen_quotes:
                continue
            if pattern and not re.search(pattern, quote):
                continue
            seen_quotes.add(quote)
            label = "古籍摘录" if kind == "VECTOR" else "图谱摘录"
            text = f"{label}《{row['title']}》：{quote}"
            if total_len + len(text) + (1 if claims else 0) <= MAX_ANSWER_CHARS:
                claims.append((text, Reference(id=i, quote=quote)))
                seen.add(key)
                total_len += len(text) + 1
            break
        if len(claims) >= MAX_REFS:
            break
    if not claims and not pattern:
        claims = _generic_claims(records, decision)
    elif getattr(decision, "route", "") == "HYBRID":
        kinds = {records[ref.id - 1]["source_type"] for _, ref in claims}
        if kinds != {"KG", "VECTOR"}:
            have = {(ref.id, ref.quote) for _, ref in claims}
            cur = sum(len(t) + 1 for t, _ in claims)
            for t, ref in _generic_claims(records, decision):
                if (ref.id, ref.quote) in have:
                    continue
                if cur + len(t) + 1 > MAX_ANSWER_CHARS:
                    continue
                claims.append((t, ref))
                have.add((ref.id, ref.quote))
                cur += len(t) + 1
    return _claims_draft(claims)
