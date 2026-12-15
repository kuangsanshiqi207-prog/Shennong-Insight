"""Grounded answers. Model output never supplies the source metadata."""

import re
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

from app.core.config.rag import (
    GENERATE_VISIBLE_CHARS,
    MAX_ANSWER_CHARS,
    MAX_PARAGRAPHS,
    MAX_REFS,
    PARAGRAPH_MAX_CHARS,
    QUOTE_MIN_CHARS,
    REFERENCE_QUOTE_MAX_CHARS,
)

from ..generation.messages import prompt_ids
from .grounding import check_claims, check_quote_context
from .safety import unsafe


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=REFERENCE_QUOTE_MAX_CHARS)


def whole_single_field(record, quote):
    return (
        record["source_type"] == "KG"
        and record["section"].endswith(("·归经", "·药用部位", "·性味"))
        and len(quote) == 1
        and quote == record["text"].strip()
        and bool(re.fullmatch("[㐀-鿿]", quote))
    )


class Paragraph(BaseModel):
    # 解析上限放宽：超额在 validate() 中截断到 MAX_* 配额，不整单拒答。
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=PARAGRAPH_MAX_CHARS)
    refs: list[Reference] = Field(min_length=1, max_length=100)


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    # 解析上限放宽：超额段落在 validate() 中截断到 MAX_PARAGRAPHS。
    paragraphs: list[Paragraph] = Field(max_length=100)


def sufficient(items, decision, available=None):
    # 只看证据类型是否齐备；缺某本书在 validate/service 层降级声明，不再整单拒答。
    # HYBRID 须命中“可用记录里存在的”全部通道：可用记录只有一类时按部分回答放行
    # （服务层补缺口声明）；两类都在时只引一类仍判不足，触发本地摘录兜底补齐。
    kinds = {item["source_type"] for item in items}
    if decision.route == "HYBRID":
        pool = {r["source_type"] for r in available} if available else {"KG", "VECTOR"}
        required = {"KG", "VECTOR", "WEB"} & pool
    else:
        required = {decision.route}
    return required <= kinds and bool(items)


def _find_quote(original, quote):
    """在原文中定位引文，返回原文子串或 None。

    容忍模型引文与原文仅空白差异（空格/换行）：把两侧空白压平后定位，
    再映射回原文区间取逐字子串；超长引文截到 200 字再试。
    """
    for candidate in (quote, quote[:REFERENCE_QUOTE_MAX_CHARS]):
        if candidate in original:
            return candidate

    def squash(s):
        return re.sub(r"\s+", "", s)

    needle = squash(quote[:REFERENCE_QUOTE_MAX_CHARS] if len(quote) > REFERENCE_QUOTE_MAX_CHARS else quote)
    if len(needle) < QUOTE_MIN_CHARS:
        return None
    hay = squash(original)
    pos = hay.find(needle)
    if pos < 0:
        return None
    # 映射回原文下标区间
    start = end = None
    seen = 0
    for idx, ch in enumerate(original):
        if ch.isspace():
            continue
        if start is None and seen == pos:
            start = idx
        seen += 1
        if seen == pos + len(needle):
            end = idx + 1
            break
    found = original[start:end] if start is not None and end is not None else None
    return found if found and QUOTE_MIN_CHARS <= len(found) <= REFERENCE_QUOTE_MAX_CHARS else None


