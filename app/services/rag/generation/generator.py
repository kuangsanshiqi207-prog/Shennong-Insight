"""Generate grounded drafts and recover with independently validated local material."""

import json
import re
from itertools import zip_longest

import httpx

from app.core.config.rag import (
    GENERATE_MAX_TOKENS,
    GENERATE_RETRY_SOURCE_CHARS,
    GENERATE_VISIBLE_CHARS,
)
from app.core.exceptions import QaTimeout, RagUnavailable

from ..observability.trace import step
from ..validation.citation import validate
from .extract import excerpts
from .formatter import render_local
from .messages import messages


async def request_draft(client, chat, *, max_tokens):
    step("generate")
    return await client.chat(
        chat, temperature=0.0, max_tokens=max_tokens, disable_thinking=True
    )


def has_paragraphs(raw):
    if not isinstance(raw, str):
        return False
    fenced = re.fullmatch(
        r"\s*```(?:json)?\s*(\{.*\})\s*```\s*", raw, re.IGNORECASE | re.DOTALL
    )
    try:
        data = json.loads(fenced[1] if fenced else raw)
    except ValueError:
        return False
    return isinstance(data, dict) and bool(data.get("paragraphs"))


def compact_records(records):
    groups = [
        [r for r in records if r["source_type"] == kind][:3]
        for kind in ("KG", "VECTOR")
    ]
    # Re-number the visible subset without changing the server-side text used for validation.
    return [r for batch in zip_longest(*groups) for r in batch if r] or records[:6]


async def generate(
    request, records, client, *, mode, extract_only, diagnostic, reasons
):
    question, scope, decision = request.question, request.scope, request.decision
    generated = mode != "local" and not extract_only
    visible = records
    if generated:
        try:
            raw = await request_draft(
                client, messages(question, scope, records), max_tokens=GENERATE_MAX_TOKENS
            )
            if not has_paragraphs(raw):
                step("retry")
                subset = compact_records(records)
                retry = await request_draft(
                    client,
                    messages(question, scope, subset, limit=GENERATE_RETRY_SOURCE_CHARS),
                    max_tokens=GENERATE_MAX_TOKENS,
                )
                if has_paragraphs(retry):
                    raw, visible = retry, subset
                    reasons.append("llm_compact_retry")
        except (
            RuntimeError,
            httpx.HTTPError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            TimeoutError,
        ) as exc:
            generated = False
            raw = excerpts(request, records)
            timeout = isinstance(exc, (httpx.TimeoutException, TimeoutError))
            reasons.append(
                "llm_timeout_local_excerpts"
                if timeout
                else "llm_unavailable_local_excerpts"
            )
            if mode == "strict" or not has_paragraphs(raw):
                raise (QaTimeout() if timeout else RagUnavailable()) from exc
    else:
        raw = excerpts(request, records)
        reasons.append("llm_local_excerpts")

    if generated:
        try:
            result = validate(
                raw,
                visible,
                decision,
                visible_chars=GENERATE_RETRY_SOURCE_CHARS if visible is not records else GENERATE_VISIBLE_CHARS,
            )
            step("validate", accepted=True)
            return result
        except (ValueError, TypeError) as exc:
            step("validate", accepted=False)
            if diagnostic:
                diagnostic(
                    exc.args[0] if type(exc) is ValueError and exc.args else None,
                    len(records),
                )
            if mode != "course-llm":
                return None
            raw = excerpts(request, records)
            reasons.append("llm_validate_failed_local_excerpts")
    try:
        step("local", fallback=mode != "local" and not extract_only)
        answer, refs = validate(raw, records, decision, generated=False)
    except (ValueError, TypeError):
        return None
    return render_local(request, answer, refs), refs
