"""Offline evidence grouping, deduplication, source disagreement and web handoff."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.services.context.scope import Scope
from app.services.rag.evidence.conflicts import opposing_descriptions
from app.services.rag.evidence.pool import WEB_PREFIX, EvidencePool
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.service import GroundedRagService
from app.services.rag.understanding.entities import EntityIndex


def selection():
    pool = EvidencePool()
    row = dict(source_type="VECTOR", doc_id="a", chunk_id="a1", section="甲篇",
               title="示例古籍", text="【释名】甲名。另有无关的段落。")
    pool.add("示例甲", "别名", "示例甲的别名", [
        row, dict(row, text="【释名】甲 名。", chunk_id="a2"),
        dict(row, text="【主治】无关资料。"), dict(row, doc_id="b", title="另一部书"),
    ])
    assert len(pool.select()) == 2
    assert all(r["text"] == "【释名】甲名。" for r in pool.select())
    for i in range(8):
        pool.add("示例甲", "别名", "别名", [dict(row, doc_id=str(i))])
    pool.add("示例乙", "别名", "别名", [dict(row, text="【释名】乙名。")])
    selected = pool.select()
    assert len(selected) == 5 and selected[1]["subject"] == "示例乙"
    assert not opposing_descriptions("示例甲", [
        dict(row, subject="示例乙", text="【气味】甘，温。"),
        dict(row, subject="示例甲", text="【气味】甘，寒。", doc_id="b"),
    ])


async def contrasts():
    source = dict(doc_id="b", chunk_id="s", title="本草纲目", section="示例甲",
                  text="【气味】甘，温。", license="授权")
    data = dict(reason="RETRIEVED", preview=False,
                facts=[dict(herb_id="mock", name="示例甲", nature="甘，寒")], passages=[source])
    coordinator = SimpleNamespace(retrieve=AsyncMock(return_value=data), retriever=None)
    model = SimpleNamespace(chat=AsyncMock())
    qa = GroundedRagService(None, coordinator, model, mode="course-llm")
    result = await qa.answer_scope(Scope("示例甲", "mock", ("示例甲",)), "药典与《本草纲目》的性味")
    model.chat.assert_not_awaited()
    assert "source_disagreement" in result["degraded_reasons"]
    assert result["reason"] == "PARTIAL" and "记载有差异" in result["answer"]
    assert len(result["citations"]) == 2 and all(f"[{i}]" in result["answer"] for i in (1, 2))
    assert result["answer"].count("甘，温") == 1


async def web_handoff():
    card = dict(name="模拟甲", herb_id="test", nature="模拟性味")
    co = RetrievalCoordinator(SimpleNamespace(get_card=AsyncMock(return_value=card)), None)
    co._entity_index = EntityIndex({"模拟甲": "test"}, {})
    url = "https://www.example.edu.cn/test"
    text = "模拟甲的归经为测试字段"
    ref = dict(source_type="WEB", doc_id=url, url=url, title="模拟资料",
               section="示例", snippet=WEB_PREFIX + text)

    def draft(messages, **kwargs):
        sources = json.loads(messages[-1]["content"])["sources"]
        assert {r["aspect"] for r in sources} == {"性味", "归经"}
        assert url not in str(messages)
        return json.dumps({"paragraphs": [
            {"text": ("联网资料概述：" if r["source_type"] == "WEB" else "") + r["text"] + "。",
             "refs": [{"id": r["id"], "quote": r["text"]}]} for r in sources
        ]})

    model = SimpleNamespace(chat=AsyncMock(side_effect=draft))
    qa = GroundedRagService(None, co, model, mode="course-llm")
    with patch("app.services.rag.search.web_search.search", return_value=[(text, [ref])]):
        result = await qa.ask(question="模拟甲的性味和归经", web_mode="auto")
    model.chat.assert_awaited_once()
    assert "fusion_fallback" not in result["degraded_reasons"], result
    assert result["route"] == "HYBRID" and result["citations"][1]["url"] == url


async def main():
    selection()
    await contrasts()
    await web_handoff()
    print("PASS grouping, bounded selection, source disagreement, single web synthesis")


if __name__ == "__main__":
    asyncio.run(main())
