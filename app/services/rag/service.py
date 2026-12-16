"""Question answering with a session-scoped context store supplied by the caller."""

import asyncio

import httpx

from app.core.config import settings
from app.core.config.rag import RAG_TIMEOUT_BUFFER_S
from app.core.exceptions import QaTimeout, RagUnavailable
from app.integration.llm import LLMClient
from app.services.context.store import ContextStore

from .contracts import Plan, QueryPlan, RagService
from .evidence.conflicts import flag_differences
from .evidence.pool import EvidencePool
from .evidence.records import missing_books
from .generation.fusion import synthesize
from .generation.local import answer_local
from .generation.responses import refusal
from .observability.trace import step
from .pipeline import run_turn
from .search.coverage import (
    mark_partial,
    evidence_gaps,
    remaining_web_fields,
    review_open_answer,
)
from .search.planner import prepare
from .search.router import CLASSIC_SOURCE
from .search.web_search import STATUS, herb_topic, supplement
from .understanding.describe import graph_appearance
from .generation.formatter import render_local
from .evidence.classics import focus_keys
from .validation.safety import restricted


def default_timeout():
    """服务层总超时：显式配置优先，否则检索预算 + LLM 预算 + 缓冲。"""
    if settings.rag_timeout_s > 0:
        return settings.rag_timeout_s
    return settings.rag_retrieval_timeout_s + settings.llm_timeout_s + RAG_TIMEOUT_BUFFER_S


