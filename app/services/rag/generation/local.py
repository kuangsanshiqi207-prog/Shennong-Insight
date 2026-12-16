"""Render a single local retrieval result, preserving evidence and source gaps."""

from app.core.exceptions import QaTimeout, RagUnavailable

from ..evidence.classics import focused_records
from ..evidence.conflicts import opposing_descriptions
from ..evidence.pool import alias_passage, unique
from ..evidence.records import (
    citations_of,
    evidence,
    filter_records,
    missing_books,
)
from ..observability.trace import step
from ..search.coverage import (
    channel_notice,
    complete_local,
    missing_fields,
    warning_matches,
)
from ..search.web_search import herb_topic
from ..understanding.fields import ALIAS, FIELDS
from ..understanding.traits import observations, target_parts
from ..validation.citation import sufficient
from .formatter import format_overview
from .generator import generate
from .responses import _degraded_result, answer_pair, refusal


def _retrieval_reasons(retriever):
    reasons = []
    vector = getattr(retriever, "vector", None)
    if vector is None and hasattr(retriever, "lexical"):
        reasons.append("retrieval_bm25")
    return reasons


async def answer_local(service, request, extract_only, batch, aspect, online):
    question, scope, decision = request.question, request.scope, request.decision
    data = await service.coordinator.retrieve(request)
    step(
        "retrieve",
        route=decision.route,
        graph=len(data.get("facts", [])),
        passages=len(data.get("passages", [])),
        failures=len(data.get("failures", {})),
        timeout="UPSTREAM_TIMEOUT" in data.get("failures", {}).values(),
    )
    if data["reason"] == "UPSTREAM_TIMEOUT":
        raise QaTimeout()
    if data["reason"] == "UPSTREAM_ERROR":
        raise RagUnavailable()
    if decision.compat == "pair":
        return answer_pair(scope, data)
    records = list(
        unique(evidence(data, include_pending=service.mode in ("local", "course-llm")))
    )
    # 按问题意图字段收窄 KG 证据（只问性味就不送鉴别/基原）；古籍证据不受影响。
    requested = set(request.fields)
    focus = request.focus
    if focus:
        names = getattr(service.coordinator.retriever, "entry_names", None)
        records = list(unique(focused_records(records, focus, names)))
        if focus in (("color",), ("shape",)) and "原文" not in question:
            targets = target_parts(request)
            relevant = [
                r for r in records
                if next(observations(r["text"], focus[0], targets), None)
            ]
            if relevant:
                records = relevant
        if not records and decision.route == "VECTOR":
            result = refusal("VECTOR", "EVIDENCE_NOT_FOUND")
            source = "、".join(f"《{b}》" for b in decision.books) or "已收录的古籍"
            labels = (
                "人群禁忌"
                if "population" in focus
                else "、".join(FIELDS[k][0] for k in request.fields)
            )
            result["answer"] = (
                f"在{source}中，暂未检索到能直接说明{scope.name}{labels}的原文。"
            )
            if requested & {"contraindications", "toxicity"}:
                result["answer"] += "不能据此判断用药安全。"
            return result
        if requested <= {"contraindications", "toxicity"}:
            extract_only = True
    if (
        decision.route == "VECTOR"
        and not requested
        and ALIAS.search(question)
        and "原文" not in question
    ):
        records = [
            dict(row, text=passage)
            for row in records
            if (passage := alias_passage(row["text"]))
        ]
    wanted = [FIELDS[k] for k in requested]
    if not decision.formulas and not decision.compat:
        combined = bool(
            requested & {"effects", "indications"}
            and requested & {"contraindications", "toxicity"}
        )
        if combined and not request.overview:
            wanted += [FIELDS["indications"], FIELDS["toxicity"]]
        records = filter_records(records, wanted)
    missing = missing_books(records, decision)
    route = decision.route
    degraded_reasons = (
        _retrieval_reasons(getattr(service.coordinator, "retriever", None))
        if route in {"VECTOR", "HYBRID"}
        else []
    )
    if service.mode == "local":
        degraded_reasons.append("rag_local_mode")
    if decision.compat in {"single", "food"}:
        selected = [r for r in records if r["section"].rsplit("·", 1)[-1] == "禁忌"]
        label = "饮食禁忌" if decision.compat == "food" else "配伍禁忌"
        selected = [r for r in selected if warning_matches(r["text"], decision.compat)]
        if data["preview"] or not selected:
            result = refusal(route, "EVIDENCE_NOT_FOUND")
            result["answer"] = (
                f"当前图谱没有收录{scope.name}的{label}信息，不能据此判断。"
            )
            return result
        answer = (
            f"图谱记载，{scope.name}的{label}条目包括："
            + "".join(
                r["text"].rstrip("。") + f"。[{i + 1}]" for i, r in enumerate(selected)
            )
            + "以上为药典图谱资料，仅供文献学习，个人用药请咨询医师或药师。"
        )
        return _degraded_result(
            {
                "answer": answer,
                "citations": citations_of(selected),
                "refused": False,
                "reason": "OK",
                "route": route,
                "evidence_count": len(selected),
            },
            degraded_reasons,
        )
    if not records and requested and decision.route == "KG" and not decision.formulas:
        result = refusal(route, "EVIDENCE_NOT_FOUND")
        labels = "、".join(FIELDS[k][0] for k in FIELDS if k in requested)
        result["answer"] = f"当前图谱中没有可核实的{scope.name}{labels}资料。"
        return result
    if data["preview"] or not sufficient(records, decision, records):
        return refusal(route, "EVIDENCE_NOT_FOUND")
    # Capture licensed, field-filtered source records before local rendering.
    batch.add(scope.name, aspect, question, records)
    step("evidence", retained=len(records), eligible=len(batch.records))
    if "nature" in request.fields and opposing_descriptions(scope.name, batch.records):
        extract_only = True
    # Defer the single synthesis call until any eligible web evidence has arrived.
    if online and not extract_only and decision.route in {"KG", "HYBRID", "VECTOR"}:
        gaps = missing_fields(request, records)
        if missing or (gaps and herb_topic(request, service.coordinator, only=gaps)):
            extract_only = True
    rendered = await generate(
        request,
        records,
        service.llm,
        mode=service.mode,
        extract_only=extract_only,
        diagnostic=service.diagnostic,
        reasons=degraded_reasons,
    )
    if rendered is None:
        return refusal(route, "EVIDENCE_NOT_FOUND", len(records))
    answer, citations = rendered
    answer = complete_local(request, records, answer, citations)
    # Do not let a missing or omitted graph warning imply that use is safe.
    if (
        decision.route in ("KG", "HYBRID")
        and not decision.formulas
        and "contraindications" in requested
    ):
        caution = next(
            (
                r
                for r in records
                if r["source_type"] == "KG" and r["section"].endswith("·禁忌")
            ),
            None,
        )
        if caution and caution["text"] not in answer:
            ref = citations_of([caution])[0]
            if ref not in citations:
                citations.append(ref)
            answer += f"\n\n{caution['text']}[{citations.index(ref) + 1}]"
        elif not caution and not request.overview:
            answer += "\n\n本次未查到可核实的用药注意事项，不能据此判断用药安全。"
            degraded_reasons.append("missing_cautions")
    if request.overview and any("local_excerpts" in reason for reason in degraded_reasons):
        answer, citations = format_overview(scope.name, citations) or (answer, citations)
    notice = channel_notice(
        decision, records, missing, data.get("failures", {}), degraded_reasons
    )
    if notice:
        answer += "\n\n" + notice
    result_reason = "PARTIAL" if notice else "OK"
    return _degraded_result(
        {
            "answer": answer,
            "citations": citations,
            "refused": False,
            "reason": result_reason,
            "route": route,
            "evidence_count": len(records),
        },
        degraded_reasons,
    )
