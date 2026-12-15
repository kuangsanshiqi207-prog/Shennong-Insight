"""Check requested fields against cited sections, never against generated prose."""

import re

from ..evidence.records import citations_of
from ..understanding.fields import FIELDS


def graph_label(ref):
    if ref["source_type"] == "KG":
        return ref["section"].rsplit("·", 1)[-1]


def missing_fields(request, citations):
    if (
        request.decision.formulas
        or request.decision.compat
        or request.decision.route not in {"KG", "HYBRID"}
    ):
        return ()
    covered = {graph_label(ref) for ref in citations}
    return tuple(key for key in request.fields if FIELDS[key][0] not in covered)


def complete_local(request, records, answer, citations):
    """Restore requested graph fields omitted by generation using exact local evidence."""
    available = {
        graph_label(record): record
        for record in records
        if record["source_type"] == "KG"
    }
    for key in missing_fields(request, citations):
        label = FIELDS[key][0]
        if label in available and key != "contraindications":
            ref = citations_of([available[label]])[0]
            citations.append(ref)
            answer += f"\n\n{label}：{ref['snippet']}[{len(citations)}]"
    return answer


def mark_partial(result, missing):
    if not missing or result.get("refused"):
        return result
    labels = [FIELDS[key][0] for key in missing if key != "contraindications"]
    if labels and "partial_channel_kg" not in result.get("degraded_reasons", []):
        prefix = (
            "图谱中"
            if any(r["source_type"] == "VECTOR" for r in result["citations"])
            else ""
        )
        result["answer"] += (
            "\n\n" + prefix + "暂未找到可核对的" + "、".join(labels) + "资料。"
        )
    if "toxicity" in missing:
        result["answer"] += "缺少毒性记录不能说明无毒。"
    result.update(reason="PARTIAL", degraded=True)
    result["degraded_reasons"] = list(
        dict.fromkeys(
            [
                *result.get("degraded_reasons", []),
                *("missing_field_" + key for key in missing),
            ]
        )
    )
    return result


def remaining_web_fields(keys, name, refs):
    return tuple(
        key
        for key in keys
        if not any(
            ref.get("source_type") == "WEB"
            and name in ref["snippet"]
            and FIELDS[key][0] in ref["snippet"]
            for ref in refs
        )
    )


def channel_notice(decision, records, missing_books, failures, reasons):
    """Identify absent sources only after licensing and field filters have run."""
    available = {row["source_type"] for row in records}
    notices = []
    if decision.route == "HYBRID":
        for channel, label in (("KG", "现代药典图谱"), ("VECTOR", "古籍原文")):
            if channel in available:
                continue
            reasons.extend(["partial_channel", "partial_channel_" + channel.lower()])
            error = failures.get(channel)
            if error:
                notices.append(
                    label
                    + ("检索超时" if error == "UPSTREAM_TIMEOUT" else "检索暂时不可用")
                )
            else:
                notices.append("未检索到可核实的" + label + "证据")
    if missing_books and "VECTOR" in available:
        notices.append("未取得《" + "》《".join(missing_books) + "》的可核实条目")
        reasons.append("missing_books_partial")
    if not notices:
        return ""
    return "，".join(notices) + "。以上仅列出本次可核实的资料。"


def warning_matches(text, kind):
    """A general precaution cannot answer a question about food or drug interactions."""
    if kind == "food":
        return bool(re.search("饮食|食物|食材|食品|忌口|忌食|忌吃", text))
    return bool(
        re.search("同用|同服|合用|并用|相反|相克|配伍|不宜与|不可与|不能与", text)
    )
