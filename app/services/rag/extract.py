"""Select verbatim passages for offline course QA."""
import re

from .generation import MAX_ANSWER_CHARS, MAX_REFS, Draft, Paragraph, Reference, unsafe

TOPICS = (
    ("别名|什么名字|叫什么|异名|又叫|又称|别称|古称", "【释名】|一名|又名|别名|亦名"),
    ("性味|气味", "【气味】|味[甘辛苦酸咸淡]"),
    ("生长|长在哪|产地|分布", "生于|生在|生[山谷川阴河]|【集解】.{0,36}生"),
    ("形态|长什么样", "茎|叶|形如"),
    ("主治|功效|有什么作用", "【主治】|^主"),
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
    return [p.strip() for p in re.findall(r"(?:（[^（）]*）|[^（。！？])+[。！？]?", text)]


def _usable(quote):
    return (2 <= len(quote) <= 180 and not quote.endswith("？")
            and not unsafe(quote) and not re.search(r"\[|\]|https?://", quote))


def _generic_claims(records, decision):
    """按方面轮转、每本书每方面至多一句，避免第一本书占满引用配额。"""
    claims = []
    total = 0
    prepared = []
    for i, row in enumerate(records, 1):
        sentences = [s for s in _sentences(row["text"]) if _usable(s)]
        prepared.append((i, row, sentences))
    for facet, pattern in FACETS:
        for i, row, sentences in prepared:
            quote = next((s for s in sentences if pattern.search(s)), None)
            if not quote:
                continue
            label = "古籍摘录" if row["source_type"] == "VECTOR" else "图谱摘录"
            text = f"{label}《{row['title']}》：{quote}"
            if total + len(text) > MAX_ANSWER_CHARS or len(claims) >= MAX_REFS:
                continue
            if any(ref.id == i and q == quote.strip() for _, ref in claims for q in [ref.quote]):
                continue
            claims.append((text, Reference(id=i, quote=quote)))
            total += len(text)
            if len(claims) >= MAX_REFS:
                return claims
    return claims


def excerpts(question, records, decision):
    pattern = next((p for q, p in TOPICS if re.search(q, question)), None)
    if not pattern and not re.search("记载|原文|介绍|描述|怎么说|区别|对比|异同", question):
        return Draft(paragraphs=[]).model_dump_json()
    if not pattern and "原文" not in question:
        # 泛问: 多方面摘录, 不再用 preferred 只挑性味/别名首句
        claims = _generic_claims(records, decision)
        text = " ".join(t for t, _ in claims)
        if not text or len(text) > MAX_ANSWER_CHARS:
            return Draft(paragraphs=[]).model_dump_json()
        paragraph = Paragraph(text=text, refs=[ref for _, ref in claims])
        return Draft(paragraphs=[paragraph]).model_dump_json()
    preferred = None
    claims = []
    seen = set()
    for i, row in enumerate(records, 1):
        kind = row["source_type"]
        key = row["title"] if decision.books and kind == "VECTOR" else kind
        if key in seen:
            continue
        for part in _sentences(row["text"]):
            quote = part.strip()
            if not _usable(quote):
                continue
            if pattern and not re.search(pattern, quote):
                continue
            label = "古籍摘录" if kind == "VECTOR" else "图谱摘录"
            text = f"{label}《{row['title']}》：{quote}"
            if len(text) <= MAX_ANSWER_CHARS:
                claims.append((text, Reference(id=i, quote=quote)))
                seen.add(key)
            break
        if len(claims) >= MAX_REFS:
            break
    text = " ".join(t for t, _ in claims)
    if not text or len(text) > MAX_ANSWER_CHARS:
        return Draft(paragraphs=[]).model_dump_json()
    paragraph = Paragraph(text=text, refs=[ref for _, ref in claims])
    return Draft(paragraphs=[paragraph]).model_dump_json()
