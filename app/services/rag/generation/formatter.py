"""Render only validated local citations. Preserve their original order and numbers."""

import re

from ..understanding.aliases import candidates
from ..understanding.fields import ALIAS, FIELDS
from ..validation.citation import MAX_ANSWER_CHARS
from ..validation.safety import unsafe


def _aliases(name, refs):
    sentences = []
    for i, ref in enumerate(refs, 1):
        names = dict.fromkeys(
            n
            for n, _ in candidates({"text": ref["snippet"]})
            if n != name and n in ref["snippet"]
        )
        if not names or ref["source_type"] != "VECTOR":
            return None
        title = ref["title"].strip("《》")
        sentences.append(f"《{title}》中，{name}的别名有{'、'.join(names)}。[{i}]")
    return "\n".join(sentences)


def _graph(name, refs):
    fields = [r["section"].rsplit("·", 1)[-1] for r in refs]
    if not all(r["source_type"] == "KG" and "·" in r["section"] for r in refs):
        return None
    if set(fields) == {"方剂条目"}:
        items = "、".join(f"{r['title']}[{i}]" for i, r in enumerate(refs, 1))
        return f"图谱中与{name}相关的方剂有{items}。"
    if any(f in {"禁忌", "毒性", "配伍禁忌", "方剂条目"} for f in fields):
        return None
    verbs = {
        "功效": "传统功效包括",
        "主治": "主治记载为",
        "性味": "性味为",
        "归经": "归经为",
        "基原": "基原为",
        "药用部位": "药用部位是",
        "拉丁名": "拉丁名是",
        "别名": "别名有",
    }
    if not all(f in verbs for f in fields):
        return None
    clauses = [
        f"{verbs[f]}{r['snippet'].rstrip('。')}[{i}]"
        for i, (f, r) in enumerate(zip(fields, refs, strict=True), 1)
    ]
    return name + "的" + "，".join(clauses) + "。"


def _classics(name, refs):
    if not all(ref["source_type"] == "VECTOR" for ref in refs):
        return None
    passages = []
    for i, ref in enumerate(refs, 1):
        title = ref["title"].strip("《》")
        passages.append(f"《{title}》载“{ref['snippet']}”[{i}]")
    return (
        f"关于{name}，可以查到以下记载。\n\n" + "\n".join(passages)
        if len(passages) > 1
        else passages[0]
    )


def render_local(request, answer, refs):
    if not refs or request.decision.compat or "原文" in request.question:
        return answer
    name = request.scope.name
    text = None
    if ALIAS.search(request.question) and not request.fields:
        text = _aliases(name, refs)
    if not text:
        text = _graph(name, refs) or _classics(name, refs)
    if (
        request.decision.route == "VECTOR"
        and len(request.fields) == 1
        and request.fields[0] in {"contraindications", "toxicity"}
    ):
        topic = {"pair": "配伍禁忌", "population": "人群禁忌"}.get(
            request.focus[0] if request.focus else "", FIELDS[request.fields[0]][0]
        )
        quotes = "；".join(
            f"《{r['title']}》载“{r['snippet']}”[{i}]" for i, r in enumerate(refs, 1)
        )
        text = f"关于{name}的{topic}，{quotes}。\n\n以上为古籍记载，不能据此判断实际用药安全。"
    if not text or len(text) > MAX_ANSWER_CHARS or unsafe(text):
        return answer
    marks = re.findall(r"\[(\d+)\]", text)
    if marks != [str(i) for i in range(1, len(refs) + 1)]:
        return answer
    return text
