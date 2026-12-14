"""Question answering with a session-scoped context store supplied by the caller."""
import asyncio

import httpx

from app.core.config import MAX_QUESTION_CHARS, settings
from app.core.exceptions import ContextExpired, InvalidParam, QaTimeout, RagUnavailable
from app.integration.llm import LLMClient
from app.services.context.scope import Scope
from app.services.context.store import ContextStore

from .conversation import general_reply, local_reply, needs_evidence, personal, unresolved_subject
from .describe import MORE, RISK, WARNING, features, identify
from .extract import excerpts
from .generation import (citations_of, evidence, filter_records, messages,
                         missing_books, sufficient, unsafe, validate)
from .entities import resolve_turn_scope
from .intent import FIELDS, requested_fields
from .protocol import RagService
from .router import plan
from .terms import lookup
from .web_search import supplement, topic_for


def _degraded_result(result, reasons):
    """统一标注降级：degraded=True + 机器可读原因列表，旧字段 reason/route/elapsed 保持兼容。"""
    reasons = [r for r in dict.fromkeys(reasons) if r]
    result["degraded"] = bool(reasons)
    result["degraded_reasons"] = reasons
    if reasons and result.get("reason") == "OK":
        result["reason"] = "DEGRADED"
    return result


def _retrieval_reasons(retriever):
    reasons = []
    vector = getattr(retriever, "vector", None)
    if vector is None:
        reasons.append("retrieval_bm25")
    return reasons


def refusal(route, reason, count=0, degraded_reasons=(), candidates=(), entry=None):
    text = {
        "MEDICAL_ADVICE": "不能提供诊断或用药方案，请咨询执业中医师。",
        "MAPPING_REQUIRED": "请先确认当前药材和药用部位。",
        "ENTRY_REQUIRED": "当前知识库未收录该药材的古籍条目，暂时无法核实原文记载。",
        "TABOO_RULES_UNAVAILABLE": "缺少可核实的配伍依据，请咨询执业中医师。",
        "SOURCE_UNAVAILABLE": "当前知识库没有所指定的文献。",
        "SCOPE_REQUIRED": "请在问题中写明药材名，例如“甘草的别名是什么？”；识别后也可直接追问“它的别名呢？”。",
        "CLARIFY": "问题中的称呼可能指多味药材，请确认指哪一味。",
    }.get(reason, "当前没有足够的可核验证据。")
    result = _degraded_result({"answer": text, "citations": [], "refused": True, "reason": reason,
                "route": route, "evidence_count": count}, list(degraded_reasons))
    if candidates:
        result["candidates"] = list(candidates)
    if entry:
        result["entry"] = entry
    return result


def default_timeout():
    """服务层总超时：显式配置优先，否则检索预算 + LLM 预算 + 缓冲。"""
    if settings.rag_timeout_s > 0:
        return settings.rag_timeout_s
    return settings.rag_retrieval_timeout_s + settings.llm_timeout_s + 5.0


def _has_paragraphs(raw):
    try:
        return bool(__import__("json").loads(raw).get("paragraphs"))
    except Exception:
        return False


