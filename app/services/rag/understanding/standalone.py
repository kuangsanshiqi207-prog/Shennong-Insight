"""Handle questions that do not enter a single-herb retrieval plan."""

import asyncio

from ..generation.fusion import answer_parts
from ..generation.responses import refusal
from ..search.planner import tasks_for
from ..search.router import compatibility_request
from ..search.terms import lookup
from ..search.web_search import supplement, supplement_traits, topic_for
from .aliases import alias_lookup
from .comparison import comparison, separate_subjects
from .conversation import (
    general_reply,
    needs_evidence,
    unresolved_subject,
)
from .describe import (
    MORE,
    RISK,
    WARNING,
    features,
    identify,
)


async def standalone(
    service,
    question,
    explicit,
    candidates,
    *,
    selected,
    web_mode,
    deadline,
    previous,
    alias_question=None,
):
    # A documented alias such as 黄花地丁 must not become a "yellow flower" observation.
    if explicit and not candidates:
        alias = alias_lookup(
            alias_question or question, explicit, service.coordinator, service.mode
        )
        if alias:
            return alias
    group = (
        comparison(question, service.coordinator)
        if explicit and not candidates
        else None
    )
    if group:
        scopes, tail = group
        if not scopes:
            result = refusal("REFUSE", "CLARIFY")
            result["answer"] = (
                f"暂时无法唯一确认“{tail}”，请核对药名或换用标准名后再比较。"
                if tail
                else "请每次选择两到三味药材进行对比。"
            )
            return result
        tasks = [
            task
            for item in scopes
            for task in tasks_for(item, item.name + tail, comparing=True)
        ]
        result = await answer_parts(service, tasks, web_mode, deadline, comparing=True)
        return dict(
            result,
            matches=[item.name for item in scopes],
            _comparison_tail=tail,
            _subjects={item.name: item.herb_id for item in scopes},
        )
    concept = lookup(question, selected=selected)
    if (
        explicit
        and not candidates
        and not concept
        and not compatibility_request(question)
    ):
        tasks = separate_subjects(question, service.coordinator)
        if tasks is None:
            result = refusal("REFUSE", "CLARIFY")
            result["answer"] = (
                "有一项查询的药材名未能确认，请分别写明每味药材和想了解的内容。"
            )
            return result
        if tasks:
            result = await answer_parts(
                service, tasks, web_mode, deadline, comparing=False
            )
            return dict(
                result,
                matches=[label for label, _, _ in tasks],
                _subjects={item.name: item.herb_id for _, item, _ in tasks},
            )
    if web_mode != "off" and service.mode == "course-llm" and not candidates:
        topic = topic_for(question, explicit, concept)
        if topic and (not concept or web_mode == "on"):
            return await supplement(topic, concept, deadline=deadline)
    if concept:
        return concept
    observations = None
    if previous.route == "TEXT_ID":
        if RISK.search(question):
            return dict(refusal("REFUSE", "MEDICAL_ADVICE"), answer=WARNING)
        if any(features(question)) or MORE.search(question):
            observations = previous.observations
    identified = await asyncio.to_thread(
        identify, question, observations, service.coordinator
    )
    if identified:
        if (
            service.mode == "course-llm"
            and web_mode != "off"
            and not candidates
            and identified["reason"] in ("SOURCE_UNAVAILABLE", "NEED_MORE_TRAITS")
            and identified["observations"]["dry"]
            and not MORE.search(question)
        ):
            return await supplement_traits(identified, service.coordinator)
        return identified
    if not explicit and not candidates and unresolved_subject(question):
        result = refusal("REFUSE", "CLARIFY")
        result["answer"] = (
            "没能确认你问的是哪味药材，请核对药名或在药材列表中重新选择。"
        )
        return result
    if explicit or candidates or needs_evidence(question):
        return None
    result = await general_reply(
        question, None if service.mode == "local" else service.llm
    )
    if result == "DOMAIN":
        return None
    if result == "SAFETY":
        return refusal("REFUSE", "MEDICAL_ADVICE")
    if result == "CLARIFY":
        return refusal("REFUSE", "SCOPE_REQUIRED")
    return result
