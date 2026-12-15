"""Source-backed explanations independent of the active herb."""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def glossary():
    data = json.loads(
        (Path(__file__).resolve().parents[4] / "ops/data/terms.json").read_text("utf-8")
    )
    names = {}
    for item in data["terms"]:
        for name in [item["term"], *item["aliases"]]:
            if name in names or item["source"] not in data["sources"]:
                raise ValueError(f"Invalid glossary entry: {name}")
            names[name] = item
    return data["sources"], names


PREFIX = re.compile(
    r"^(?:请问|请|帮我|我想知道|我想了解|简单|详细|能否|可以|科普一下|科普|"
    r"介绍一下|介绍|解释一下|解释|讲讲|说说|什么叫做|什么叫|什么是|如何理解|"
    r"中医药学|中药学|中医药|中医|中药|里的|中的|所谓的|所谓|的)"
)
SUFFIX = re.compile(
    r"(?:分别|各自|到底|具体|指的|的|是指什么|是啥意思|是什么意思|指什么|是什么|"
    r"什么意思|啥意思|是啥|怎么理解|怎么解释|有何区别|有什么区别|区别|区别是什么|"
    r"含义|定义|概念|解释|名词解释|这两个术语|这个术语|吗|啊|呀)$"
)


def lookup(question, *, selected=False):
    sources, names = glossary()
    q = re.sub(
        r"[\s，,。？?！!、：“”‘’「」/]+", "", unicodedata.normalize("NFKC", question)
    )
    if re.fullmatch(
        r"(?:为什么|为何)有些中药(?:放在一起|一起用|合用|一起吃)(?:会有副作用|会产生不好的影响|会有不良反应)",
        q,
    ):
        return lookup("配伍禁忌")
    original = q
    while match := SUFFIX.search(q):
        q = q[: match.start()]
    while q not in names and (match := PREFIX.match(q)):
        q = q[match.end() :]
    # Short field requests still refer to the selected herb.
    if (
        selected
        and original == q
        and q in {"归经", "性味", "炮制", "配伍", "配伍禁忌", "方剂"}
    ):
        return None
    if q == "四气五味":
        q = "四气和五味"
    items = []
    while q:
        key = max((k for k in names if q.startswith(k)), key=len, default=None)
        if not key:
            return None
        item = names[key]
        if item not in items:
            items.append(item)
        q = q[len(key) :]
        if q.startswith(("和", "与", "及", "跟")) and len(q) > 1:
            q = q[1:]
    if not items or len(items) > 5:
        return None

    citations = []
    sentences = []
    for item in items:
        src = item["source"]
        term = item["term"]
        summary = item["definition"]
        citations.append(
            dict(
                source_type="TERM",
                doc_id=f"term:{term}",
                **sources[src],
                snippet=f"资料概述（{term}）：{summary}",
            )
        )
        sentences.append(
            f"“{term}”{summary if summary.startswith('指') else '：' + summary}[{len(citations)}]"
        )
    if {i["term"] for i in items} == {"十八反", "十九畏"}:
        answer = (
            "十八反和十九畏都是中药传统配伍禁忌的归纳，提醒人们哪些药物不宜合用。"
            "十八反以乌头、甘草、藜芦为线索分成三组，例如甘草与甘遂。[1] "
            "十九畏则按药物之间的关系成对记述，例如丁香与郁金、人参与五灵脂。[2]"
        )
        citations.sort(key=lambda c: c["doc_id"] != "term:十八反")
    else:
        answer = " ".join(sentences)
    if any(i["category"] == "配伍禁忌" for i in items):
        answer += " 具体用药请由医师或药师核对，不要据此自行配药。"
    return {
        "route": "CONCEPT",
        "answer": answer,
        "citations": citations,
        "refused": False,
        "reason": "OK",
        "evidence_count": len(citations),
    }
