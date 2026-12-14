"""First-stage intent rules. Callers supply verified identity and entry names."""

import re
from dataclasses import dataclass

from app.core.config import MAX_QUESTION_CHARS
from app.services.context.scope import Scope

BOOKS = (
    "神农本草经",
    "本草经集注",
    "食疗本草",
    "本草图经",
    "汤液本草",
    "本草纲目",
    "本草征要",
)


@dataclass(frozen=True)
class Plan:
    route: str
    books: tuple[str, ...] = ()
    formulas: bool = False
    reason: str = ""
    # 配伍意图: "" 非配伍 | "single" 单味药禁忌标签 | "pair" 两味药组合校验
    compat: str = ""


def plan(question: str, scope: Scope) -> Plan:
    q = question.strip()
    if not 1 <= len(q) <= MAX_QUESTION_CHARS:
        raise ValueError(f"Question must contain 1–{MAX_QUESTION_CHARS} characters")
    if re.search(
        r"诊断|剂量|用量|疗程|几[克钱天次]|多少[克钱天]|开方|开个?药方|配个?药方|开一?副|(?:推荐|适合我|我该用|我能用|帮我配|给我配|怎么配).{0,12}(?:药方|方剂|方子|成药)|怎么[吃服用]|能不能吃|处方|配药",
        q,
    ):
        return Plan("REFUSE", reason="MEDICAL_ADVICE")
    if re.search(r"配伍禁忌|配伍|相克|相反|同服|一起[用吃服]|能不能一起|可以一起|同用", q):
        if not scope.name.strip():
            return Plan("REFUSE", reason="SCOPE_REQUIRED")
        if not scope.herb_id:
            return Plan("REFUSE", reason="MAPPING_REQUIRED")
        pair_hint = bool(re.search(r"(?:和|与|跟|及)", q))
        together = bool(re.search(r"一起[用吃服]|同服|同用|能不能一起|可以一起", q))
        return Plan("KG", compat="pair" if pair_hint or together else "single")
    if not scope.name.strip():
        return Plan("REFUSE", reason="SCOPE_REQUIRED")
    # Mask longer titles before checking substrings.
    books = tuple(b for b in BOOKS if b in q)
    if any(b not in BOOKS and "药典" not in b for b in re.findall("《([^》]+)》", q)):
        return Plan("REFUSE", reason="SOURCE_UNAVAILABLE")
    classic = bool(books or re.search("古籍|古人|古代|历代|古书|原文|古称", q))
    formulas = bool(
        re.search("方剂|成药|药方|方子|方药|方剂名|哪些方|什么方|哪几方", q)
    )
    modern = formulas or bool(re.search("药典|现代|图谱", q))
    if classic and modern:
        route = "HYBRID"
    elif classic:
        route = "VECTOR"
    elif modern:
        route = "KG"
    elif re.search("别名|异名|又叫|又称|出处", q):
        route = "VECTOR" if scope.entries else "KG"
    elif scope.herb_id and scope.entries and (
        re.search("综合介绍|全面介绍|详细介绍|概述", q)
        or (re.search("功效|主治|作用", q) and re.search("注意|禁忌|毒性", q))
    ):
        route = "HYBRID"
    else:
        route = "KG" if scope.herb_id else "VECTOR"
    # 现代图谱缺 herb_id -> MAPPING_REQUIRED（需确认药材对应关系）；
    # 纯古籍缺篇名条目 -> ENTRY_REQUIRED，不向用户索要药用部位。
    if route in ("KG", "HYBRID") and not scope.herb_id:
        return Plan("REFUSE", reason="MAPPING_REQUIRED")
    if route in ("VECTOR", "HYBRID") and not scope.entries:
        return Plan("REFUSE", reason="ENTRY_REQUIRED")
    return Plan(route, books, formulas)
