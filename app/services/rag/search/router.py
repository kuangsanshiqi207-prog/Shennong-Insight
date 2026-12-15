"""First-stage intent rules. Callers supply verified identity and entry names."""

import re

from app.core.config import MAX_QUESTION_CHARS
from app.services.context.scope import Scope

from ..contracts import Plan
from ..validation.safety import medical_request

BOOKS = (
    "神农本草经",
    "本草经集注",
    "食疗本草",
    "本草图经",
    "汤液本草",
    "本草纲目",
    "本草征要",
)


PAIR_SEPARATOR = re.compile(r"以及|和|与|跟|(?<!白)及|、|，|；|;|,")


_COMPAT_WORDS = re.compile(
    r"不能|不宜|不应|不可|不要|有何|是否|能否|配伍禁忌|配伍|禁忌|相克|相反|同服|同用|一起[用吃服]|能不能|可以一起|可以吗|能一起|会不会|吗|是什么|有哪些|有吗|有什么"
)


def _clean_candidate(part):
    part = part.strip(" ？?。！")
    part = re.sub(r"^(请问|想问|请教)", "", part)
    # 在第一个配伍/疑问词处截断，保留词前的药名（如“郁金能一起用吗”→“郁金”）
    match = _COMPAT_WORDS.search(part)
    if match:
        part = part[: match.start()]
    part = part.strip(" ？?。！")
    if part.endswith("的") and len(part) > 1:
        part = part[:-1]
    return part


# An interrogative is an empty relation slot, never a second drug name.
_OPEN_OBJECT = re.compile(
    r"(?:什么|啥|哪些|哪种|哪几种|哪几味|哪味|哪类|哪一些|何种|何物|谁)"
    r"(?:其他|别的)?(?:中草药|中药材|中药|药物|药材|药品|草药|药|食物|食品|东西|食材)?"
)
_FOOD = re.compile(r"食物|食材|食品|饮食|忌口")


def compatibility_scope(question, scope):
    """从问题中解析药材名（当前药在前，其余候选按出现顺序）。"""
    text = re.sub(r"\s+", "", question)
    open_object = False
    for book in re.findall(r"《[^》]*》", text):
        text = text.replace(book, "")
    names = [scope.name] if scope.name else []
    for part in PAIR_SEPARATOR.split(text):
        candidate = _clean_candidate(part)
        if _OPEN_OBJECT.fullmatch(candidate):
            open_object = True
            continue
        if scope.name and scope.name in candidate:
            continue
        if (
            candidate not in names
            and 2 <= len(candidate) <= 8
            and re.fullmatch(r"[\u4e00-\u9fff]+", candidate)
        ):
            names.append(candidate)
    if len(names) > 1:
        return "pair", tuple(names)
    if _FOOD.search(text):
        return "food", tuple(names)
    if open_object or _OPEN_OBJECT.search(text):
        return "single", tuple(names)
    together = re.search(r"一起[用吃服]|同服|同用|能不能一起|可以一起", text)
    return ("pair" if together else "single"), tuple(names)


def compatibility_request(q):
    return bool(
        re.search(
            r"配伍禁忌|配伍|相克|相反|同服|一起[用吃服]|能不能一起|可以一起|同用|饮食禁忌|忌口",
            q,
        )
    )


CLASSIC_SOURCE = re.compile("古籍|古人|古代|历代|古书|原文|古称")
MODERN_SOURCE = re.compile("药典|现代|图谱")


def source_labels(question):
    """Only known titles and source types may be inherited or added to a rewrite."""
    labels = [f"《{book}》" for book in BOOKS if book in question]
    if not labels and CLASSIC_SOURCE.search(question):
        labels.append("古籍记载")
    if MODERN_SOURCE.search(question):
        labels.append("药典")
    return labels


def plan(question: str, scope: Scope) -> Plan:
    q = question.strip()
    if not 1 <= len(q) <= MAX_QUESTION_CHARS:
        raise ValueError(f"Question must contain 1–{MAX_QUESTION_CHARS} characters")
    if medical_request(q):
        return Plan("REFUSE", reason="MEDICAL_ADVICE")
    books = tuple(b for b in BOOKS if b in q)
    if any(b not in BOOKS and "药典" not in b for b in re.findall("《([^》]+)》", q)):
        return Plan("REFUSE", reason="SOURCE_UNAVAILABLE")
    classic = bool(books or CLASSIC_SOURCE.search(q))
    if compatibility_request(q):
        kind, targets = compatibility_scope(q, scope)
        if not scope.name.strip():
            return Plan("REFUSE", reason="SCOPE_REQUIRED")
        if not (classic and "配伍禁忌" in q and kind == "single"):
            if not scope.herb_id:
                return Plan(
                    "REFUSE", reason="MAPPING_REQUIRED", compat=kind, targets=targets
                )
            return Plan("KG", compat=kind, targets=targets)
    if not scope.name.strip():
        return Plan("REFUSE", reason="SCOPE_REQUIRED")
    formulas = bool(
        re.search("方剂|成药|药方|方子|方药|方剂名|哪些方|什么方|哪几方", q)
    )
    modern = formulas or bool(MODERN_SOURCE.search(q))
    if classic and modern:
        route = "HYBRID"
    elif classic:
        route = "VECTOR"
    elif modern:
        route = "KG"
    elif re.search("别名|异名|又叫|又称|出处", q):
        route = "VECTOR" if scope.entries else "KG"
    elif (
        scope.herb_id
        and scope.entries
        and (
            re.search("综合介绍|全面介绍|详细介绍|概述", q)
            or (re.search("功效|主治|作用", q) and re.search("注意|禁忌|毒性", q))
        )
    ):
        route = "HYBRID"
    else:
        route = "KG" if scope.herb_id else "VECTOR"
    # Keep a mixed request intact so coverage can report the missing source.
    if route == "HYBRID" and (scope.herb_id or scope.entries):
        return Plan(route, books, formulas)
    if route in ("KG", "HYBRID") and not scope.herb_id:
        return Plan("REFUSE", reason="MAPPING_REQUIRED")
    if route in ("VECTOR", "HYBRID") and not scope.entries:
        return Plan("REFUSE", reason="ENTRY_REQUIRED")
    return Plan(route, books, formulas)
