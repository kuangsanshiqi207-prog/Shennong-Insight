"""Offline checks for field coverage, query isolation and classical continuation."""
import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.services.context.scope import Scope
from app.services.context.store import LocalContexts
from app.services.kg.service import get_service
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import HybridRetriever
from app.services.rag.service import GroundedRagService
from app.services.rag.understanding.entities import EntityIndex


async def fields():
    card = dict(name="模拟甲", herb_id="test", nature="模拟性味")
    kg = SimpleNamespace(get_card=AsyncMock(return_value=card))
    co = RetrievalCoordinator(kg, None)
    co._entity_index = EntityIndex({"模拟甲": "test"}, {})
    model = SimpleNamespace(chat=AsyncMock(return_value=""))
    qa = GroundedRagService(None, co, model, mode="course-llm")
    q = "模拟甲的性味和归经"
    url = "https://www.example.edu.cn/test"
    ref = dict(source_type="WEB", doc_id=url, url=url, title="模拟来源", section="示例",
               snippet="联网回答对应片段（模型概述）：模拟甲的归经为测试字段")
    with patch("app.services.rag.search.web_search.search", return_value=[("模拟甲的归经为测试字段", [ref])]) as search:
        local = await qa.ask(question=q)
        assert local["reason"] == "PARTIAL" and "模拟性味" in local["answer"] and "归经" in local["answer"], local
        kg.get_card.assert_awaited_once()
        search.assert_not_awaited()
        enriched = await qa.ask(question=q, web_mode="auto")
        search.assert_awaited_once()
        topic = search.await_args.args[0]
        assert "归经" in topic and "性味" not in topic, topic
        assert enriched["route"] == "HYBRID" and enriched["reason"] != "PARTIAL", enriched
        assert [c["source_type"] for c in enriched["citations"]] == ["KG", "WEB"]
        assert "[1]" in enriched["answer"] and "[2]" in enriched["answer"]
        search.return_value = "timeout"
        partial = await qa.ask(question=q, web_mode="auto")
        assert partial["reason"] == "PARTIAL" and "模拟性味" in partial["answer"]
        assert "web_timeout" in partial["degraded_reasons"] and len(partial["citations"]) == 1
        search.reset_mock()
        # Complete local fields and pharmacopoeia-scoped questions stay local;
        # a missing toxicity field is educational knowledge, so it may supplement.
        for text, expect_web in (
            ("模拟甲的性味", False),
            ("模拟甲的性味和毒性", True),
            ("药典里模拟甲的性味和归经", False),
            ("模拟甲的剂量", False),
        ):
            search.reset_mock()
            await qa.ask(question=text, web_mode="auto")
            assert (search.await_count > 0) == expect_web, text


async def isolation():
    async def search(query, **kwargs):
        if kwargs["book"] == "本草纲目":
            return []
        return [{"chunk_id": "other-book"}]
    kg = SimpleNamespace(get_card=AsyncMock(return_value=dict(herb_id="id", name="模拟甲")))
    co = RetrievalCoordinator(kg, SimpleNamespace(search=search))
    scope = Scope("模拟甲", "id", ("模拟甲",))
    first, second = await asyncio.gather(
        co.retrieve("《本草纲目》和《神农本草经》的记载", scope),
        co.retrieve("《神农本草经》的记载", scope),
    )
    assert first["missing_books"] == ["本草纲目"] and not second["missing_books"]
    assert not (await co.retrieve("性味", scope)).get("missing_books")


async def continuation():
    co = RetrievalCoordinator(get_service(), HybridRetriever(None, include_pending=True))
    qa = GroundedRagService(None, co, mode="local")
    for question, required in (
        ("古籍中怎么记载甘草的禁忌", ("反大戟", "相反", "禁用", "忌猪肉", "勿食")),
        ("甘草古籍里的注意事项", ("反大戟", "相反", "禁用", "忌猪肉", "勿食")),
        ("《本草纲目》中甘草的配伍禁忌", ("反大戟", "相反")),
        ("古籍中的甘草归经", ("经",)),
        ("古书里甘草有毒吗", ("无毒",)),
    ):
        row = await qa.ask(question=question)
        assert row["route"] == "VECTOR" and row["citations"], row
        assert not any(term in row["answer"] for term in ("一名", "释名", "水莨菪", "畏人", r"\n")), row
        for ref in row["citations"]:
            assert any(word in ref["snippet"] for word in required), ref
            if "本草纲目" in question:
                assert ref["title"] == "本草纲目", ref
    row = await qa.ask(question="《神农本草经》甘草的禁忌")
    assert row["refused"] and not row["citations"] and "禁忌" in row["answer"], row
    with tempfile.TemporaryDirectory(dir="ops/data") as folder:
        store = LocalContexts(Path(folder) / "continuation.db", "offline")
        qa = GroundedRagService(store, co, mode="local")
        for q in ("甘草的别名", "《本草纲目》中甘草的记载"):
            cid = None
            seen = set()
            for question in (q, "还有呢", "还有吗"):
                row = await qa.ask(cid, question)
                cid = row["context_id"]
                chunks = {r["chunk_id"] for r in row["citations"]}
                assert chunks and not (seen & chunks), row
                seen.update(chunks)
                if "《" in q:
                    assert all(r["title"] == "本草纲目" for r in row["citations"])
            assert (await qa.ask(cid, "那人参的性味呢"))["entry"] == "人参"


async def main():
    await fields()
    await isolation()
    await continuation()
    print("PASS partial fields, scoped web supplements, book isolation and non-repeating chunks")


if __name__ == "__main__":
    asyncio.run(main())
