"""Question answering with a session-scoped context store supplied by the caller."""
import asyncio

import httpx

from app.core.exceptions import ContextExpired, InvalidParam, QaTimeout, RagUnavailable
from app.integration.llm import LLMClient
from app.services.context.store import ContextStore

from .extract import excerpts
from .generation import evidence, messages, sufficient, unsafe, validate
from .protocol import RagService
from .router import plan


def refusal(route, reason, count=0):
    text = {
        "MEDICAL_ADVICE": "不能提供诊断或用药方案，请咨询执业中医师。",
        "MAPPING_REQUIRED": "请先确认当前药材和药用部位。",
        "TABOO_RULES_UNAVAILABLE": "缺少可核实的配伍依据，请咨询执业中医师。",
        "SOURCE_UNAVAILABLE": "当前知识库没有所指定的文献。",
    }.get(reason, "当前没有足够的可核验证据。")
    return {"answer": text, "citations": [], "refused": True, "reason": reason,
                "route": route, "evidence_count": count}


class GroundedRagService(RagService):
    def __init__(self, contexts: ContextStore, coordinator, llm=None, *, timeout=5.0, mode="strict", diagnostic=None):
        self.diagnostic = diagnostic
        self.mode = mode
        self.contexts = contexts
        self.coordinator = coordinator
        self.llm = llm if llm is not None else LLMClient()
        self.timeout = timeout

    async def ask(self, context_id: str, question: str) -> dict:
        if not context_id.strip() or not question.strip() or len(question) > 200:
            raise InvalidParam()
        try:
            async with asyncio.timeout(self.timeout):
                scope = await self.contexts.resolve(context_id)
                if scope is None:
                    raise ContextExpired()
                result = await self.answer_scope(scope, question.strip())
                await self.contexts.record(context_id, question, result)
                return result
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise QaTimeout() from exc

    async def answer_scope(self, scope, question):
        decision = plan(question, scope)
        if decision.route == "REFUSE":
            return refusal("REFUSE", decision.reason)
        if unsafe(question):
            return refusal("REFUSE", "MEDICAL_ADVICE")
        data = await self.coordinator.retrieve(question, scope)
        if data["reason"] == "UPSTREAM_TIMEOUT":
            raise QaTimeout()
        if data["reason"] == "UPSTREAM_ERROR":
            raise RagUnavailable()
        records = evidence(data, include_pending=self.mode in ("local", "course-llm"))
        route = decision.route
        if data["preview"] or not sufficient(records, decision):
            return refusal(route, "EVIDENCE_NOT_FOUND")
        try:
            if self.mode == "local" and decision.route != "KG":
                raw = excerpts(question, records, decision)
            else:
                raw = await self.llm.chat(messages(question, scope, records),
                                          temperature=0.0, max_tokens=1200)
        except httpx.TimeoutException:
            raise
        except (RuntimeError, httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise RagUnavailable() from exc
        try:
            answer, citations = validate(raw, records, decision)
        except (ValueError, TypeError) as exc:
            if self.diagnostic is not None:
                # Never print raw model output or validation payloads.
                reason = exc.args[0] if type(exc) is ValueError and exc.args else None
                self.diagnostic(reason, len(records))
            return refusal(route, "EVIDENCE_NOT_FOUND", len(records))
        return {"answer": answer, "citations": citations, "refused": False, "reason": "OK",
                    "route": route, "evidence_count": len(records)}
