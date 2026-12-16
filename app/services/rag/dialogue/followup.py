"""Field inheritance for explicit topic switches."""

import re

from ..search.router import BOOKS, source_labels
from ..understanding.fields import FIELDS, field_labels


def more_classics(question, memory, scope):
    if not re.fullmatch(
        r"(?:还有呢|还有吗|还有没有|再来一条|再来几条|再多说一点|还有其他记载吗)[？?。！!]*",
        question,
    ):
        return None
    last = memory.last_turn
    if (
        scope
        and memory.route == "VECTOR"
        and last
        and last.subjects == [scope.name]
        and last.classic_query
        and last.seen_chunks
    ):
        return last.classic_query, tuple(last.seen_chunks)
    return None


def switch_prompt(question, name):
    """Only a bare topic switch can borrow the previous intent."""
    return bool(
        name
        and re.fullmatch(
            rf"(?:那|那么|换成|换到|再看看|再看)?[，,]?{re.escape(name)}(?:呢|怎么样|如何)?[？?。]*",
            re.sub(r"\s+", "", question),
        )
        and re.search(r"^(?:那|换成|换到|再看)|呢[？?。]*$", question.strip())
    )


def followup_fields(q, result, previous_name):
    """Store only allowlisted labels that can be safely reused on a new subject."""
    if (
        result.get("route") not in {"KG", "VECTOR", "HYBRID"}
        or result.get("entry") != previous_name
    ):
        return []
    if result.get("_followup_labels") or switch_prompt(q, previous_name):
        # New turns persist the resolved labels privately in the history.
        labels = result.get("_followup_labels", [])
        allowed = set(HERB.values()) | {"药典"} | {f"《{b}》" for b in BOOKS}
        if labels and all(label in allowed for label in labels):
            return labels
        return []
    if re.search("对比|区别|比较|配伍|同用|一起|相克|不要|不问|除了", q):
        return []
    labels = field_labels(q)
    return source_labels(q) + labels


HERB = {
    "color": "颜色",
    "shape": "形状",
    **{key: label for key, (label, _) in FIELDS.items()},
    "population": "人群禁忌",
    "alias": "别名",
    "formula_list": "相关方剂",
    "habitat": "古籍产地",
    "classic": "古籍记载",
    "compare": "古籍和药典对比",
    "overview": "介绍",
}
