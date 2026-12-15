"""Resolve explicit corrections, ordinals and history before matching new mentions."""

import re

from ..understanding.entities import build_index, first_mention, named_scope
from ..understanding.fields import bare_fields


def ordinal(text):
    match = re.fullmatch(r"第([一二三123])(?:个|味|种|项)(?:药材|药)?", text)
    if not match:
        return None
    return "一二三123".index(match[1]) % 3


def joined(names):
    return "、".join(names[:-1]) + "和" + names[-1] if len(names) > 1 else names[0]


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


def resolve_reference(turn, question, coordinator, pending):
    """None means the requested reference cannot be resolved without guessing."""
    group = turn.memory.previous_group()
    text = question.strip(" ？?。！!")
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

    prior = re.fullmatch(r"(上上|上)(?:一个|一味|个|味)(?:药材|中药|药)?(.*)", text)
    if prior:
        groups = turn.memory.history
        depth = len(prior[1])
        if depth >= len(groups):
            # Photo-recognition contexts carry only the identified herb as
            # scope and no QA history, so “上一味药” has no earlier group:
            # fall back to the recognised (stored) herb itself.
            stored = turn.stored
            if (
                depth == 1
                and stored
                and stored.name
                and (not groups or stored.confidence is not None)
            ):
                return stored.name + (prior[2] or "的介绍")
            return None
        names = groups[depth].names
        # “上一味” when the recognised herb IS the current group would repeat
        # the same subject; that is only acceptable as the recognition fallback.
        return joined(names) + (prior[2] or "的介绍")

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
            if not tail.strip("呢怎么样如何 "):
                return joined(group) + "的介绍"
            return joined(group) + tail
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
    # forms are treated alike for a single stored herb.
    if (
        not group
        and turn.stored
        and turn.stored.name
        and turn.stored.name not in text
        and first_mention(question, build_index(coordinator)) is None
    ):
        replaced, count = re.subn(_PRONOUN, turn.stored.name, text, count=1)
        if count:
            return replaced
    return question
