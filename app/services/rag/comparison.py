"""Side-by-side local evidence for explicit lists of herbs."""
import re

from .entities import build_index, _hits, named_scope
from .intent import requested_fields
from .conversation import unresolved_subject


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
        if not scope or not (requested_fields(clause) or re.search("别名|又叫|方剂|药方", clause)):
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
        r"(?:性味|归经|功效|别名|主治|区别|不同|差异|异同|药性|作用|毒性|药用部位).*", q)
    if match:
        names = re.split("以及|和|与|跟|、|及", match[1])
        if len(names) >= 2 and all(1 <= len(n) <= 10 for n in names):
            missing = [n for n in names if n not in index.herbs and len(index.alias_to_entries.get(n, ())) != 1]
            if missing and len(missing) < len(names):
                return [], "、".join(missing)
    if len(hits) < 2:
        return None
    prefix = q[:hits[0][0]]
    if not re.fullmatch(r"(?:请问|请|帮我|对比|比较|介绍|一下|分别)*", prefix):
        return None
    for (pos, name), (next_pos, _) in zip(hits, hits[1:]):
        if q[pos+len(name):next_pos] not in ("和", "与", "跟", "、", "及", "以及"):
            return None
    pos, last = hits[-1]
    tail = q[pos+len(last):].lstrip("，,")
    if not (requested_fields(tail) or re.search("区别|差异|异同|不同|对比|比较|别名|又叫|古籍|介绍|方剂|药方", prefix + tail)):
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
        tail = "的性味、归经和功效"
    return list(scopes.values()), tail


def combine(rows, *, comparing=True):
    refs, blocks, missing, reasons = [], [], [], []
    for name, result in rows:
        citations = result.get("citations", [])
        if result.get("refused") or not citations:
            missing.append(name)
            continue
        offset = len(refs)
        text = re.sub(r"\[(\d+)\]", lambda m: f"[{offset + int(m[1])}]", result["answer"])
        blocks.append(text if not comparing and text.startswith(name + "：") else name + "｜" + text)
        refs.extend(citations)
        reasons.extend(result.get("degraded_reasons", []))
    if missing:
        blocks.append("、".join(missing) + "缺少可核对的资料" + ("，暂时无法完整比较。" if comparing else "。"))
    routes = {r["source_type"] for r in refs}
    route = next(iter(routes)) if len(routes) == 1 else "HYBRID"
    return dict(answer="\n\n".join(blocks), citations=refs, refused=not refs,
                route=route if refs else "REFUSE", evidence_count=len(refs),
                reason=("PARTIAL" if refs else "EVIDENCE_NOT_FOUND") if missing else "OK",
                degraded=bool(reasons or missing), degraded_reasons=list(dict.fromkeys(reasons)))