class GroundedRagService(RagService):
    def __init__(self, contexts: ContextStore, coordinator, llm=None, *, timeout=None, mode="strict", diagnostic=None):
        self.diagnostic = diagnostic
        self.mode = mode
        self.contexts = contexts
        self.coordinator = coordinator
        self.llm = llm if llm is not None else LLMClient()
        self.timeout = default_timeout() if timeout is None else timeout

    async def _standalone(self, question, explicit, candidates, *, selected, context_id, web_mode):
        direct = local_reply(question)
        if direct:
            return direct
        if personal(question) or unsafe(question) or plan(question, Scope("")).reason == "MEDICAL_ADVICE":
            return refusal("REFUSE", "MEDICAL_ADVICE")
        concept = lookup(question, selected=selected)
        if web_mode != "off" and self.mode == "course-llm" and not candidates:
            topic = topic_for(question, explicit, concept)
            if topic and (not concept or web_mode == "on"):
                return await supplement(topic, concept)
        if concept:
            return concept
        previous = None
        if context_id and hasattr(self.contexts, "history") and (
            any(features(question)) or RISK.search(question) or MORE.search(question)
        ):
            history = await self.contexts.history(context_id)
            if history and history[-1]["result"].get("route") == "TEXT_ID":
                previous = history[-1]["result"].get("observations")
                if RISK.search(question):
                    return dict(refusal("REFUSE", "MEDICAL_ADVICE"), answer=WARNING)
        identified = await asyncio.to_thread(identify, question, previous, self.coordinator)
        if identified:
            return identified
        if not explicit and not candidates and unresolved_subject(question):
            result = refusal("REFUSE", "CLARIFY")
            result["answer"] = "没能确认你问的是哪味药材，请核对药名或在药材列表中重新选择。"
            return result
        if explicit or candidates or needs_evidence(question):
            return None
        result = await general_reply(question, None if self.mode == "local" else self.llm)
        if result == "DOMAIN":
            return None
        if result == "SAFETY":
            return refusal("REFUSE", "MEDICAL_ADVICE")
        if result == "CLARIFY":
            return refusal("REFUSE", "SCOPE_REQUIRED")
        return result

    async def ask(self, context_id: str | None = None, question: str = "", entry: str | None = None, *, web_mode="off") -> dict:
        if web_mode not in ("off", "auto", "on"):
            raise InvalidParam()
        if not question.strip() or len(question) > MAX_QUESTION_CHARS:
            raise InvalidParam()
        if context_id is not None and not context_id.strip():
            raise InvalidParam()
        question = question.strip()
        try:
            async with asyncio.timeout(self.timeout):
                stored = None
                if context_id:
                    if self.contexts is None:
                        raise ContextExpired()
                    stored = await self.contexts.resolve(context_id)
                    if stored is None:
                        raise ContextExpired()
                scope, candidates = None, []
                if self.coordinator is not None:
                    scope, candidates = resolve_turn_scope(question, self.coordinator)
                standalone = await self._standalone(
                    question, scope, candidates, selected=bool(entry or stored), context_id=context_id, web_mode=web_mode
                )
                if standalone is not None:
                    if standalone["route"] == "TEXT_ID" and (not context_id or stored.name) and self.contexts is not None:
                        context_id = await self.contexts.create(Scope(""))
                    standalone.update(context_id=context_id, entry=None)
                    if context_id:
                        await self.contexts.record(context_id, question, standalone)
                    return standalone
                if scope is None and not candidates:
                    scope = stored
                    if entry and self.coordinator is not None:
                        scope, candidates = resolve_turn_scope(
                            "", self.coordinator, fallback=stored, entry_hint=entry
                        )
                if scope is None or not (scope.name or "").strip():
                    reason = "CLARIFY" if candidates else "SCOPE_REQUIRED"
                    result = refusal("REFUSE", reason, candidates=candidates)
                    result["entry"] = None
                    result["context_id"] = context_id
                    if context_id and self.contexts is not None:
                        await self.contexts.record(context_id, question, result)
                    return result
                result = await self.answer_scope(scope, question)
                result.setdefault("entry", scope.name)
                if candidates and result.get("refused"):
                    result.setdefault("candidates", list(candidates))
                # 持久化：已有上下文则回写并滚动更新当前实体；无上下文则新建，
                # 使自由问答首轮之后也能用“它”追问。先附字段再 record，保证历史与返回一致。
                effective_id = context_id
                if effective_id:
                    result["context_id"] = effective_id
                if self.contexts is not None:
                    if effective_id:
                        await self.contexts.record(effective_id, question, result)
                        if stored is not None and scope.name != stored.name and hasattr(self.contexts, "update_scope"):
                            await self.contexts.update_scope(effective_id, scope)
                    else:
                        try:
                            effective_id = await self.contexts.create(scope)
                        except Exception:
                            effective_id = None
                        if effective_id:
                            result["context_id"] = effective_id
                            await self.contexts.record(effective_id, question, result)
                return result
        except (ContextExpired, InvalidParam):
            raise
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise QaTimeout() from exc

    async def answer_scope(self, scope, question):
        resolve_scope = getattr(self.coordinator, "resolve_scope", None)
        if resolve_scope is not None:
            scope = await resolve_scope(scope)
        decision = plan(question, scope)
        if decision.route == "REFUSE":
            return refusal("REFUSE", decision.reason)
        if unsafe(question):
            return refusal("REFUSE", "MEDICAL_ADVICE")
        if decision.compat == "pair":
            return await self._answer_pair(scope, question)
        data = await self.coordinator.retrieve(question, scope)
        if data["reason"] == "UPSTREAM_TIMEOUT":
            raise QaTimeout()
        if data["reason"] == "UPSTREAM_ERROR":
            raise RagUnavailable()
        records = evidence(data, include_pending=self.mode in ("local", "course-llm"))
        # 按问题意图字段收窄 KG 证据（只问性味就不送鉴别/基原）；古籍证据不受影响。
        requested = set(requested_fields(question))
        wanted = [FIELDS[k] for k in requested]
        if not decision.formulas and not decision.compat:
            combined = bool(requested & {"effects", "indications"} and requested & {"contraindications", "toxicity"})
            if combined:
                wanted += [FIELDS["indications"], FIELDS["toxicity"]]
            records = filter_records(records, wanted)
            if decision.route == "HYBRID" and not decision.books and combined:
                records = [r for r in records if r["source_type"] == "KG" or "【主治】" in r["text"] or
                           any(s.startswith("主") for s in r["text"].split("。"))]
                if records and not any(r["source_type"] == "VECTOR" for r in records):
                    data["partial_channel"] = "KG"
        if decision.route == "HYBRID" and records and not any(r["source_type"] == "KG" for r in records):
            data["partial_channel"] = "VECTOR"
        missing = data.get("missing_books") or missing_books(records, decision)
        route = decision.route
        degraded_reasons = _retrieval_reasons(self.coordinator.retriever if self.coordinator else None)
        if self.mode == "local":
            degraded_reasons.append("rag_local_mode")
        if decision.compat == "single":
            selected = [r for r in records if r["section"].rsplit("·", 1)[-1] == "禁忌"]
            if data["preview"] or not selected:
                result = refusal(route, "EVIDENCE_NOT_FOUND")
                result["answer"] = f"当前图谱没有收录{scope.name}的配伍禁忌信息，不能据此判断。"
                return result
            answer = (
                f"图谱记载，{scope.name}的配伍禁忌条目包括："
                + "".join(
                    r["text"].rstrip("。") + f"。[{i + 1}]" for i, r in enumerate(selected)
                )
                + "以上为药典图谱资料，仅供文献学习，个人用药请咨询医师或药师。"
            )
            return _degraded_result({"answer": answer, "citations": citations_of(selected), "refused": False,
                    "reason": "OK", "route": route, "evidence_count": len(selected)}, degraded_reasons)
        if data.get("partial_channel"):
            degraded_reasons.append("partial_channel_" + str(data["partial_channel"]).lower())
        if not records and requested and decision.route == "KG" and not decision.formulas:
            result = refusal(route, "EVIDENCE_NOT_FOUND")
            labels = "、".join(FIELDS[k][0] for k in FIELDS if k in requested)
            result["answer"] = f"当前图谱中没有可核实的{scope.name}{labels}资料。"
            return result
        if data["preview"] or not sufficient(records, decision, records):
            return refusal(route, "EVIDENCE_NOT_FOUND")
        try:
            if self.mode == "local":
                raw = excerpts(question, records, decision)
                degraded_reasons.append("llm_local_excerpts")
            else:
                try:
                    # 关闭推理模式：推理 tokens 会耗尽 max_tokens 导致正文为空
                    # （实测 finish=length）；正文仍由 validate() 截断到 450 字。
                    raw = await self.llm.chat(messages(question, scope, records),
                                              temperature=0.0, max_tokens=4000,
                                              disable_thinking=True)
                    if not _has_paragraphs(raw):
                        # 空返回/非 JSON：用紧凑证据重试一次（更少条数、更短前缀）
                        _kgs = [dict(r, text=(r.get("text") or "")[:180]) for r in records if r.get("source_type") == "KG"][:3]
                        _vecs = [dict(r, text=(r.get("text") or "")[:180]) for r in records if r.get("source_type") == "VECTOR"][:3]
                        compact = []
                        for _a, _b in zip(_kgs, _vecs):
                            compact.extend((_a, _b))
                        compact.extend(_kgs[len(_vecs):] if len(_kgs) > len(_vecs) else _vecs[len(_kgs):])
                        compact = compact or [dict(r, text=(r.get("text") or "")[:180]) for r in records[:6]]
                        raw2 = await self.llm.chat(messages(question, scope, compact),
                                                   temperature=0.0, max_tokens=4000,
                                                   disable_thinking=True)
                        if _has_paragraphs(raw2):
                            raw = raw2
                            # 校验时按紧凑记录验引文（前缀仍是原文子串）
                            records = compact
                            degraded_reasons.append("llm_compact_retry")
                except (RuntimeError, httpx.HTTPError, KeyError, IndexError,
                        TypeError, ValueError, TimeoutError):
                    # 模型不可用（无密钥/未配置/上游故障/超时）时回落本地摘录，
                    # 保留 local 模式作为离线兜底，而不是整单 503。
                    raw = excerpts(question, records, decision)
                    degraded_reasons.append("llm_unavailable_local_excerpts")
                    if not _has_paragraphs(raw):
                        raise RagUnavailable()
        except httpx.TimeoutException as exc:
            raw = excerpts(question, records, decision)
            degraded_reasons.append("llm_timeout_local_excerpts")
            if not _has_paragraphs(raw):
                raise QaTimeout() from exc
        try:
            generated = not any("local_excerpts" in reason for reason in degraded_reasons)
            answer, citations = validate(raw, records, decision, generated=generated)
        except (ValueError, TypeError) as exc:
            if self.diagnostic is not None:
                # Never print raw model output or validation payloads.
                reason = exc.args[0] if type(exc) is ValueError and exc.args else None
                self.diagnostic(reason, len(records))
            # 大模型优先模式下校验失败（引文改写、超长等）回落本地摘录兜底；
            # strict 模式保持原有拒答语义。
            if self.mode in ("course-llm", "local"):
                try:
                    answer, citations = validate(
                        excerpts(question, records, decision), records, decision, generated=False
                    )
                    degraded_reasons.append("llm_validate_failed_local_excerpts")
                except (ValueError, TypeError):
                    return refusal(route, "EVIDENCE_NOT_FOUND", len(records))
            else:
                return refusal(route, "EVIDENCE_NOT_FOUND", len(records))
        # Do not let a missing or omitted graph warning imply that use is safe.
        if decision.route in ("KG", "HYBRID") and not decision.formulas and "contraindications" in requested:
            caution = next((r for r in records if r["source_type"] == "KG" and r["section"].endswith("·禁忌")), None)
            if caution and caution["text"] not in answer:
                ref = citations_of([caution])[0]
                if ref not in citations:
                    citations.append(ref)
                answer += f"\n\n{caution['text']}[{citations.index(ref)+1}]"
            elif not caution:
                answer += "\n\n本次未查到可核实的用药注意事项，不能据此判断用药安全。"
                degraded_reasons.append("missing_cautions")
        # HYBRID 缺整条通道（仅图谱/仅古籍）时降级为部分回答并声明缺口，不整单拒答。
        if data.get("partial_channel"):
            _miss_kind = "古籍原文" if data["partial_channel"] == "KG" else "现代药典图谱"
            answer += "\n\n注：当前知识库未检索到该药材的" + _miss_kind + "证据，以上为已核实来源的部分回答。"
            result_reason = "PARTIAL"
            degraded_reasons.append("partial_channel")
        elif missing:
            answer += "\n\n注：当前知识库未检索到《" + "》《".join(missing) + "》中该药材的条目，以上为已核实来源的部分回答。"
            result_reason = "PARTIAL"
            degraded_reasons.append("missing_books_partial")
        else:
            result_reason = "OK"
        return _degraded_result({"answer": answer, "citations": citations, "refused": False, "reason": result_reason,
                    "route": route, "evidence_count": len(records)}, degraded_reasons)

    async def _answer_pair(self, scope, question):
        if unsafe(question):
            return refusal("REFUSE", "MEDICAL_ADVICE")
        data = await self.coordinator.retrieve(question, scope)
        if data["reason"] == "UPSTREAM_TIMEOUT":
            raise QaTimeout()
        if data["reason"] == "UPSTREAM_ERROR":
            raise RagUnavailable()
        pair = data.get("compat") or {}
        unresolved = pair.get("unresolved") or []
        if unresolved:
            result = refusal("KG", "CLARIFY")
            result["answer"] = (
                "未能在图谱中确认" + "、".join(unresolved)
                + "对应的药材，请确认准确药名后再核查配伍禁忌。"
            )
            return result
        records = evidence(data, include_pending=False)
        names = pair.get("names") or [scope.name]
        if not records:
            result = refusal("KG", "EVIDENCE_NOT_FOUND")
            result["answer"] = (
                "在当前图谱可核查的配伍条文中，未查到"
                + "与".join(names)
                + "的禁忌记录；未查到不等于可以安全同用，请咨询执业中医师或药师。"
            )
            return result
        sentences = []
        for hit, record in zip(data.get("taboo") or [], records, strict=False):
            pair_names = hit.get("pair_names") or names
            sentences.append(
                f"图谱记载，{'与'.join(pair_names)}配伍时：{record['text'].rstrip('。')}。"
                f"[{len(sentences) + 1}]"
            )
        answer = "".join(sentences) + "以上仅供文献学习，不能据此决定个人用药；如需用药请咨询执业中医师或药师。"
        return _degraded_result({"answer": answer, "citations": citations_of(records), "refused": False,
                "reason": "OK", "route": "KG", "evidence_count": len(records)},
                _retrieval_reasons(self.coordinator.retriever if self.coordinator else None))
