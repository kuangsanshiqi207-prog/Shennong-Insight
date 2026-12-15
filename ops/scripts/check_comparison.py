"""Offline checks using the project KG and no language model requests."""
import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.services.context.store import LocalContexts
from app.services.kg.service import get_service
from app.services.rag.entities import EntityIndex, resolve_turn_scope
from app.services.rag.comparison import combine, comparison
from app.services.rag.coordinator import RetrievalCoordinator
from app.services.rag.describe import identify
from app.services.rag.intent import subqueries
from app.services.rag.retrieval import HybridRetriever
from app.services.rag.service import GroundedRagService


async def check():
    description = "药材呈圆柱形，红棕色，有纵皱纹，是什么药？"
    node = dict(id="test-herb", identification=description, source="测试图谱")
    repo = SimpleNamespace(herb_by_name={"模拟药材": node})
    graph = SimpleNamespace(kg=SimpleNamespace(_repo=repo))
    assert identify(description, None, graph)["reason"] == "SOURCE_UNAVAILABLE"
    node["appearance"] = "圆柱形，红棕色，有纵皱纹。"
    match = identify(description, None, graph)
    assert match["matches"] == ["模拟药材"]
    ref = match["citations"][0]
    assert ref["source_type"] == "KG" and ref["title"] == "测试图谱"
    assert ref["doc_id"] == "kg:herb:test-herb" and "红棕色" in ref["snippet"]
    index = EntityIndex({"草药": None, "甲药": None, "乙药": None},
                        {"新草药": {"甲药"}, "同名草药": {"甲药", "乙药"}})
    fake = SimpleNamespace(_entity_index=index)
    assert resolve_turn_scope("新草药的别名", fake)[0].name == "甲药"
    for q in ("同名草药", ""):
        scope, candidates = resolve_turn_scope(q, fake, entry_hint="同名草药")
        assert scope is None and set(candidates) == {"甲药", "乙药"}
    assert resolve_turn_scope("", fake, entry_hint="未登记药名") == (None, [])
    coordinator = RetrievalCoordinator(get_service(), None)
    service = GroundedRagService(None, coordinator, mode="local")
    for q in ("甘草和人参一起用吗", "甘草和人参配伍", "甘草的性味和归经"):
        assert comparison(q, coordinator) is None
    pair = await service.ask(question="甘草和人参有什么区别？")
    assert pair["matches"] == ["甘草", "人参"] and len(pair["citations"]) >= 2
    triple = await service.ask(question="甘草、当归和人参的归经")
    assert len(triple["citations"]) == 3
    for i, name in enumerate(["甘草", "当归", "人参"], 1):
        line = triple["answer"].split("\n\n")[i-1]
        assert name in line and f"[{i}]" in line and "功效" not in line
    unknown = await service.ask(question="人参和未收录甲有什么区别")
    assert unknown["refused"] and "未收录甲" in unknown["answer"]
    partial = combine([("甘草", {}), ("人参", dict(answer="模拟[1]", citations=[dict(source_type="KG")]))])
    assert partial["reason"] == "PARTIAL" and "缺少" in partial["answer"]
    assert not subqueries("《本草纲目》中人参的别名和功效", "人参")
    assert not subqueries("甘草和人参的配伍禁忌和功效", "人参")
    coordinator = RetrievalCoordinator(get_service(), HybridRetriever(None, include_pending=True))
    service = GroundedRagService(None, coordinator, mode="local")
    multi = await service.ask(question="人参有什么功效、有哪些别名、能组成哪些方剂？")
    both = await service.ask(question="甘草和人参的功效和别名")
    assert both["route"] == "HYBRID" and all(
        term in both["answer"] for term in ("补脾益气", "大补元气", "蜜草", "鬼盖")
    ), both
    separate = await service.ask(question="甘草的功效和人参的归经")
    assert separate["matches"] == ["甘草", "人参"]
    assert "甘草｜功效" in separate["answer"] and "人参｜归经" in separate["answer"]
    assert (await service.ask(question="甘草的别名和未收录甲的功效"))["reason"] == "CLARIFY"
    assert resolve_turn_scope("消息灵通是什么意思", coordinator) == (None, [])
    assert multi["route"] == "HYBRID" and multi["reason"] == "OK", multi
    assert all(label in multi["answer"] for label in ("功效：", "别名｜", "相关方剂｜"))
    assert all(f"[{i+1}]" in multi["answer"] for i in range(len(multi["citations"])))
    mixed = await service.ask(question="人参的功效和甘草的别名")
    assert mixed["matches"] == ["人参", "甘草"] and "蜜草" in mixed["answer"], mixed
    model = SimpleNamespace(chat=AsyncMock(return_value='{"intents":["effects","alias"]}'))
    routed = GroundedRagService(None, coordinator, llm=model, mode="course-llm")
    with tempfile.TemporaryDirectory(dir="ops/data") as folder:
        contexts = LocalContexts(Path(folder) / "test.sqlite3", "offline-test")
        dialog = GroundedRagService(contexts, coordinator, llm=model, mode="course-llm")
        natural = await dialog.ask(question="甘草能派上啥用场，老百姓还管它叫啥？")
        assert "蜜草" in natural["answer"] and "功效" in natural["answer"], natural
        follow = await dialog.ask(natural["context_id"], "那人参呢？")
        assert follow["entry"] == "人参" and "别名｜" in follow["answer"] and "功效：" in follow["answer"]
        assert "蜜草" not in follow["answer"]
    # One intent request, two synthesis attempts. Invalid drafts retain local answers.
    assert model.chat.await_count == 3
    assert "fusion_fallback" in follow["degraded_reasons"]
    with patch.object(routed, "answer_scope", return_value=dict(multi)) as retrieve:
        model.chat.reset_mock()
        await routed.ask(question="人参的性味和归经")
        model.chat.assert_not_awaited()
        q = "人参一般咋收着才好？"
        model.chat.return_value = '{"intents":["storage"]}'
        await routed.ask(question=q)
        assert retrieve.await_args.args[1] == "人参的贮藏"
        for invalid in ("", '{"intents":["伪造药名"]}', '{"intents":["effects"],"answer":"伪造内容"}'):
            model.chat.return_value = invalid
            await routed.ask(question=q)
            assert retrieve.await_args.args[1] == q
        model.chat.side_effect = TimeoutError
        await routed.ask(question=q)
        assert retrieve.await_args.args[1] == q
        model.chat.side_effect = None
        model.chat.return_value = '{"intents":["safety"]}'
        retrieve.reset_mock()
        assert (await routed.ask(question=q))["reason"] == "MEDICAL_ADVICE"
        retrieve.assert_not_awaited()
    async def empty(*args, **kwargs):
        return []
    coordinator.retriever.search = empty
    partial = await service.ask(question="甘草的功效和别名")
    assert partial["reason"] == "PARTIAL" and "功效：" in partial["answer"]
    assert "别名缺少" in partial["answer"] and "比较" not in partial["answer"]
    print("PASS comparison and multiple intents")


if __name__ == "__main__":
    asyncio.run(check())
