"""Side-by-side local evidence for explicit lists of herbs."""

import re
from itertools import pairwise

from .conversation import unresolved_subject
from .entities import _hits, build_index, named_scope
from .fields import requested_fields

COMPARE_INTENT = re.compile(r"对比|比较|区别|差异|异同|不同|有何分别|有什么不一样|比一比")
PLURAL = re.compile(
    r"(?P<count>[两二三23])(?:味|个|种)(?:药材|中药|药物|药)?|"
    r"(?P<pair>两者|二者|这俩)|它们|他们|她们|这几味药材?"
)


def implicit_count(text):
    """Required arity for a comparison without named subjects; zero means active set."""
    if not COMPARE_INTENT.search(text) or re.search(r"药典|古籍|古代|现代|《|配伍|相克", text):
        return None
    plural = PLURAL.search(text)
    if plural:
        if plural["count"]:
            return 3 if plural["count"] in ("三", "3") else 2
        return 2 if plural["pair"] else 0
    if re.fullmatch(r"(?:请|帮我|把|再|那|来|做个|进行)*(?:对比|比较|区别|差异|异同|不同|比一比)(?:一下|下|看看|呢)?", text):
        return 0
    return None


PAIR_FIELDS = ("功效", "主治", "性味", "归经", "药用部位", "基原")
PAIR_QUERY = "的" + "、".join(PAIR_FIELDS)


def separate_subjects(question, coordinator):
    """Match explicit clauses such as 人参的功效和甘草的别名."""
    clauses = re.split(r"[，,；;、]|以及|和|与", question)
    if not 2 <= len(clauses) <= 3:
        return []
    index = build_index(coordinator)
    tasks = []
    missing = []
    for clause in clauses:
        hits = _hits(clause, index.herbs.keys() | index.alias_to_entries.keys())
        if not hits and unresolved_subject(clause):
            missing.append(clause)
            continue
        if len(hits) != 1:
            return []
        scope, _ = named_scope(hits[0][1], index, coordinator)
        if not scope or not (
            requested_fields(clause) or re.search("别名|又叫|方剂|药方", clause)
        ):
            return []
        tasks.append((scope.name, scope, clause))
    if missing and tasks:
        return None
    return tasks if len({name for name, _, _ in tasks}) == len(tasks) else []


def comparison(question, coordinator):
    q = re.sub(r"\s+", "", question).strip("。？?")
    if not re.search("和|与|跟|、|及", q) or re.search(
        "配伍|相克|一起|同用|同服|搭配|合用|能否|哪个更|哪种更|《", q
    ):
        return None
    index = build_index(coordinator)
    hits = _hits(q, index.herbs.keys() | index.alias_to_entries.keys())
    # A missing name must not silently turn a comparison into a single-herb answer.
    match = re.fullmatch(
        r"(?:请问|请|帮我|对比|比较|一下)*([\u4e00-\u9fff、]{2,40}?)(?:的|有什么|有哪些|有何|分别|有什么样的)"
        r"(?:性味|归经|功效|别名|主治|区别|不同|差异|异同|药性|作用|毒性|药用部位).*",
        q,
    )
    if match:
        names = re.split("以及|和|与|跟|、|及", match[1])
        if len(names) >= 2 and all(1 <= len(n) <= 10 for n in names):
            missing = [
                n
                for n in names
                if n not in index.herbs and len(index.alias_to_entries.get(n, ())) != 1
            ]
            if missing and len(missing) < len(names):
                return [], "、".join(missing)
    if len(hits) < 2:
        return None
    prefix = q[: hits[0][0]]
    if not re.fullmatch(r"(?:请问|请|帮我|对比|比较|介绍|一下|分别)*", prefix):
        return None
    for (pos, name), (next_pos, _) in pairwise(hits):
        if q[pos + len(name) : next_pos] not in ("和", "与", "跟", "、", "及", "以及"):
            return None
    pos, last = hits[-1]
    tail = q[pos + len(last) :].lstrip("，,")
    if not (
        requested_fields(tail)
        or COMPARE_INTENT.search(prefix + tail)
        or re.search("别名|又叫|古籍|介绍|方剂|药方", prefix + tail)
    ):
        return None
    if len(hits) > 3:
        return [], ""
    scopes = {}
    for _, name in hits:
        scope, _ = named_scope(name, index, coordinator)
        if not scope:
            return [], name
        scopes.setdefault(scope.name, scope)
    if len(scopes) < 2:
        return None
    if not requested_fields(tail) and not re.search("别名|又叫|古籍|方剂|药方", tail):
        tail = PAIR_QUERY if len(scopes) == 2 else "的性味、归经和功效"
    return list(scopes.values()), tail
