"""Single entry point for validation, dialogue resolution, answering and persistence."""

import asyncio
import re
from dataclasses import replace

import httpx

from app.core.config import MAX_QUESTION_CHARS
from app.core.exceptions import InvalidParam, QaTimeout

from .dialogue.followup import more_classics, switch_prompt
from .dialogue.resolver import joined, meta_recall_names, resolve_reference
from .dialogue.state import Turn
from .evidence.records import _kg_formula_records, citations_of
from .generation.annotation import annotate, citation_spans
from .generation.fusion import answer_parts
from .generation.responses import refusal
from .observability.trace import step, trace_turn
from .search.collection import search_collection
from .search.planner import tasks_for
from .search.router import compatibility_request
from .search.symptoms import NOTICE, symptom_answer, symptom_terms
from .understanding.conversation import local_reply, needs_evidence, topic_scope
from .understanding.entities import resolve_turn_scope
from .understanding.fields import herb_overview, normalize_fields
from .understanding.intent import infer_labels
from .understanding.standalone import standalone
from .understanding.traits import trait_key
from .validation.safety import restricted, urgent_symptoms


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
    # Enforce the user's source choice before any query rewriting or splitting.
    if re.search(r"仅限本地|仅查本地|只查本地|不(?:要|用|允许)?(?:联网|上网)", question):
        web_mode = "off"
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
                if turn.contexts is not None:
                    spans = citation_spans(
                        getattr(service.coordinator, "retriever", None), result.get("citations") or []
                    )
                    if any(spans):
                        result["_classic_refs"] = spans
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


def _formula_followup(question, last, coordinator):
    match = re.fullmatch(
        r"(?:请|帮我)?(?:介绍|讲讲|说说|解释)?(?:一下)?第([一二两三四五六七八九十]|[0-9]{1,3})"
        r"(?:味|个|种|项|首|款)?(?:方剂|药方|方子|成药)(?:的)?"
        r"(?:是什么|叫什么|介绍|功效|功能主治|主治)?[呢吗？?。！!]*",
        re.sub(r"\s+", "", question),
    )
    if not match:
        return None
    number = match[1].replace("两", "二")
    index = int(number) if number.isdigit() else "一二三四五六七八九十".index(number) + 1
    lookup = getattr(getattr(coordinator, "kg", None), "get_formula", None)
    # Follow displayed citation order, never a newly ranked graph query.
    ids = last.formula_ids if last else []
    if ids is None:  # Older session snapshots only stored general citation IDs.
        ids = [key for key in last.cited_ids if lookup and lookup(key)]
    if not 1 <= index <= len(ids):
        result = refusal("REFUSE", "CLARIFY")
        result["answer"] = (
            f"上次列出了 {len(ids)} 个方剂，请重新指定序号或方剂名。"
            if ids else "没有找到可对应的方剂列表，请告诉我方剂名。"
        )
        return result
    row = lookup(ids[index - 1]) if lookup else None
    records = _kg_formula_records(row) if row else []
    if not records:
        return refusal("KG", "EVIDENCE_NOT_FOUND")
    record = records[0]
    # Leave the herb scope and original list active for another ordinal.
    return {
        "route": "KG", "refused": False, "reason": "OK", "evidence_count": 1,
        "answer": f"第{number}个方剂是{record['title']}。\n\n功能主治：{record['text']}[1]",
        "citations": citations_of(records),
    }


async def _dispatch(service, turn, entry, web_mode, deadline):
    question = turn.question
    pending, turn.pending = turn.pending, None
    coordinator = service.coordinator
    if urgent_symptoms(question):
        return dict(
            refusal("REFUSE", "MEDICAL_ADVICE"),
            answer="如果这些症状正在发生，请立即拨打当地急救电话（中国大陆 120），不要等待查方结果。",
        )
    # An exact local catalogue lookup cannot create a prescription or call the LLM.
    terms = symptom_terms(question)
    if terms:
        result = await asyncio.to_thread(symptom_answer, getattr(coordinator, "kg", None), terms)
        if result is not None:
            step("symptom_catalogue", terms=len(terms))
            return result
    if restricted(question):
        return refusal("REFUSE", "MEDICAL_ADVICE")
    annotation = await annotate(service, question, turn.memory.classic_refs)
    if annotation is not None:
        return annotation
    if not pending:
        detail = _formula_followup(question, turn.memory.last_turn, coordinator)
        if detail:
            if turn.memory.last_turn and turn.memory.last_turn.intent == "symptom_catalogue" and not detail["refused"]:
                detail["answer"] += "\n\n" + NOTICE
            return detail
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
    topic = topic_scope(question) if not selected else "context"
    independent = topic == "definition"
    step("topic", collection=topic == "collection", group=topic in {"group", "group_filter"},
         definition=independent)
    if topic in {"collection", "group_filter"} and not compatibility_request(question):
        group = tuple(turn.memory.previous_group()) if topic == "group_filter" else None
        collection = await search_collection(service, question, group)
        if collection is not None:
            return collection
    if not selected and coordinator is not None:
        resolved = resolve_reference(turn, question, coordinator, pending, entry)
        if resolved != question:
            topic = "context"
            independent = False
        question = resolved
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
        selected=not independent and bool(entry or turn.stored),
        topic=topic,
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
    if not turn.labels and not herb_overview(query, scope.name) and (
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

    if trait_key(query):
        # Preserve the requested plant across turns even when the graph maps
        # it to a differently named medicinal part. Keep the ID for other fields.
        repo = getattr(getattr(coordinator, "kg", None), "_repo", None)
        plants = getattr(repo, "plant_index", {}) or {}
        plant = max(
            (n for n in scope.entries if n in plants and n in query),
            key=len, default="",
        )
        if plant and scope.name not in query:
            scope = replace(scope, name=plant)
    turn.scope = scope
    tasks = tasks_for(scope, query)
    step("tasks", count=len(tasks), inherited=not named, labels=len(turn.labels))
    if len(tasks) > 1:
        return await answer_parts(service, tasks, web_mode, deadline, comparing=False)
    turn.classic_query = query
    return await service.answer_scope(
        scope, query, web_mode=web_mode, deadline=deadline
    )
