"""Single entry point for validation, dialogue resolution, answering and persistence."""

import asyncio
from dataclasses import replace

import httpx

from app.core.config import MAX_QUESTION_CHARS
from app.core.exceptions import InvalidParam, QaTimeout

from .dialogue.followup import more_classics, switch_prompt
from .dialogue.resolver import joined, meta_recall_names, resolve_reference
from .dialogue.state import Turn
from .generation.fusion import answer_parts
from .generation.responses import refusal
from .observability.trace import step, trace_turn
from .search.planner import tasks_for
from .understanding.conversation import local_reply, needs_evidence
from .understanding.entities import resolve_turn_scope
from .understanding.fields import normalize_fields
from .understanding.intent import infer_labels
from .understanding.standalone import standalone
from .validation.safety import restricted


async def run_turn(service, context_id, question, entry, web_mode):
    if (
        web_mode not in ("off", "auto", "on")
        or not question.strip()
        or len(question) > MAX_QUESTION_CHARS
    ):
        raise InvalidParam()
    if context_id is not None and not context_id.strip():
        raise InvalidParam()
    turn = Turn(service.contexts, context_id, question.strip())
    with trace_turn():
        try:
            async with asyncio.timeout(service.timeout) as timer:
                await turn.load(service.coordinator)
                step(
                    "context",
                    restored=bool(context_id),
                    pending=bool(turn.pending),
                    groups=len(turn.memory.history),
                )
                result = await _dispatch(service, turn, entry, web_mode, timer.when())
                result = await turn.finish(result)
                step(
                    "finish",
                    route=result["route"],
                    citations=len(result.get("citations", [])),
                    refused=bool(result.get("refused")),
                    partial=result.get("reason") == "PARTIAL",
                    degraded=bool(result.get("degraded")),
                    saved=bool(turn.context_id),
                )
                return result
        except (TimeoutError, httpx.TimeoutException) as exc:
            step("timeout")
            raise QaTimeout() from exc


async def _dispatch(service, turn, entry, web_mode, deadline):
    question = turn.question
    pending, turn.pending = turn.pending, None
    coordinator = service.coordinator
    if restricted(question):
        return refusal("REFUSE", "MEDICAL_ADVICE")
    chat = local_reply(question)
    if chat:
        if pending and chat["route"] == "CHAT" and pending.ttl > 1:
            turn.pending = replace(pending, ttl=pending.ttl - 1)
        return chat
    # Meta recall (“我问了什么药材”): name only, never an intro retrieval.
    meta_names = meta_recall_names(turn)
    if meta_names is not None and not pending:
        answer = (
            joined(meta_names) + "。"
            if meta_names
            else "这次对话里还没有问过药材。"
        )
        return {
            "route": "CHAT",
            "answer": answer,
            "citations": [],
            "evidence_count": 0,
            "refused": False,
            "reason": "OK",
        }
    continuation = more_classics(question, turn.memory, turn.stored)
    if continuation and not pending:
        query, excluded = continuation
        step("continue", excluded=len(excluded))
        turn.scope = turn.stored
        turn.resolved_question = turn.classic_query = query
        turn.exclude_chunks = excluded
        result = await service.answer_scope(turn.scope, query, exclude_chunks=excluded)
        if result.get("reason") == "EVIDENCE_NOT_FOUND":
            result["answer"] = "在上次查询的范围内，暂时没有找到更多可核对的古籍片段。"
        return result
    selected = None
    if pending and coordinator is not None:
        selected = pending.select(question)
        if selected == "":
            turn.pending = pending
            return pending.prompt()
        if selected:
            question = pending.resume(selected, coordinator)
    question = normalize_fields(question)
    if not selected and coordinator is not None:
        question = resolve_reference(turn, question, coordinator, pending, entry)
        if not question:
            result = refusal("REFUSE", "CLARIFY")
            result["answer"] = (
                "我没能确定你指的是哪味药材，请再说一下药名和想了解的内容。"
            )
            return result
    if question != turn.question:
        if len(question) > MAX_QUESTION_CHARS:
            raise InvalidParam()
        if restricted(question):
            return refusal("REFUSE", "MEDICAL_ADVICE")
        turn.resolved_question = question

    scope, candidates = None, []
    if coordinator is not None:
        if selected:
            scope, candidates = resolve_turn_scope("", coordinator, entry_hint=selected)
            if not scope:
                return refusal("REFUSE", "SCOPE_REQUIRED")
        else:
            scope, candidates = resolve_turn_scope(question, coordinator)
    named = scope is not None
    step(
        "resolve",
        named=named,
        choices=len(candidates),
        resumed=bool(selected),
        rewritten=bool(turn.resolved_question),
    )
    # Restored questions pass through the same safety and domain checks as fresh input.
    direct = await standalone(
        service,
        question,
        scope,
        candidates,
        selected=bool(entry or turn.stored),
        web_mode=web_mode,
        deadline=deadline,
        previous=turn.memory,
        alias_question=pending.question
        if selected and pending.kind == "alias"
        else None,
    )
    if direct is not None:
        if direct.get("entry") and named:
            turn.scope = scope
        else:
            direct["entry"] = None
        if (
            pending
            and not selected
            and direct["route"] == "CONCEPT"
            and pending.ttl > 1
        ):
            turn.pending = replace(pending, ttl=pending.ttl - 1)
        return direct
    if candidates:
        return turn.clarify("alias", candidates)
    if not scope:
        names = turn.memory.previous_group()
        if len(names) > 1 and needs_evidence(question):
            return turn.clarify("referent", names)
        scope = turn.stored
        if entry and coordinator is not None:
            scope, candidates = resolve_turn_scope(
                "", coordinator, fallback=scope, entry_hint=entry
            )
            if candidates:
                return turn.clarify("alias", candidates)
    if not scope or not (scope.name or "").strip():
        return refusal("REFUSE", "SCOPE_REQUIRED")

    query = question
    if (
        not selected
        and turn.stored
        and turn.stored.name
        and scope.name != turn.stored.name
        and switch_prompt(question, scope.name)
    ):
        expanded, labels = turn.memory.inherit(turn.stored.name, scope.name)
        if expanded and len(expanded) <= MAX_QUESTION_CHARS:
            query, turn.labels = expanded, labels
    if not turn.labels and (
        named or question.startswith(("它", "他", "她", "这味", "该药", "此药"))
    ):
        retriever = getattr(coordinator, "retriever", None)
        labels = await infer_labels(
            question,
            scope.name,
            service.llm if service.mode == "course-llm" else None,
            getattr(retriever, "vector", None),
        )
        if labels == ["safety"]:
            return refusal("REFUSE", "MEDICAL_ADVICE")
        if labels:
            query = scope.name + "的" + "、".join(labels)
            turn.labels = labels

    turn.scope = scope
    tasks = tasks_for(scope, query)
    step("tasks", count=len(tasks), inherited=not named, labels=len(turn.labels))
    if len(tasks) > 1:
        return await answer_parts(service, tasks, web_mode, deadline, comparing=False)
    turn.classic_query = query
    return await service.answer_scope(
        scope, query, web_mode=web_mode, deadline=deadline
    )
