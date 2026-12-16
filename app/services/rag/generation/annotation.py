"""Explain a passage without granting generated prose the status of a quotation."""

import asyncio
import json
import re

import httpx

from app.core.config.rag import GENERAL_MAX_TOKENS
from app.core.exceptions import QaTimeout, RagUnavailable

from ..evidence.records import _vector_record, citations_of
from ..search.terms import lookup
from ..understanding.conversation import reply, valid_explanation
from ..validation.safety import restricted, unsafe
from .responses import refusal
from .templates import prompt

SYSTEM = prompt("annotation")
EXPLAIN = re.compile(r"注解|注释|白话|翻译|译文|解读|释义|解说|解释|意思|含义|理解|何解|何意")
QUOTE = re.compile(r'[“「『‘"]([^”」』’"\n]{2,600})[”」』’"]')
REFERENCE = re.compile(r"第([一二三四五六七八九十]|\d{1,2})(?:条|段|处|句)|\[(\d{1,2})\]")


def clarify(message):
    return dict(refusal("REFUSE", "CLARIFY"), answer=message)


def citation_spans(retriever, refs):
    """Remember offsets, not dialogue text. Keep positions aligned with [n]."""
    ids = {r.get("chunk_id") for r in refs if r.get("source_type") == "VECTOR"}
    ids.discard(None)
    if not ids:
        return []
    texts = {r["chunk_id"]: r["text"] for r in getattr(retriever, "rows", ())
             if r.get("chunk_id") in ids}
    spans = []
    for ref in refs:
        key, snippet = ref.get("chunk_id"), ref.get("snippet", "")
        offset = texts.get(key, "").find(snippet) if snippet and ref.get("source_type") == "VECTOR" else -1
        spans.append([key, offset, len(snippet)] if offset >= 0 else None)
    return spans


def passage_record(retriever, phrase, book, chunk):
    for row in getattr(retriever, "rows", ()):
        if chunk and row.get("chunk_id") != chunk[0]:
            continue
        if book and row.get("title", "").strip("《》") != book:
            continue
        text = row.get("text") or ""
        if phrase and phrase not in text:
            continue
        record = _vector_record(row, getattr(retriever, "include_pending", False))
        if record:
            record["text"] = text[chunk[1]:chunk[1] + chunk[2]] if chunk else phrase
            if len(record["text"]) <= 800 and not unsafe(record["text"]):
                return record
    return None


async def annotate(service, question, previous):
    if not EXPLAIN.search(question) or lookup(question):
        return None
    quote = QUOTE.search(question)
    title = re.search(r"《([^》]+)》", question)
    ref = REFERENCE.search(question)
    chunk = None
    phrase = quote[1].strip() if quote else ""
    if not phrase and (ref or re.search(r"这一?[句段条]|上一?[句段条]|刚才的原文|上面的原文", question)):
        if ref:
            value = ref[1] or ref[2]
            n = int(value) if value.isdigit() else "一二三四五六七八九十".index(value) + 1
            if 1 <= n <= len(previous):
                chunk = previous[n - 1]
        elif sum(bool(span) for span in previous) == 1:
            chunk = next(filter(None, previous))
        if not chunk:
            return clarify("请贴出要解释的古籍原文，或指出上一条回答中的古籍引用编号。")
    if not phrase and title:
        tail = question[title.end():].strip(" ？?。")
        match = re.fullmatch(
            r"(?:中|里)?(?:所说的|提到的|的)?(.{2,120}?)(?:是什么意思|什么意思|如何理解|怎么解释|何解|何意)", tail
        )
        if match:
            phrase = match[1].strip()
    if not chunk and not phrase and (title or re.search(r"古籍|古文|白话|原文|注解|译文", question)):
        match = re.search(r"[：:]\s*(.+)$", question)
        if match:
            phrase = match[1].strip()
        else:
            return None
    if not chunk and (len(phrase) < 2 or not (
        title or len(phrase) >= 5 or re.search(r"古籍|古文|白话|原文|注解|译文|翻译", question)
    )):
        return None
    retriever = getattr(service.coordinator, "retriever", None)
    record = await asyncio.to_thread(
        passage_record, retriever, phrase, title[1] if title else None, chunk
    )
    if chunk and not record:
        return clarify("无法重新核对该引用，请粘贴需要解释的原文。")
    text = record["text"] if record else phrase
    if not text or restricted(text) or unsafe(text):
        return refusal("REFUSE", "MEDICAL_ADVICE")
    meaning = None
    if service.mode == "course-llm" and service.llm:
        try:
            raw = await service.llm.chat(
                [{"role": "system", "content": SYSTEM},
                 {"role": "user", "content": json.dumps({"passage": text}, ensure_ascii=False)}],
                temperature=0, max_tokens=GENERAL_MAX_TOKENS, disable_thinking=True,
            )
            data = json.loads(raw.strip().removeprefix("```json").removesuffix("```"))
            if isinstance(data, dict) and valid_explanation(data.get("meaning")):
                meaning = data["meaning"].strip()
        except (AttributeError, TypeError, ValueError, RuntimeError, TimeoutError,
                httpx.HTTPError, QaTimeout, RagUnavailable):
            pass
    if record:
        answer = f"古籍原文｜{text}[1]\n\n"
        answer += "AI 辅助注解｜" + meaning if meaning else "暂时无法可靠解释这段文字。"
        return dict(reply("VECTOR", answer), citations=citations_of([record]),
                    evidence_count=1, degraded=not meaning, reason="OK" if meaning else "PARTIAL")
    if meaning:
        return reply("GENERAL", "AI 辅助注解（仅据你提供的文字，未核实出处）\n\n" + meaning)
    return clarify("暂时无法可靠解释这段文字，请补充上下文或所在篇章。")
