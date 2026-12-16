"""Offline checks using the project KG and no language model requests."""
import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.services.context.store import LocalContexts
from app.services.kg.service import get_service
from app.services.rag.generation.fusion import combine
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import HybridRetriever
from app.services.rag.service import GroundedRagService
from app.services.rag.understanding.comparison import comparison
from app.services.rag.understanding.describe import identify
from app.services.rag.understanding.entities import EntityIndex, resolve_turn_scope
from app.services.rag.understanding.fields import subqueries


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
    blocks = pair["answer"].split("\n\n")
    assert [b.splitlines()[0] for b in blocks] == [
        "功效", "主治", "性味", "归经", "药用部位", "基原"
    ], pair["answer"]
    for i, block in enumerate(blocks):
        field, left, right = block.splitlines()
        for j, (name, line) in enumerate(zip(pair["matches"], (left, right))):
            n = 2 * i + j
            assert line.startswith(name + "：") and line.endswith(f"[{n+1}]")
            assert pair["citations"][n]["section"].endswith(name + "·" + field)
    focused = await service.ask(question="甘草和人参的归经有什么区别")
    assert len(focused["citations"]) == 2 and "主治" not in focused["answer"]
    other = await service.ask(question="比较一下人参和党参")
    assert other["answer"].startswith("功效\n人参：") and "\n党参：" in other["answer"]
    assert "药用部位\n" in other["answer"]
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
    assert "甘草的传统功效" in separate["answer"] and "人参的归经" in separate["answer"]
    assert (await service.ask(question="甘草的别名和未收录甲的功效"))["reason"] == "CLARIFY"
    assert resolve_turn_scope("消息灵通是什么意思", coordinator) == (None, [])
    assert multi["route"] == "HYBRID" and multi["reason"] == "OK", multi
    assert all(label in multi["answer"] for label in ("人参的传统功效", "人参的别名", "与人参相关的方剂"))
    assert all(f"[{i+1}]" in multi["answer"] for i in range(len(multi["citations"])))
    mixed = await service.ask(question="人参的功效和甘草的别名")
    assert mixed["matches"] == ["人参", "甘草"] and "蜜草" in mixed["answer"], mixed
    model = SimpleNamespace(chat=AsyncMock(return_value='{"intents":["effects","alias"]}'))
    routed = GroundedRagService(None, coordinator, llm=model, mode="course-llm")
    with tempfile.TemporaryDirectory(dir="ops/data") as folder:
        contexts = LocalContexts(Path(folder) / "test.sqlite3", "offline-test")
        local = GroundedRagService(contexts, coordinator, mode="local")
        first = await local.ask(question="甘草的归经")
        current = first["context_id"]
        assert (await local.ask(current, "上一个药材的功效"))["reason"] == "CLARIFY"
        await local.ask(current, "甘草的归经")
        fixed = await local.ask(current, "不是甘草，是人参")
        assert fixed["entry"] == "人参" and "归经" in fixed["answer"] and "功效" not in fixed["answer"]
        for q in ("它的别称呢", "人参还有哪些叫法", "它还有什么名字"):
            aliases = await local.ask(current, q)
            assert aliases["route"] == "VECTOR" and "鬼盖" in aliases["answer"] and aliases["citations"]
        back = await local.ask(current, "上一个药材的别名呢")
        assert back["entry"] == "甘草" and "蜜草" in back["answer"]
        changed = await local.ask(current, "不是甘草，是人参的性味")
        assert changed["entry"] == "人参" and "性味" in changed["answer"]
        assert (await local.ask(current, "不是人参，是不存在甲"))["reason"] == "CLARIFY"
        assert (await local.ask(current, "不是人参，是甘草的剂量"))["reason"] == "MEDICAL_ADVICE"
        assert (await local.ask(current, "第二个的归经"))["reason"] == "CLARIFY"

        start = await local.ask(question="当归的功效")
        cid = start["context_id"]
        await local.ask(cid, "甘草和人参有什么区别")
        await local.ask(cid, "你好")
        choice = await local.ask(cid, "它的别名呢", entry="当归")
        assert choice["candidates"] == ["甘草", "人参"] and "_pending" not in choice
        await local.ask(cid, "谢谢")
        resumed = await local.ask(cid, "第二个")
        assert resumed["entry"] == "人参" and "鬼盖" in resumed["answer"]
        records = await contexts.history(cid)
        assert len(records) == 6 and records[-1]["question"] == "第二个"
        assert "_pending" not in records[-1]["result"]
        again = await local.ask(cid, "那甘草呢")
        assert again["entry"] == "甘草" and "蜜草" in again["answer"]
        await local.ask(cid, "神草的功效")
        switched = await local.ask(cid, "当归的性味")
        assert switched["entry"] == "当归" and "_pending" not in (await contexts.history(cid))[-1]["result"]
        await local.ask(cid, "神草的功效")
        refused = await local.ask(cid, "选1，我应该吃多少克？")
        assert refused["reason"] == "MEDICAL_ADVICE" and "_pending" not in (await contexts.history(cid))[-1]["result"]
        await local.ask(cid, "神草的功效")
        for _ in range(2):
            await local.ask(cid, "你好")
        assert "_pending" not in (await contexts.history(cid))[-1]["result"]

        dialog = GroundedRagService(contexts, coordinator, llm=model, mode="course-llm")
        natural = await dialog.ask(question="甘草能派上啥用场，老百姓还管它叫啥？")
        assert "蜜草" in natural["answer"] and "功效" in natural["answer"], natural
        follow = await dialog.ask(natural["context_id"], "那人参呢？")
        assert follow["entry"] == "人参" and "人参的别名" in follow["answer"] and "人参的传统功效" in follow["answer"]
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
    assert partial["reason"] == "PARTIAL" and "甘草的传统功效" in partial["answer"]
    assert "别名缺少" in partial["answer"] and "比较" not in partial["answer"]
    print("PASS comparison and multiple intents")


if __name__ == "__main__":
    asyncio.run(check())
