"""Resolve explicit corrections, ordinals and history before matching new mentions."""

import re

from ..understanding.entities import build_index, first_mention, named_scope
from ..understanding.comparison import implicit_count
from ..understanding.fields import bare_fields, field_labels


def ordinal(text):
    match = re.fullmatch(r"第([一二三123])(?:个|味|种|项)(?:药材|药)?", text)
    if not match:
        return None
    return "一二三123".index(match[1]) % 3


def joined(names):
    return "、".join(names[:-1]) + "和" + names[-1] if len(names) > 1 else names[0]


def _with_tail(names, tail):
    """Attach a follow-up tail (“是什么”/“的性味呢”) to resolved herb name(s)."""
    tail = (tail or "").strip()
    bare = tail[1:] if tail.startswith("的") else tail
    labels = bare_fields(bare)
    if labels:
        return joined(names) + "的" + "、".join(labels)
    if not bare or re.fullmatch(r"(?:是)?(?:什么|啥|呢|呀|啊|吗|怎么样|如何)+", bare):
        return joined(names) + "的介绍"
    return joined(names) + tail


def resume_topic(memory, text):
    """Restore a remembered subject set and its own fields, never generated text."""
    match = re.fullmatch(
        r"(?:回到|继续聊|接着说|再说说)(?:之前的|刚才的)?(.+?)(?:的话题|的问题|那一题)?", text
    )
    if not match:
        return text
    target = match[1]
    for index, group in enumerate(memory.history):
        if not (
            (target in {"上一个话题", "上一话题"} and index == 1)
            or (target in {"对比", "比较"} and group.kind == "compare")
            or target == joined(group.names)
        ):
            continue
        tail = group.comparison_tail
        if not tail and group.fields:
            tail = "的" + "、".join(group.fields)
        return _with_tail(group.names, tail)
    if target in {"上一个话题", "上一话题", "对比", "比较"}:
        return None
    return text


def _recent_subjects(groups, stored, entry, count):
    """Select distinct recent subjects, preserving mention order within and across turns."""
    blocks = []
    seen = set()
    current = (stored.name if stored and stored.name else "") or (entry or "").strip()
    if current and not groups:
        return [current]
    for group in groups:
        names = [n for n in group.names if n not in seen]
        if len(seen) + len(names) > count:
            break  # An ambiguous subset of a previous comparison needs clarification.
        blocks.append(names)
        seen.update(names)
        if len(seen) == count:
            break
    if len(seen) < count and current and current not in seen:
        blocks.insert(0, [current])
    return [name for block in reversed(blocks) for name in block]


def _implicit_comparison(turn, text, entry, count):
    memory = turn.memory
    active = memory.previous_group()
    count = count or len(active) or 2
    if len(active) > count:
        return None
    names = active if len(active) == count else _recent_subjects(
        memory.history, turn.stored, entry, count
    )
    if len(names) != count:
        return None
    labels = field_labels(text)
    if not labels and not re.search(r"全面|综合|整体|各方面|方剂|药方", text):
        recent = memory.history[:count]
        if (len(recent) == count and all(len(g.names) == 1 for g in recent)
                and {g.names[0] for g in recent} == set(names)
                and all(g.fields == recent[0].fields for g in recent)):
            labels = recent[0].fields
    if labels:
        return joined(names) + "的" + "、".join(labels)
    tail = re.sub(
        r"^(?:它们|他们|她们|这两味药材|这两味药|这两种药|这几味药|这两味|这两种|这几味|两者|二者|这俩|这些)(?:的)?",
        "",
        text,
    )
    return joined(names) + tail


_META_RECALL = re.compile(
    r"(?:我|咱们)?(?:刚才|上次|前面|之前|刚刚|上一轮|上一次|刚才的)?(?:我)?"
    r"问(?:了|的是|的|过|在)?(?:是)?"
    r"(?:什么|哪味|哪种|哪个|哪一味|哪|是)?(?:药材|中药|药|东西)?(?:呢|呀|啊|吗)?"
)