def validate(raw, records, decision, *, generated=True, visible_chars=GENERATE_VISIBLE_CHARS):
    if isinstance(raw, str):
        block = re.fullmatch(
            r"\s*```(?:json)?\s*(\{.*\})\s*```\s*", raw, re.IGNORECASE | re.DOTALL
        )
        if block:
            raw = block[1]
    draft = Draft.model_validate_json(raw)
    if not draft.paragraphs:
        raise ValueError("Empty answer")
    citations, paragraphs = [], []
    # 超限降级：段落/总字数/引用数只截断到配额上限，保留可校验引用，不整单拒答。
    allowed = prompt_ids(records) if generated else set(range(1, len(records) + 1))
    budget = MAX_ANSWER_CHARS
    refs_used = 0
    for paragraph in draft.paragraphs[: MAX_PARAGRAPHS if generated else MAX_REFS]:
        if budget <= 0 or refs_used >= MAX_REFS:
            break
        text = paragraph.text.strip()
        if len(text) > budget or refs_used + len(paragraph.refs) > MAX_REFS:
            continue
        normalized = unicodedata.normalize("NFKC", text)
        if (
            not text
            or unsafe(text)
            or len(text.splitlines()) != 1
            or re.search(r"\[|\]|https?://", normalized, re.IGNORECASE)
            or re.match(r"(?:[-*•#]|\(?[0-9一二三四五六七八九十]+[.)、])", normalized)
        ):
            continue  # 单段不合格只丢弃该段，其余段落照常校验，不整单拒答
        # A paragraph is a single evidence unit. Never retain prose with a broken reference.
        checked = []
        for ref in paragraph.refs:
            if ref.id not in allowed or unsafe(ref.quote):
                break
            original = records[ref.id - 1]
            if len(ref.quote.strip()) < QUOTE_MIN_CHARS and not whole_single_field(
                original, ref.quote.strip()
            ):
                break
            visible = (
                original["text"][:visible_chars] if generated else original["text"]
            )
            quote = _find_quote(visible, ref.quote.strip())
            if quote is None:
                break
            if generated:
                check_quote_context(original["text"], quote)
            citation = {k: v for k, v in original.items() if k != "text"}
            checked.append(dict(citation, snippet=quote))
        if len(checked) != len(paragraph.refs):
            if generated:
                raise ValueError("Invalid reference")
            continue
        if generated:
            subjects = {r["subject"] for r in records if r.get("subject")}
            if len(subjects) > 1:
                cited = {r["subject"] for r in checked}
                if len(cited) != 1 or not all(name in text for name in cited):
                    raise ValueError("Misattributed subject")
            check_claims(text, checked)
            context = " ".join(
                "《"
                + c["title"].strip("《》")
                + "》 "
                + c["section"]
                + " "
                + c["snippet"]
                for c in checked
            )
            assertions = re.findall(
                r"《[^》]+》|\d{4}年(?:版)?|无毒|无禁忌|安全无害|放心使用|没有副作用|"
                r"根治|治愈|抗癌|降血糖|降血压|无副作用|适合所有人",
                normalized,
            )
            if any(a not in context for a in assertions):
                raise ValueError("Unsupported attribution")
            warnings = [
                records[r.id - 1]["text"]
                for c, r in zip(checked, paragraph.refs, strict=True)
                if c["source_type"] == "KG" and c["section"].endswith(("禁忌", "毒性"))
            ]
            if warnings or re.search(
                "禁用|慎用|不宜|禁忌|有毒|无毒|安全无害|毒性|可以同用", text
            ):
                if len(warnings) != 1 or warnings[0] not in text:
                    raise ValueError("Unverified caution")
                # Render the actual warning without any model-added recommendation.
                text = warnings[0]
                checked = [
                    dict(c, snippet=text)
                    for c in checked
                    if c["source_type"] == "KG"
                    and c["section"].endswith(("禁忌", "毒性"))
                ]
        budget -= len(text)
        refs_used += len(checked)
        marks = []
        for citation in checked:
            if citation not in citations:
                citations.append(citation)
            mark = f"[{citations.index(citation) + 1}]"
            if mark not in marks:
                marks.append(mark)
        paragraphs.append(text + "".join(marks))
    answer = "\n\n".join(paragraphs)
    # 正文已截断到 MAX_ANSWER_CHARS，含引用标记允许少量溢出；缺书在服务层声明，不整单拒答。
    if not paragraphs or not sufficient(citations, decision, records):
        raise ValueError("Incomplete evidence")
    return answer, citations
