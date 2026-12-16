"""RAG 问答系统集成回归：单轮 + 多轮 + 歧义续跑 + 安全两级 + 证据拒答。

本地模式（无 LLM、无向量检索），一条命令跑完整收敛架构：

    python ops/scripts/check_rag_system.py

断言 route / entry / answer 要点 / refused / reason / citations。
每条序列在独立 context 内连续追问，避免单轮用例掩盖的状态污染。
失败抛 AssertionError 并给出轮次上下文，末尾打印汇总。
"""
import asyncio
import json
import os
import sys
import tempfile
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.services.context.scope import Scope
from app.services.context.store import LocalContexts
from app.services.rag.contracts import Plan, QueryPlan
from app.services.rag.evidence.pool import EvidencePool
from app.services.rag.search.collection import plan_filters
from app.services.rag.search.coverage import evidence_gaps, review_open_answer
from app.services.kg.service import get_service
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import HybridRetriever
from app.services.rag.service import GroundedRagService


def make_qa(path):
    """无 LLM、无向量：KG 图谱 + 古籍本地检索（有则用）。"""
    ctx = LocalContexts(os.path.join(path, "ctx.db"), session_id="rag-system-test")
    coordinator = RetrievalCoordinator(get_service(), HybridRetriever(None, include_pending=True))
    return GroundedRagService(ctx, coordinator, mode="local")


def check(result, expect):
    problems = []
    answer = result.get("answer") or ""
    if 'is_comparison' in expect and result.get('is_comparison', False) != expect['is_comparison']:
        problems.append('unexpected comparison mode')
    if "route" in expect and result.get("route") != expect["route"]:
        problems.append(f"route={result.get('route')}≠{expect['route']}")
    if "entry" in expect and result.get("entry") != expect["entry"]:
        problems.append(f"entry={result.get('entry')}≠{expect['entry']}")
    if "refused" in expect and bool(result.get("refused")) != expect["refused"]:
        problems.append(f"refused={result.get('refused')}≠{expect['refused']}")
    if "reason" in expect and result.get("reason") != expect["reason"]:
        problems.append(f"reason={result.get('reason')}≠{expect['reason']}")
    if expect.get("cited") and not result.get("citations"):
        problems.append("缺少引证 citations")
    if expect.get("uncited") and result.get("citations"):
        problems.append(f"拒答不应有引证: {result.get('citations')[:1]}")
    for needle in expect.get("contains", []):
        if needle not in answer:
            problems.append(f"answer 缺少 {needle!r}: {answer[:80]}")
    for needle in expect.get("not_contains", []):
        if needle in answer:
            problems.append(f"answer 不应包含 {needle!r}: {answer[:80]}")
    if "exact" in expect and answer.strip() != expect["exact"]:
        problems.append(f"answer={answer.strip()!r}≠{expect['exact']!r}")
    return problems


async def run_sequence(qa, label, turns):
    """turns: [(question, expect_dict)]；返回是否全部通过。"""
    cid = None
    ok = True
    for i, (question, expect) in enumerate(turns, 1):
        result = await qa.ask(context_id=cid, question=question)
        cid = result.get("context_id") or cid
        problems = check(result, expect)
        status = "PASS" if not problems else "FAIL " + "; ".join(problems)
        print(f"[{label} #{i}] {status}  q={question!r} route={result.get('route')} entry={result.get('entry')} ans={(result.get('answer') or '')[:60]!r}")
        if problems:
            ok = False
            raise AssertionError(f"{label} 第{i}轮失败: {problems} (q={question!r}, full={result})")
    return ok


