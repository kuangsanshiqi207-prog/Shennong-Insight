"""RAG 问答系统集成回归：单轮 + 多轮 + 歧义续跑 + 安全两级 + 证据拒答。

本地模式（无 LLM、无向量检索），一条命令跑完整收敛架构：

    python ops/scripts/check_rag_system.py

断言 route / entry / answer 要点 / refused / reason / citations。
每条序列在独立 context 内连续追问，避免单轮用例掩盖的状态污染。
失败抛 AssertionError 并给出轮次上下文，末尾打印汇总。
"""
import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.services.context.store import LocalContexts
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


async def main(tmp):
    qa = make_qa(tmp)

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
        ("甘草和人参的性味区别", {"contains": ["甘草", "人参"], "refused": False}),
        ("我问了什么药材", {"route": "CHAT", "contains": ["甘草", "人参"]}),
        ("它们的性味呢", {"contains": ["甘草", "人参"]}),
        ("第二个的归经呢", {"entry": "人参"}),
    ])

    print("== 否定更正 ==")
    await run_sequence(qa, "否定更正", [
        ("黄连的性味", {"entry": "黄连", "contains": ["苦"]}),
        ("不是黄连，是甘草", {"entry": "甘草", "contains": ["甘"]}),
    ])

    print("== 对比否定更正（序数替换） ==")
    await run_sequence(qa, "对比否定更正", [
        ("甘草和人参的性味区别", {"contains": ["甘草", "人参"]}),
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
        ("甘草和人参的性味区别", {"contains": ["甘草", "人参"]}),
        ("它的性味呢", {"route": "REFUSE", "refused": True, "reason": "CLARIFY"}),
        ("选2", {"entry": "人参", "refused": False}),
    ])

    print("\nALL SEQUENCES PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(main(tmp))
