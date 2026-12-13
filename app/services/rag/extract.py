"""Select verbatim passages for offline course QA."""
import re

from .generation import Draft, Paragraph, Reference, unsafe

TOPICS = (
    ("别名|什么名字|叫什么|异名|又叫|又称|别称|古称", "【释名】|一名|又名|别名|亦名"),
    ("性味|气味", "【气味】|味[甘辛苦酸咸淡]"),
    ("生长|长在哪|产地|分布", "生于|生在|生[山谷川阴河]|【集解】.{0,36}生"),
    ("形态|长什么样", "茎|叶|形如"),
    ("主治|功效|有什么作用", "【主治】|^主"),
)


def excerpts(question, records, decision):
    pattern = next((p for q, p in TOPICS if re.search(q, question)), None)
    if not pattern and not re.search("记载|原文|介绍|描述|怎么说|区别|对比|异同", question):
        return Draft(paragraphs=[]).model_dump_json()
    if not pattern and "原文" not in question:
        preferred = re.compile("【释名】|【气味】|^味[甘辛苦酸咸淡]|一名")
    else:
        preferred = None
    claims = []
    seen = set()
    ranked = list(enumerate(records, 1))
    if preferred:
        ranked.sort(key=lambda pair: not preferred.search(pair[1]["text"]))
    for i, row in ranked:
        kind = row["source_type"]
        key = row["title"] if decision.books and kind == "VECTOR" else kind
        if key in seen:
            continue
        for part in re.findall(r"(?:（[^（）]*）|[^（。！？])+[。！？]?", row["text"]):
            quote = part.strip()
            if preferred and preferred.search(row["text"]) and not preferred.search(quote):
                continue
            if quote.endswith("？"):
                continue
            if pattern and not re.search(pattern, quote):
                continue
            if not 2 <= len(quote) <= 180 or unsafe(quote) or re.search(r"\[|\]|https?://", quote):
                continue
            label = "古籍摘录" if kind == "VECTOR" else "图谱摘录"
            text = f"{label}《{row['title']}》：{quote}"
            if len(text) <= 450:
                claims.append((text, Reference(id=i, quote=quote)))
                seen.add(key)
            break
        if len(claims) == 7:
            break
    text = " ".join(t for t, _ in claims)
    if not text or len(text) > 450:
        return Draft(paragraphs=[]).model_dump_json()
    paragraph = Paragraph(text=text, refs=[ref for _, ref in claims])
    return Draft(paragraphs=[paragraph]).model_dump_json()