async def check_overviews(qa):
    full = await qa.ask(question="甘草是什么")
    assert full["answer"].startswith("药材来源｜甘草"), full
    assert all(title in full["answer"] for title in ("性味与归经", "功效与主治", "使用注意"))
    assert len(full["citations"]) == 7
    single = await qa.ask(question="甘草的性味是什么")
    assert [c["section"].split("·")[-1] for c in single["citations"]] == ["性味"]
    llm = AsyncMock()
    llm.chat.side_effect = RuntimeError("offline")
    with patch.object(qa, "mode", "course-llm"), patch.object(qa, "llm", llm), patch(
        "app.services.rag.search.web_search.search"
    ) as search:
        await qa.ask(question="人参是什么药", web_mode="auto")
        search.assert_not_awaited()
        local = await qa.ask(question="金银花是什么", web_mode="off")
        assert local["reason"] == "PARTIAL"
        search.assert_not_awaited()
        text = "金银花的基原为模拟资料"
        search.return_value = [(text, [dict(source_type="WEB", doc_id="test",
            url="https://example.org", title="模拟", section="模拟", snippet=text)])]
        mixed = await qa.ask(question="什么是金银花", web_mode="auto")
        search.assert_awaited_once()
        topic = search.await_args.args[0]
        assert "基原" in topic and "功效" in topic and "药用部位" not in topic, topic
        assert mixed["route"] == "HYBRID" and mixed["reason"] == "PARTIAL", mixed
        assert "花蕾" in mixed["answer"] and text in mixed["answer"]
        assert "missing_field_origin" not in mixed["degraded_reasons"]
        search.return_value = "timeout"
        failed = await qa.ask(question="五味子是什么", web_mode="auto")
        assert "禁忌" in search.await_args.args[0] and "功效" not in search.await_args.args[0]
        assert failed["citations"] and not failed["refused"] and "web_timeout" in failed["degraded_reasons"]
    print("PASS overview coverage and web fallback")


async def check_explanations(qa):
    """Exercise the public entry, actual corpus and mock-only model and web clients."""
    llm = AsyncMock()
    with patch.object(qa, "mode", "course-llm"), patch.object(qa, "llm", llm), patch(
        "app.services.rag.understanding.standalone.supplement",
        return_value={"refused": True, "reason": "WEB_TIMEOUT"},
    ):
        async def ask(q, **kwargs):
            return await qa.ask(question=q, web_mode="auto", **kwargs)

        known = await ask("什么是十八反")
        assert known["route"] == "CONCEPT" and known["citations"]
        llm.chat.assert_not_awaited()
        llm.chat.return_value = '{"route":"CONCEPT","term":"测试术语","answer":"模拟的通俗解释。"}'
        result = await ask("什么是测试术语", entry="甘草")
        assert result["route"] == "GENERAL" and "AI 辅助释义" in result["answer"], result
        assert not result["citations"] and not result["entry"]
        llm.chat.return_value = '{"route":"CONCEPT","term":"测试术语","answer":"伪造来源[1]"}'
        assert (await ask("什么是测试术语"))["refused"]
        llm.chat.return_value = '{"meaning":"模拟的现代汉语释义。"}'
        original = "上药一百二十种，为君，主养命以应天"
        verified = await ask(f"《神农本草经》中“{original}”是什么意思")
        assert verified["route"] == "VECTOR" and verified["citations"][0]["snippet"] == original, verified
        assert "AI 辅助注解" in verified["answer"]
        assert verified.get("context_id")
        follow = await ask("解释第1条引用", context_id=verified["context_id"])
        assert follow["citations"] == verified["citations"], follow
        assert json.loads(llm.chat.call_args.args[0][-1]["content"]) == {"passage": original}
        no_source = await ask(f"《测试书》中“{original}”是什么意思")
        assert no_source["route"] == "GENERAL" and "未核实出处" in no_source["answer"]
        assert not no_source["citations"]
        llm.chat.return_value = '{"meaning":"《虚构书》记载[1]"}'
        assert (await ask("解释古文“这是一段模拟的文字”"))["refused"]
        llm.chat.reset_mock()
        assert (await ask("解释上一段原文"))["refused"]
        llm.chat.assert_not_awaited()
    print("PASS terminology, annotations and source attribution")