class GroundedRagService(RagService):
    def __init__(
        self,
        contexts: ContextStore,
        coordinator,
        llm=None,
        *,
        timeout=None,
        mode="strict",
        diagnostic=None,
    ):
        self.diagnostic = diagnostic
        self.mode = mode
        self.contexts = contexts
        self.coordinator = coordinator
        self.llm = llm if llm is not None else LLMClient()
        self.timeout = default_timeout() if timeout is None else timeout

    async def ask(
        self,
        context_id: str | None = None,
        question: str = "",
        entry: str | None = None,
        *,
        web_mode="off",
    ) -> dict:
        return await run_turn(self, context_id, question, entry, web_mode)

    async def answer_scope(
        self,
        scope,
        question,
        *,
        extract_only=False,
        web_mode="off",
        exclude_chunks=(),
        pool=None,
        aspect=None,
        deadline=None,
    ):
        if restricted(question):
            return refusal("REFUSE", "MEDICAL_ADVICE")
        if deadline is None:
            deadline = asyncio.get_running_loop().time() + self.timeout
        request = await prepare(self.coordinator, question, scope, exclude_chunks)
        step(
            "plan",
            route=request.decision.route,
            fields=len(request.fields),
            books=len(request.decision.books),
        )
        batch = EvidencePool()
        result = await self._answer_request(
            request, extract_only, web_mode, batch, aspect or scope.name, deadline
        )
        if not result.get("refused"):
            batch.supplements(
                request.scope.name,
                aspect or scope.name,
                question,
                result.get("citations", []),
            )
            if "nature" in request.fields and not request.decision.compat:
                result = flag_differences(request.scope.name, batch.records, result)
            if pool is not None:
                pool.records.extend(batch.records)
            elif (
                not extract_only
                and not request.overview
                and self.mode == "course-llm"
                and result["route"] == "HYBRID"
                and any(row["source_type"] == "WEB" for row in batch.records)
                and "llm_local_excerpts" in result.get("degraded_reasons", [])
            ):
                tasks = [(request.scope.name, request.scope, question)]
                return await synthesize(
                    self.llm,
                    tasks,
                    [(request.scope.name, result)],
                    result,
                    pool=batch,
                    deadline=deadline,
                )
        return result

    async def _answer_request(
        self, request, extract_only, web_mode, batch, aspect, deadline
    ):
        question, scope, decision = request.question, request.scope, request.decision
        online = (
            self.mode == "course-llm"
            and web_mode != "off"
            and not request.exclude_chunks
            and self.coordinator is not None
            and not getattr(self.coordinator, "preview", False)
        )
        if decision.route == "REFUSE":
            result = refusal("REFUSE", decision.reason)
        elif request.appearance_only:
            result = graph_appearance(self.coordinator, scope.name)
            if result:
                result["answer"] = render_local(request, result["answer"], result["citations"])
            if not result:
                # 图谱无性状字段时回退古籍形态记载（叶如/茎赤/形如等原文）。
                retriever = getattr(self.coordinator, "retriever", None)
                if retriever is not None and scope.entries:
                    classic_request = QueryPlan(
                        question,
                        scope,
                        Plan("VECTOR", decision.books, decision.formulas),
                        request.fields,
                        request.exclude_chunks,
                        request.card,
                        request.card_error,
                        focus_keys(question, request.fields),
                    )
                    try:
                        result = await answer_local(
                            self,
                            classic_request,
                            extract_only,
                            batch,
                            aspect,
                            online,
                        )
                    except (QaTimeout, RagUnavailable, httpx.TimeoutException):
                        result = None
                if not result or result.get("refused"):
                    result = refusal("REFUSE", "EVIDENCE_NOT_FOUND")
                    result["answer"] = (
                        "本地图谱缺少可核对的药材性状资料，古籍中也未检索到"
                        "明确的形态记载。"
                    )
        elif not scope.herb_id and getattr(self.coordinator, "retriever", None) is None:
            result = refusal("REFUSE", "EVIDENCE_NOT_FOUND")
        else:
            try:
                result = await answer_local(
                    self, request, extract_only, batch, aspect, online
                )
            except (QaTimeout, RagUnavailable, httpx.TimeoutException):
                if not online or not herb_topic(request, self.coordinator):
                    raise
                step("local_unavailable")
                result = refusal(decision.route, "EVIDENCE_NOT_FOUND")
        if decision.compat and not result.get("refused"):
            return result
        citations = result.get("citations", [])
        gaps, uncovered = evidence_gaps(request, citations)
        missing = missing_books(citations, decision)
        step("coverage", gaps=len(gaps), books=len(missing))
        if online and not extract_only and not uncovered and not result.get("refused"):
            verdict = await review_open_answer(request, result, self.llm, deadline)
            if verdict is not None:
                step("relevance", accepted=verdict)
                uncovered = not verdict
        if uncovered and not result.get("refused"):
            # Never reuse off-topic evidence as a fallback after a failed web search.
            step("irrelevant_evidence", discarded=len(citations))
            batch.records.clear()
            result = refusal(decision.route, "EVIDENCE_NOT_FOUND")
            citations = []
        if result.get("refused"):
            if not online or (result.get("refused") and result["reason"] not in {
                "EVIDENCE_NOT_FOUND",
                "TABOO_RULES_UNAVAILABLE",
                "ENTRY_REQUIRED",
                "MAPPING_REQUIRED",
            }):
                return result
            topic = herb_topic(request, self.coordinator)
            if not topic:
                return result
            remote = await supplement(topic, deadline=deadline)
            if remote["refused"]:
                if citations and not result.get("refused"):
                    status = STATUS[remote["reason"].removeprefix("WEB_").lower()]
                    return dict(
                        result,
                        answer=result["answer"] + "\n\n" + status + "，以上仅为本地资料。",
                        degraded=True,
                        degraded_reasons=list(result.get("degraded_reasons", []))
                        + remote["degraded_reasons"],
                        reason="PARTIAL",
                    )
                if decision.compat or decision.books or CLASSIC_SOURCE.search(question):
                    remote["answer"] = result["answer"] + "\n\n" + remote["answer"]
                return remote
            historical = decision.books or CLASSIC_SOURCE.search(question)
            intro = (
                "以下为联网文献概述，未核对古籍原文。"
                if historical
                else "联网资料概述（非本地图谱）"
            )
            remote["answer"] = intro + "\n" + remote["answer"]
            if decision.compat:
                remote["answer"] += "\n\n仅供文献参考，不能据此判断个人用药安全。"
                return remote
            if len(request.fields) > 1:
                return mark_partial(
                    remote,
                    remaining_web_fields(
                        request.fields, scope.name, remote["citations"]
                    ),
                )
            return remote

        if not (gaps or missing):
            return result
        if not online:
            return mark_partial(result, gaps)
        topic = (
            herb_topic(request, self.coordinator, books=missing)
            if missing
            else herb_topic(request, self.coordinator, only=gaps)
        )
        if not topic:
            return mark_partial(result, gaps)
        enriched = await supplement(topic, result, deadline=deadline)
        if enriched["route"] == "WEB":
            if not missing:
                gaps = remaining_web_fields(gaps, scope.name, enriched["citations"])
            enriched.update(
                route="HYBRID",
                degraded=bool(missing or result.get("degraded")),
                degraded_reasons=result.get("degraded_reasons", []),
                reason="PARTIAL" if missing else result["reason"],
            )
        return mark_partial(enriched, gaps)
