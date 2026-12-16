"""Intent selection for ambiguous single-herb questions. No generated text enters retrieval."""

import asyncio
import json
import re

import httpx

from app.core.config.rag import INTENT_MAX_TOKENS, INTENT_TIMEOUT_S

from ..dialogue.followup import switch_prompt
from ..generation.templates import prompt
from ..search.router import BOOKS, source_labels
from .fields import FIELDS, field_labels
from .semantic import classify

INTENT_KEYS = {
    **{k: v[0] for k, v in FIELDS.items()},
    "alias": "别名",
    "formula_list": "相关方剂",
    "classic": "古籍记载",
    "population": "人群禁忌",
}
INTENT_PROMPT = prompt("intent") + json.dumps(INTENT_KEYS, ensure_ascii=False)


async def infer_labels(question, name, client, vector=None):
    """Map an unresolved turn to fixed labels. Never use model prose as a query."""
    if (
        field_labels(question)
        or switch_prompt(question, name)
        or question.strip(" ？?。") == name
        or re.search(
            "古称|古籍记载|怎么记载|怎么描述|如何记载|如何描述|有哪些记载|"
            "配伍|相克|一起|同用|同服|比较|区别|对比|介绍|概述|产地|生长|形态|分布|花期|果期|成分|不要|不问|除了",
            question,
        )
    ):
        return []
    titles = re.findall("《([^》]*)》", question)
    if any(title not in BOOKS for title in titles):
        return []
    sources = source_labels(question)
    key = await classify(vector, question, name)
    if key == "other":
        return []
    if key in INTENT_KEYS:
        return [*sources, INTENT_KEYS[key]]
    if client is None:
        return []
    try:
        async with asyncio.timeout(INTENT_TIMEOUT_S):
            raw = await client.chat(
                [
                    {"role": "system", "content": INTENT_PROMPT},
                    {"role": "user", "content": question},
                ],
                temperature=0,
                max_tokens=INTENT_MAX_TOKENS,
                disable_thinking=True,
            )
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"intents"}:
            return []
        keys = data["intents"]
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            return []
        if "safety" in keys:
            return ["safety"]
        if len(keys) > 3 or any(k not in INTENT_KEYS for k in keys):
            return []
        labels = [
            INTENT_KEYS[k] for k in dict.fromkeys(keys) if not sources or k != "classic"
        ]
        return list(dict.fromkeys(sources + labels)) if labels else []
    except (
        RuntimeError,
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        TimeoutError,
    ):
        return []
