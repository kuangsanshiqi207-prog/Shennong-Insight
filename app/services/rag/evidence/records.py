"""Normalize graph and corpus results into attributable evidence records."""

import re

from ..validation.safety import unsafe

# 真实 KG 药材卡字段 → (章节标签)。顺序即证据顺序。
_HERB_FIELDS = (
    ("nature", "性味"),
    ("meridian", "归经"),
    ("effects", "功效"),
    ("indications", "主治"),
    ("aliases", "别名"),
    ("part", "药用部位"),
    ("latin_name", "拉丁名"),
    ("origin", "基原"),
    ("processing", "炮制"),
    ("storage", "贮藏"),
    ("identification", "鉴别"),
    ("harvest", "采收"),
    ("seasons", "采收"),
    ("contraindications", "禁忌"),
    ("toxicity", "毒性"),
)
_EMPTY_VALUES = {"", "暂无", "未知", "未记载", "暂无数据", "无"}


def _field_text(value):
    """卡片字段 → 证据文本；空值返回 None（不生成证据）。"""
    if isinstance(value, (list, tuple)):
        parts = [str(v).strip() for v in value if v is not None and str(v).strip()]
        text = "、".join(parts)
    elif value is None:
        return None
    else:
        text = str(value).strip()
    return text if text and text not in _EMPTY_VALUES else None


def _source_label(row):
    source = _field_text(row.get("source"))
    if not source:
        return "中国药典"
    source = re.sub(r"（[^）]*）\s*$", "", source).strip()
    source = re.sub(r"[《》]", "", source).strip()
    return source or "中国药典"


def _kg_herb_records(row):
    """真实药材卡（herb_id/name/nature/...）→ 每字段一条 KG 证据。"""
    doc_id = row.get("herb_id")
    name = row.get("name")
    if (
        not isinstance(doc_id, str)
        or not doc_id.strip()
        or not isinstance(name, str)
        or not name.strip()
    ):
        return []
    missing = set(row.get("missing_fields") or [])
    base = _source_label(row)
    records = []
    for key, label in _HERB_FIELDS:
        if key in missing:
            continue
        text = _field_text(row.get(key))
        if text and not unsafe(text):
            records.append(
                {
                    "source_type": "KG",
                    "doc_id": doc_id,
                    "chunk_id": None,
                    "title": "中国药典",
                    "section": f"{base}·{name}·{label}",
                    "text": text,
                }
            )
    return records


def _kg_formula_records(row):
    """真实方剂行（formula_id/name/source/indications/caution_note）→ KG 证据。"""
    doc_id = row.get("formula_id")
    name = row.get("name")
    if (
        not isinstance(doc_id, str)
        or not doc_id.strip()
        or not isinstance(name, str)
        or not name.strip()
    ):
        return []
    records = []
    text = _field_text(row.get("indications"))
    if text and not unsafe(text):
        records.append(
            {
                "source_type": "KG",
                "doc_id": doc_id,
                "chunk_id": None,
                "title": name,
                "section": f"{_source_label(row)}·方剂条目",
                "text": text,
            }
        )
    # caution_note 是方剂注意事项（含规格等非证据文本），不是配伍禁忌条文，不作引用证据。
    return records


def _kg_records(row):
    if "herb_id" in row and "name" in row:
        return _kg_herb_records(row)
    if "formula_id" in row and "name" in row:
        return _kg_formula_records(row)
    return []


def _vector_record(row, include_pending):
    fields = ("doc_id", "title", "section")
    pending = include_pending and row.get("license") == "pending"
    if not pending and row.get("license") not in ("公版", "授权"):
        return None
    text = row.get("text")
    if (
        not isinstance(text, str)
        or not text.strip()
        or not all(isinstance(row.get(k), str) and row[k].strip() for k in fields)
    ):
        return None
    return dict(
        source_type="VECTOR",
        chunk_id=row.get("chunk_id"),
        text=text,
        **{k: row[k] for k in fields},
    )


def taboo_evidence(hits):
    """真实 check_taboo 命中行 → KG 证据（rule_text 为图谱原文条文）。"""
    for hit in hits or []:
        text = _field_text(hit.get("rule_text"))
        if not text or unsafe(text):
            continue
        pair = hit.get("pair_names") or []
        label = "、".join(pair) if pair else "配伍"
        doc_id = "+".join(hit.get("herb_ids") or []) or "taboo"
        yield (
            pair,
            {
                "source_type": "KG",
                "doc_id": doc_id,
                "chunk_id": None,
                "title": "中国药典",
                "section": f"{_source_label(hit)}·{label}·配伍禁忌",
                "text": text,
            },
        )


def evidence(result, *, include_pending=False):
    records = []
    for row in result["passages"]:
        record = _vector_record(row, include_pending)
        if record:
            records.append(record)
    for row in result["facts"]:
        records.extend(_kg_records(row))
    records.extend(record for _, record in taboo_evidence(result.get("taboo")))
    return records


def citations_of(records):
    return [
        {k: v for k, v in r.items() if k != "text"} | {"snippet": r["text"]}
        for r in records
    ]


def missing_books(items, decision):
    """HYBRID/多书对比里缺哪些书：用于降级为部分回答并声明缺口，而不是整单拒答。"""
    books = {item["title"] for item in items if item["source_type"] == "VECTOR"}
    return [b for b in decision.books if b not in books]


def filter_records(records, fields):
    """Never substitute unrelated fields for missing evidence."""
    if not fields:
        return records
    labels = {f[0] if isinstance(f, (tuple, list)) else f for f in fields}
    selected = [
        r
        for r in records
        if r["source_type"] != "KG" or r["section"].rsplit("·", 1)[-1] in labels
    ]
    return selected
