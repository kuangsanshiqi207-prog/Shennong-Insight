"""Shared refusal, compatibility and degraded responses."""

from ..evidence.records import citations_of, taboo_evidence


def _degraded_result(result, reasons):
    """统一标注降级：degraded=True + 机器可读原因列表，旧字段 reason/route/elapsed 保持兼容。"""
    reasons = [r for r in dict.fromkeys(reasons) if r]
    result["degraded"] = bool(reasons)
    result["degraded_reasons"] = reasons
    if reasons and result.get("reason") == "OK":
        result["reason"] = "DEGRADED"
    return result


def refusal(route, reason, count=0, degraded_reasons=(), candidates=(), entry=None):
    text = {
        "MEDICAL_ADVICE": "不能提供诊断或用药方案，请咨询执业中医师。",
        "MAPPING_REQUIRED": "请先确认当前药材和药用部位。",
        "ENTRY_REQUIRED": "当前知识库未收录该药材的古籍条目，暂时无法核实原文记载。",
        "TABOO_RULES_UNAVAILABLE": "缺少可核实的配伍依据，请咨询执业中医师。",
        "SOURCE_UNAVAILABLE": "当前知识库没有所指定的文献。",
        "SCOPE_REQUIRED": "还不确定您想了解哪味药，请告诉我药名，例如“甘草的性味是什么？”；也可以先拍照识别，再用“它的性味呢？”追问。",
        "CLARIFY": "问题中的称呼可能指多味药材，请确认指哪一味。",
    }.get(reason, "当前没有足够的可核验证据。")
    result = _degraded_result(
        {
            "answer": text,
            "citations": [],
            "refused": True,
            "reason": reason,
            "route": route,
            "evidence_count": count,
        },
        list(degraded_reasons),
    )
    if candidates:
        result["candidates"] = list(candidates)
    if entry:
        result["entry"] = entry
    return result


def answer_pair(scope, data):
    pair = data.get("compat") or {}
    unresolved = pair.get("unresolved") or []
    if unresolved:
        result = refusal("KG", "CLARIFY")
        result["answer"] = (
            "未能在图谱中确认"
            + "、".join(unresolved)
            + "对应的药材，请确认准确药名后再核查配伍禁忌。"
        )
        return result
    if "pairs" in pair and not pair["pairs"]:
        result = refusal("KG", "CLARIFY")
        result["answer"] = "请补充两味不同的药材名称，以便核查配伍禁忌。"
        return result
    if (
        data.get("reason") == "TABOO_RULES_UNAVAILABLE"
        or pair.get("rules_available") is False
    ):
        return refusal("KG", "TABOO_RULES_UNAVAILABLE")
    pairs = list(taboo_evidence(data.get("taboo")))
    records = [record for _, record in pairs]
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
    for pair_names, record in pairs:
        pair_names = pair_names or names
        sentences.append(
            f"图谱记载，{'与'.join(pair_names)}配伍时：{record['text'].rstrip('。')}。"
            f"[{len(sentences) + 1}]"
        )
    answer = (
        "".join(sentences)
        + "以上仅供文献学习，不能据此决定个人用药；如需用药请咨询执业中医师或药师。"
    )
    return _degraded_result(
        {
            "answer": answer,
            "citations": citations_of(records),
            "refused": False,
            "reason": "OK",
            "route": "KG",
            "evidence_count": len(records),
        },
        (),
    )