def meta_recall_names(turn):
    """“我问了什么药材”只问上文药名，不应展开成完整介绍。"""
    text = (turn.question or "").strip(" ？?。！!")
    if not _META_RECALL.fullmatch(text):
        return None
    group = turn.memory.previous_group()
    names = group or (turn.memory.history[0].names if turn.memory.history else [])
    if not names and turn.stored and turn.stored.name:
        names = [turn.stored.name]
    # [] = matched the meta pattern but nothing has been asked yet;
    # None = not a meta-recall question at all.
    return list(names) if names else []


def correction(turn, old, target, group, coordinator):
    index = build_index(coordinator)
    target, _, requested = target.partition("的")
    labels = bare_fields(requested)
    if requested and not labels:
        return None
    scope, choices = named_scope(target, index, coordinator)
    if not scope:
        return target if choices and not group and not requested else None
    if group:
        slot = group.index(old) if old in group else ordinal(old)
        if slot is None or slot >= len(group) or scope.name in group:
            return None
        tail = turn.memory.last_turn.comparison_tail
        if not tail:
            return None
        names = list(group)
        names[slot] = scope.name
        return joined(names) + ("的" + "、".join(labels) if labels else tail)
    if labels:
        return scope.name + "的" + "、".join(labels)
    if turn.stored and turn.stored.name:
        query, _ = turn.memory.inherit(turn.stored.name, scope.name)
        if query:
            return query
    return scope.name


