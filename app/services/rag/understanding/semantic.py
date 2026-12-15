"""Classify the requested attribute independently of the herb and source names."""

import asyncio
import json
import re
from functools import lru_cache
from pathlib import Path

from app.core.config.rag import (
    SEMANTIC_ACCEPT_MARGIN,
    SEMANTIC_ACCEPT_SCORE,
    SEMANTIC_TIMEOUT_S,
)

from ..observability.trace import step

EXAMPLES = json.loads(
    Path(__file__).with_name("intent_examples.json").read_text("utf8")
)
_LABELS = tuple(key for key, phrases in EXAMPLES.items() for _ in phrases)
_PHRASES = tuple(phrase for phrases in EXAMPLES.values() for phrase in phrases)


@lru_cache(maxsize=1)
def _anchors(encoder):
    return encoder.encode(list(_PHRASES))


def _rank(vector, text):
    # Reuse the retrieval model and its lock, never create another model per turn.
    with vector.lock:
        anchors = _anchors(vector.encoder)
        scores = anchors @ vector.encoder.encode([text])[0]
    best = {}
    for label, score in zip(_LABELS, scores, strict=True):
        best[label] = max(best.get(label, -1), float(score))
    return sorted(best.items(), key=lambda item: item[1], reverse=True)


async def classify(vector, question, name):
    if not hasattr(vector, "encoder") or not hasattr(vector, "lock"):
        return None
    text = re.sub(
        r"《[^》]*》|古籍|古书|古代|历代|药典|图谱|现代|原文",
        "",
        question.replace(name, ""),
    )
    text = text.strip(" ，,。？?的中里呢它他她")
    if not text or re.search(r"[，,、；;]|以及|同时|分别|和|但是", text):
        return None
    try:
        async with asyncio.timeout(SEMANTIC_TIMEOUT_S):
            ranking = await asyncio.to_thread(_rank, vector, text)
    except (TimeoutError, RuntimeError, ValueError, OSError):
        step("semantic_unavailable")
        return None
    (key, score), (_, runner_up) = ranking[:2]
    # Conservative defaults for the bundled BGE model, not calibrated probabilities.
    accepted = score >= SEMANTIC_ACCEPT_SCORE and score - runner_up >= SEMANTIC_ACCEPT_MARGIN
    step("semantic_intent", accepted=accepted)
    return key if accepted else None
