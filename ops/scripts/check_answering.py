"""Offline checks of prompts, extract attribution, aliases and retry visibility."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.services.context.scope import Scope
from app.services.rag.contracts import Plan
from app.services.rag.generation.templates import prompt
from app.services.rag.service import GroundedRagService
from app.services.rag.validation.citation import validate


def passage(key, text):
    return dict(doc_id=key, chunk_id=key, title="示例古籍", section="示例甲", text=text, license="授权")


async def check():
    for name in ("answer", "fusion", "conversation", "intent"):
        assert prompt(name)
    data = dict(reason="RETRIEVED", preview=False, facts=[], passages=[])
    co = SimpleNamespace(retrieve=AsyncMock(return_value=data), retriever=None)
    scope = Scope("示例甲", "test", ("示例甲",))
    llm = SimpleNamespace(chat=AsyncMock())
    qa = GroundedRagService(None, co, llm, mode="course-llm")
    data["passages"] = [passage("a", "【主治】其他资料。")]
    missing = await qa.answer_scope(scope, "示例甲的别名")
    assert missing["refused"] and not missing["citations"]
    llm.chat.assert_not_awaited()

    text = "【释名】 名（注。见下）、甲名（甲书）、乙名（乙书）。【主治】其他记录。"
    data["passages"] = [passage("a", text)]
    llm.chat.side_effect = TimeoutError
    local = await qa.answer_scope(scope, "示例甲的别名")
    assert "甲名、乙名" in local["answer"] and "其他记录" not in local["answer"]
    assert local["citations"][0]["snippet"] == text.split("【主治】")[0]
    assert "llm_timeout_local_excerpts" in local["degraded_reasons"]

    llm.chat.reset_mock()
    llm.chat.side_effect = None
    draft = json.dumps(dict(paragraphs=[dict(text="别名为乙名。", refs=[dict(id=1, quote="乙名")])]))
    llm.chat.return_value = "```json\n" + draft + "\n```"
    answer = await qa.answer_scope(scope, "示例甲的别名")
    assert answer["answer"] == "别名为乙名。[1]", answer
    llm.chat.assert_awaited_once()

    record = dict(source_type="VECTOR", **passage("a", "甲" * 181 + "乙名"))
    try:
        validate(draft, [record], Plan("VECTOR"), visible_chars=180)
    except ValueError as exc:
        assert str(exc) == "Invalid reference"
    else:
        raise AssertionError("Quote outside retry window accepted")

    data["passages"] = [passage("a", "【释名】甲名（注。又见乙书）。"),
                        dict(passage("b", "【气味】第二段资料。"), title="另一古籍")]
    qa.mode = "local"
    result = await qa.answer_scope(scope, "示例甲的古籍记载")
    assert "又见乙书）。”[1]" in result["answer"] and "第二段资料。”[2]" in result["answer"], result
    print("PASS prompt loading, relevant aliases, exact local marks, fenced JSON, retry quote bounds")


if __name__ == "__main__":
    asyncio.run(check())
