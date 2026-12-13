"""First-stage intent rules. Callers supply verified identity and entry names."""

import re
from dataclasses import dataclass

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


def plan(question: str, scope: Scope) -> Plan:
    q = question.strip()
    if not 1 <= len(q) <= 200:
        raise ValueError("Question must contain 1–200 characters")
    if re.search(
        r"诊断|剂量|用量|疗程|几[克钱天次]|多少[克钱天]|开方|开个?药方|配个?药方|开一?副|(?:推荐|适合我|我该用|我能用|帮我配|给我配|怎么配).{0,12}(?:药方|方剂|方子|成药)|怎么[吃服用]|能不能吃|处方|配药",
        q,
    ):
        return Plan("REFUSE", reason="MEDICAL_ADVICE")
    if re.search(r"配伍禁忌|相克|一起[用吃服]|同服", q):
        return Plan("REFUSE", reason="TABOO_RULES_UNAVAILABLE")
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
    else:
        route = "KG" if scope.herb_id else "VECTOR"
    if (
        route in ("KG", "HYBRID")
        and not scope.herb_id
        or route in ("VECTOR", "HYBRID")
        and not scope.entries
    ):
        return Plan("REFUSE", reason="MAPPING_REQUIRED")
    return Plan(route, books, formulas)