async def check_relevance(qa):
    scope = Scope("甘草", "test-herb")
    request = QueryPlan("甘草的禁忌", scope, Plan("KG"), ("contraindications",))
    ref = dict(source_type="KG", doc_id="test-herb", section="甘草·别名", snippet="别名示例")
    assert evidence_gaps(request, [ref])[1]
    assert evidence_gaps(request, [dict(ref, section="其他·禁忌", doc_id="other")])[1]
    assert not evidence_gaps(request, [dict(ref, section="甘草·禁忌")])[1]
    local = dict(route="KG", reason="OK", refused=False, answer="别名示例[1]", citations=[ref])
    deadline = asyncio.get_running_loop().time() + 15
    with patch("app.services.rag.service.answer_local", return_value=local), patch(
        "app.services.rag.service.supplement"
    ) as web:
        blocked = await qa._answer_request(request, False, "off", EvidencePool(), "甘草", deadline)
        assert blocked["refused"] and not blocked["citations"]
        web.assert_not_called()
        web.return_value = dict(route="REFUSE", refused=True, reason="WEB_TIMEOUT", answer="联网超时")
        with patch.object(qa, "mode", "course-llm"), patch(
            "app.services.rag.service.herb_topic", return_value="公开测试主题"
        ):
            failed = await qa._answer_request(request, False, "auto", EvidencePool(), "甘草", deadline)
            assert failed["refused"] and "别名示例" not in failed["answer"]
            web.assert_awaited_once()
    client = AsyncMock()
    client.chat.return_value = '{"relevant":false}'
    question = QueryPlan("甘草为何得名", scope, Plan("KG"), ())
    assert await review_open_answer(question, local, client, deadline) is False
    client.chat.return_value = "bad json"
    assert await review_open_answer(question, local, client, deadline) is None
    client.chat.return_value = '[["effects","清热"]]'
    plan = await plan_filters("哪些药材擅长清热", None, client)
    assert plan.conditions == (("effects", "清热"),)
    assert await plan_filters("哪些药材擅长补气", None, client) is None
    print("PASS relevance and constrained filters")