def resolve_reference(turn, question, coordinator, pending, entry=None):
    """None means the requested reference cannot be resolved without guessing."""
    group = turn.memory.previous_group()
    text = question.strip(" ？?。！!")
    resumed = resume_topic(turn.memory, text)
    if resumed != text:
        return resumed
    change = re.fullmatch(
        r"(?:我说的)?不是(.+?)[，,]?\s*(?:而是|我是说|我说的是|是)(.+)", text
    )
    if change:
        return correction(turn, *change.groups(), group, coordinator)
    if text in {"不是那个", "不是这个", "不是它", "不是这味药"}:
        return None

    # Meta recall is short-circuited in pipeline._dispatch (name only);
    # if it ever reaches here, return the bare name(s), never an intro rewrite.
    meta_names = meta_recall_names(turn)
    if meta_names:
        return joined(meta_names)

    count = implicit_count(text)
    if count is not None and first_mention(text, build_index(coordinator)) is None:
        return _implicit_comparison(turn, text, entry, count)

    # “上一味/上一轮/之前两味/前两味/上次问的两味…”：历史组指代。
    # history 最近在前。区分“上一味药”和“上一轮”，保留对比组及照片指代。
    prior = re.fullmatch(
        r"(?:那么|那)?"
        r"(上上|上一轮|上一次|之前|前面|此前|刚才|刚刚|上次|上|前)"
        r"(?:问的|问了的|的那|的|那)?"
        r"(一味|一个|两味|二味|几味|两|二|个|味)?"
        r"(?:药材|中药|药材|中药|药)?"
        r"(.*)",
        text,
    )
    # Require a quantifier (or round marker 上一轮/上一次) or an explicit
    # field/question tail, so ordinary words starting with 上/前
    # (上火, 前列腺…) never match. Bare 前/上 without a quantifier is not
    # a history reference.
    _tail = prior[3] if prior else ""
    _is_prior = bool(prior) and (
        prior[2]
        or prior[1] in {"上一轮", "上一次", "上上"}
        or (
            prior[1] in {"之前", "前面", "此前", "刚才", "刚刚", "上次", "上"}
            and (
                bare_fields((_tail or "").lstrip("的"))
                or re.match(
                    r"(?:的)?(?:是)?(?:什么|啥|呢|吗|怎么样|如何|性味|功效|归经|主治|区别|介绍|别名|禁忌|毒性)",
                    _tail or "",
                )
            )
        )
    )
    if _is_prior:
        groups = turn.memory.history
        marker, quant, tail = prior[1], prior[2] or "", prior[3] or ""
        if groups:
            wanted_multi = quant in {"两味", "二味", "两", "二", "几味"}
            if marker == "上上":
                # “上上一味”越过最近两组，取第三组（与旧 depth 语义一致）。
                names = groups[2].names if len(groups) > 2 else []
            elif wanted_multi:
                multi = next((g.names for g in groups if len(g.names) > 1), None)
                names = multi if multi else _recent_subjects(groups, turn.stored, entry, 2)
            elif quant:
                if marker in {"上", "前"} and len(groups) == 1 and len(groups[0].names) == 1:
                    names = []  # No distinct previous herb. Check photo context below.
                else:
                    names = groups[1].names if len(groups) > 1 else groups[0].names
            else:
                names = groups[0].names
            if names:
                return _with_tail(names, tail)
        stored = turn.stored
        if stored and stored.name and (not groups or stored.confidence is not None):
            return _with_tail([stored.name], tail)
        # 拍照识别进来的药名（entry）：context_id 丢失/过期时，历史回指仍回落到识别药名，
        # 与裸字段追问（功效与主治）依赖 entry 的行为对齐。
        if entry and entry.strip():
            return _with_tail([entry.strip()], tail)
        return None

    slot = re.fullmatch(r"(第[一二三123](?:个|味|种|项)(?:药材|药)?)(.*)", text)
    if slot and (group or pending):
        names = pending.candidates if pending else group
        pos = ordinal(slot[1])
        if pos >= len(names):
            return None
        return names[pos] + (slot[2] or "的介绍")

    if slot and (not slot[2] or bare_fields(slot[2].removeprefix("的"))):
        return None
    _PRONOUN = (
        r"(?:它们|他们|她们|它|他|她|这味药材|这味药|那味药材|那味药|这味|那味|"
        r"这种药|那种药|这个药|那个药|这个|那个|此药|该药)"
    )
    if group:
        # Plural/bare follow-ups about the whole group: “它们的性味呢”,
        # “它们有什么区别？”, “那它们呢”, “介绍一下它们”.
        if re.fullmatch(
            r"(?:那么|那)?(?:它们|他们|她们|这两味药材|这两味药|这两种药|这几味药|两者|二者)(?:呢|怎么样|如何)?",
            text,
        ):
            return joined(group) + "的介绍"
        plural = re.match(
            r"^(?:那么|那)?(?:它们|他们|她们|这两味药材|这两味药|这两种药|这几味药|两者|二者)(.*)$",
            text,
        )
        if plural:
            tail = plural[1]
            labels = bare_fields(tail.removeprefix("的"))
            if labels:
                return joined(group) + "的" + "、".join(labels)
            if not tail.strip("呢怎么样如何 ") or re.fullmatch(
                r"(?:是)?(?:什么|啥|哪个|哪味|哪种)(?:药材|中药|药)?(?:呢|呀|啊|吗)?",
                tail.strip(" ？?。！!"),
            ):
                return joined(group) + "的介绍"
            return _with_tail(group, tail)
        mid = re.search(r"(?:它们|他们|她们)", text)
        if mid and first_mention(question, build_index(coordinator)) is None:
            return text[: mid.start()] + joined(group) + text[mid.end() :]
        tail = re.sub(
            r"^(?:它们|他们|她们|这两味药材|这两味药|这两种药|这几味药|两者|二者)(?:的)?",
            "",
            text,
        )
        labels = bare_fields(tail)
        if labels:
            return joined(group) + "的" + "、".join(labels)
    # Pronoun follow-ups that name no herb (“那它呢”, “它的禁忌呢”,
    # “介绍一下它”, “看看他”, “古籍怎么记载它”): bind the first pronoun
    # to the stored herb (e.g. the photo-recognised one) instead of letting
    # the turn fall through to the general-chat path. Singular and plural
    # forms are treated alike for a single stored herb. When the stored
    # handle is gone (context_id lost/expired), fall back to the recognised
    # entry name, mirroring the history-reference branch above.
    if not group and first_mention(question, build_index(coordinator)) is None:
        pronoun_target = None
        if turn.stored and turn.stored.name and turn.stored.name not in text:
            pronoun_target = turn.stored.name
        elif entry and entry.strip() and entry.strip() not in text:
            pronoun_target = entry.strip()
        if pronoun_target:
            replaced, count = re.subn(_PRONOUN, pronoun_target, text, count=1)
            if count:
                return replaced
    return question
