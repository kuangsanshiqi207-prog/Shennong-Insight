"""Render only validated local citations. Preserve their original order and numbers."""

import re

from ..understanding.aliases import candidates
from ..understanding.fields import ALIAS, FIELDS, OVERVIEW_GROUPS
from ..understanding.traits import observations, subject_name, target_parts, trait_key
from ..validation.citation import MAX_ANSWER_CHARS
from ..validation.safety import unsafe


def format_overview(name, refs):
    """Group verified excerpts, numbering citations in their final reading order."""
    ordered, blocks = [], []
    for heading, keys in OVERVIEW_GROUPS:
        clauses = []
        for key in keys:
            label = FIELDS[key][0]
            for ref in refs:
                if ref["source_type"] != "KG" or not ref["section"].endswith("·" + label):
                    continue
                text = ref["snippet"].strip().rstrip("。")
                if key == "origin":
                    text = text.split("。", 1)[0]
                    # Botanical Latin remains available in the unmodified citation.
                    text = re.sub(r"(?<=[㐀-鿿])[A-Z][^㐀-鿿、。]*?(?=[、或的])", "", text)
                    text = text.replace("本品为", name + "为", 1)
                    if not text.startswith(name):
                        text = f"{name}的基原为{text}"
                elif key == "part":
                    text = ("" if clauses else name + "的") + "药用部位为" + text
                elif key == "contraindications":
                    text = f"图谱记载，{text}"
                else:
                    text = {"nature": "性味为", "meridian": "归经为",
                            "effects": "传统功效包括", "indications": "主治记载为"}[key] + text
                ordered.append(ref)
                clauses.append(f"{text}[{len(ordered)}]")
        if clauses:
            blocks.append(f"{heading}｜" + "；".join(clauses) + "。")
    for ref in refs:
        if ref["source_type"] == "VECTOR":
            ordered.append(ref)
            blocks.append(f"古籍记载｜《{ref['title']}》：{ref['snippet']}[{len(ordered)}]")
    answer = "\n\n".join(blocks)
    if len(ordered) == len(refs) and len(answer) <= MAX_ANSWER_CHARS and not unsafe(answer):
        return answer, ordered
    return None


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
        "贮藏": "贮藏要求为",
        "采收": "采收记载为",
        "炮制": "炮制记载为",
        "鉴别": "鉴别特征为",
        "别名": "别名有",
    }
    if not all(f in verbs for f in fields):
        return None
    clauses = [
        f"{verbs[f]}{r['snippet'].rstrip('。')}[{i}]"
        for i, (f, r) in enumerate(zip(fields, refs, strict=True), 1)
    ]
    return name + "的" + "，".join(clauses) + "。"


def trait_answer(request, refs):
    key = trait_key(request.question)
    if not key or "原文" in request.question or not refs:
        return None
    if any(field != "appearance" for field in request.fields):
        return None
    targets = target_parts(request)
    facts = {}
    sources = []
    for i, ref in enumerate(refs, 1):
        quotes = {}
        for part, value, quote in observations(ref["snippet"], key, targets):
            facts.setdefault((part, value), None)
            quotes[quote] = None
        if quotes:
            label = ref["title"].strip("《》")
            excerpts = "、".join(f"“{q}”" for q in quotes)
            sources.append(f"《{label}》中提到{excerpts}[{i}]。")
    name = subject_name(request)
    if not facts:
        return "现有引文不足以确定所问部位的" + ("颜色。" if key == "color" else "形状。")
    by_part = {}
    for part, value in facts:
        by_part.setdefault(part, []).append(value)
    claims = []
    for part, values in by_part.items():
        subject = name if name.endswith(part) else f"{name}的{part}"
        if claims and key == "color" and not name.endswith(part):
            subject = part
        if len(values) > 1:
            claims.append(f"{subject}有{'、'.join(values)}等不同记载")
            continue
        value = values[0]
        if key == "color":
            claims.append(f"{subject}是{value}")
        elif value.startswith(("如", "似", "形")):
            claims.append(subject + value.replace("形微长如", "略长，形似"))
        else:
            claims.append(f"{subject}呈{value}")
    summary = "，".join(claims) + "。"
    if len(sources) != len(refs):
        return summary
    return summary + "\n\n" + "\n".join(sources)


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
        summary = trait_answer(request, refs)
        if summary:
            text = summary if "[1]" in summary else summary + "\n\n" + (text or answer)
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