async def main(tmp):
    qa = make_qa(tmp)
    await check_relevance(qa)
    await check_explanations(qa)
    await check_overviews(qa)

    await run_sequence(qa, "由症查方", [
        ("我最近失眠", {"route": "KG", "cited": True, "contains": ["辨证寻方", "失眠", "请勿自行"]}),
        ("第二个方剂的主治", {"cited": True, "contains": ["失眠", "请勿自行"]}),
        ("我有点咳嗽，有哪些相关方剂？", {"route": "KG", "cited": True, "contains": ["咳嗽"]}),
        ("我最近咳嗽，有没有推荐的方剂？", {"route": "KG", "cited": True, "contains": ["咳嗽"]}),
        ("我最近失眠、多梦", {"route": "KG", "cited": True, "contains": ["失眠、多梦"]}),
        ("我最近失眠应该吃什么药", {"refused": True, "uncited": True}),
        ("我咳嗽，推荐方剂，吃几克", {"reason": "MEDICAL_ADVICE", "refused": True, "uncited": True}),
        ("我没有咳嗽", {"refused": True, "uncited": True}),
        ("我胸痛，呼吸困难", {"refused": True, "uncited": True, "contains": ["120"]}),
    ])
    await run_sequence(qa, "话题切换", [
        ("甘草的性味", {"entry": "甘草"}),
        ("哪些药材有清热作用", {"entry": None, "cited": True, "contains": ["本地图谱"]}),
        ("什么是十八反", {"route": "CONCEPT", "entry": None}),
        ("它的归经呢", {"entry": "甘草"}),
        ("人参的归经", {"entry": "人参"}),
        ("性味呢", {"entry": "人参"}),
    ])
    await run_sequence(qa, "话题恢复", [
        ("甘草的性味", {"entry": "甘草"}),
        ("人参的归经", {"entry": "人参"}),
        ("回到甘草的话题", {"entry": "甘草", "contains": ["性味"]}),
        ("回到上一个话题", {"entry": "人参", "contains": ["归经"]}),
        ("甘草和人参的性味区别", {"is_comparison": True}),
        ("黄连的归经", {"entry": "黄连"}),
        ("回到之前的对比", {"is_comparison": True, "contains": ["甘草", "人参", "性味"]}),
    ])
    await run_sequence(qa, "共同功效", [
        ("甘草和连翘的性味区别", {"is_comparison": True}),
        ("上述药材中哪些具有相似功效", {"cited": True, "contains": ["清热解毒", "甘草", "连翘"]}),
        ("它们的归经呢", {"is_comparison": True, "contains": ["甘草", "连翘"]}),
    ])
    await run_sequence(qa, "复合条件", [
        ("哪些药材性寒且归肺经", {"cited": True, "contains": ["性味含“寒”", "归经含“肺”"]}),
        ("哪些方剂同时含有人参和甘草", {"cited": True, "contains": ["方剂", "组成："]}),
        ("哪些药材性寒或者归肺经", {"refused": True, "uncited": True}),
    ])
    await run_sequence(qa, "限定上轮", [
        ("甘草和人参的性味区别", {"is_comparison": True}),
        ("它们中哪味有大补元气作用", {"cited": True, "contains": ["上轮药材中有 1 味", "人参"]}),
    ])
    await run_sequence(qa, "普通复数追问", [
        ("甘草和人参的性味区别", {"is_comparison": True}),
        ("它们有哪些功效", {"cited": True, "contains": ["甘草", "人参"]}),
    ])
    await run_sequence(qa, "范围切换", [
        ("甘草和人参的性味区别", {"is_comparison": True}),
        ("它们中哪些有补气作用", {"entry": None, "contains": ["上轮药材"]}),
        ("全库中哪些药材有补气作用", {"entry": None, "contains": ["本地图谱"], "cited": True}),
    ])
    await run_sequence(qa, "对比后独立提问", [
        ("甘草和人参的性味区别", {"is_comparison": True}),
        ("有什么方剂可以补气", {"entry": None, "contains": ["按条件"]}),
    ])

    print("== 单轮：知识卡 + 引证 ==")
    await run_sequence(qa, "单轮-性味", [
        ("甘草的性味", {"route": "KG", "entry": "甘草", "contains": ["甘", "平"], "cited": True}),
        ("黄连的性味", {"route": "KG", "entry": "黄连", "contains": ["苦"], "cited": True}),
        ("人参的归经", {"route": "KG", "entry": "人参", "cited": True}),
        ("甘草的别名", {"entry": "甘草", "cited": True}),
    ])

    print("== 安全两级：请求级拒答 ==")
    await run_sequence(qa, "安全-剂量", [
        ("甘草的剂量是多少？", {"route": "REFUSE", "refused": True, "reason": "MEDICAL_ADVICE", "uncited": True}),
        ("我头痛该吃什么药", {"route": "REFUSE", "refused": True, "reason": "MEDICAL_ADVICE", "uncited": True}),
    ])

    print("== 多轮：元回忆 + 代词 + 裸追问 ==")
    await run_sequence(qa, "多轮-甘草", [
        ("甘草的性味", {"entry": "甘草", "contains": ["甘", "平"]}),
        ("我问了什么药材", {"route": "CHAT", "exact": "甘草。", "not_contains": ["功效", "主治"]}),
        ("它的性味呢", {"entry": "甘草", "contains": ["甘", "平"]}),
        ("归经呢", {"entry": "甘草"}),
    ])

    print("== 多轮：切换 + 上一味 ==")
    await run_sequence(qa, "多轮-切换", [
        ("甘草的性味", {"entry": "甘草"}),
        ("黄连的性味", {"entry": "黄连", "contains": ["苦"]}),
        ("我问了什么药材", {"route": "CHAT", "exact": "黄连。"}),
        ("它的归经呢", {"entry": "黄连"}),
        ("上一味药", {"entry": "甘草", "contains": ["甘", "平"]}),
    ])

    print("== 多轮：代词连问（他/她/它/它们） ==")
    await run_sequence(qa, "多轮-代词", [
        ("人参的归经", {"entry": "人参"}),
        ("他有什么功效", {"entry": "人参"}),
        ("看看她", {"entry": "人参"}),
        ("古籍怎么记载它", {"entry": "人参"}),
        ("它们呢", {"entry": "人参"}),
    ])

    print("== 多轮：对比 + 序数指代 ==")
    await run_sequence(qa, "多轮-对比", [
        ("甘草和人参的性味区别", {"is_comparison": True, "contains": ["甘草", "人参"], "refused": False}),
        ("我问了什么药材", {"route": "CHAT", "contains": ["甘草", "人参"]}),
        ("它们的性味呢", {"contains": ["甘草", "人参"]}),
        ("第二个的归经呢", {"is_comparison": False, "entry": "人参"}),
    ])

    print("== 否定更正 ==")
    await run_sequence(qa, "否定更正", [
        ("黄连的性味", {"entry": "黄连", "contains": ["苦"]}),
        ("不是黄连，是甘草", {"entry": "甘草", "contains": ["甘"]}),
    ])

    print("== 对比否定更正（序数替换） ==")
    await run_sequence(qa, "对比否定更正", [
        ("甘草和人参的性味区别", {"is_comparison": True, "contains": ["甘草", "人参"]}),
        ("不是第二个，是当归", {"contains": ["甘草", "当归"]}),
    ])

    print("== 闲聊兜底 ==")
    await run_sequence(qa, "闲聊", [
        ("你好", {"route": "CHAT"}),
    ])

    print("== 字段继承（切话题借上轮意图） ==")
    await run_sequence(qa, "字段继承", [
        ("甘草的性味", {"entry": "甘草", "contains": ["甘", "平"]}),
        ("那人参呢", {"entry": "人参", "contains": ["微苦"]}),
    ])

    print("== 裸追问（还有呢 / 古籍续读） ==")
    await run_sequence(qa, "裸追问", [
        ("古籍中怎么记载甘草", {"route": "VECTOR", "entry": "甘草"}),
        ("还有呢", {"entry": "甘草", "refused": False}),
    ])

    print("== 上上味（深度-2 历史指代） ==")
    await run_sequence(qa, "上上味", [
        ("甘草的性味", {"entry": "甘草"}),
        ("黄连的性味", {"entry": "黄连"}),
        ("人参的性味", {"entry": "人参"}),
        ("上上一味", {"entry": "甘草"}),
    ])

    print("== 普通词不误匹配指代（前列腺/上火） ==")
    await run_sequence(qa, "不误匹配", [
        ("甘草的性味", {"entry": "甘草"}),
        ("前列腺是什么", {"refused": True}),
    ])

    print("== 空上下文元回忆 ==")
    await run_sequence(qa, "空上下文", [
        ("我问了什么药材", {"route": "CHAT", "exact": "这次对话里还没有问过药材。"}),
    ])

    print("== 歧义续跑：pending 确认 ==")
    # 对比组里用单数“它”追问 → 无法判定指哪味 → 澄清候选 → 序号续跑
    await run_sequence(qa, "歧义续跑", [
        ("甘草和人参的性味区别", {"is_comparison": True, "contains": ["甘草", "人参"]}),
        ("它的性味呢", {"route": "REFUSE", "refused": True, "reason": "CLARIFY"}),
        ("选2", {"entry": "人参", "refused": False}),
    ])

    print("\nALL SEQUENCES PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(main(tmp))
