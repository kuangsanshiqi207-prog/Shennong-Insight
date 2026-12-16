"""连续多轮对话序列回归：元回忆、代词、切换、对比、性状回退、拍照上下文。

每条序列在独立 context 内连续追问，断言每轮 route/entry/answer 要点，
避免单轮用例掩盖的状态污染（如元问答改写成完整介绍、代词绑错药）。
本地模式（无 LLM）运行。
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


async def run_sequence(qa, label, turns):
    """turns: [(question, expect_dict)]；expect 支持 route/entry/contains/not_contains/refused。"""
    cid = entry = None
    for i, (question, expect) in enumerate(turns, 1):
        result = await qa.ask(context_id=cid, question=question, entry=entry if expect.get("web") else None)
        entry = result.get("entry") or entry
        cid = result.get("context_id") or cid
        answer = result.get("answer") or ""
        problems = []
        if "subjects" in expect:
            assert result.get("is_comparison") and result["matches"] == expect["subjects"], result
            assert len({ref["doc_id"] for ref in result["citations"]}) >= len(expect["subjects"]), result
        if "route" in expect and result.get("route") != expect["route"]:
            problems.append(f"route={result.get('route')}≠{expect['route']}")
        if "entry" in expect and result.get("entry") != expect["entry"]:
            problems.append(f"entry={result.get('entry')}≠{expect['entry']}")
        if "refused" in expect and bool(result.get("refused")) != expect["refused"]:
            problems.append(f"refused={result.get('refused')}≠{expect['refused']}")
        for needle in expect.get("contains", []):
            if needle not in answer:
                problems.append(f"answer 缺少 {needle!r}: {answer[:80]}")
        for needle in expect.get("not_contains", []):
            if needle in answer:
                problems.append(f"answer 不应包含 {needle!r}: {answer[:80]}")
        if "exact" in expect and answer.strip() != expect["exact"]:
            problems.append(f"answer={answer.strip()!r}≠{expect['exact']!r}")
        status = "PASS" if not problems else "FAIL " + "; ".join(problems)
        print(f"[{label} #{i}] {status}  q={question!r} route={result.get('route')} entry={result.get('entry')} ans={answer[:70]!r}")
        if problems:
            raise AssertionError(f"{label} 第{i}轮失败: {problems} (q={question!r}, full={result})")


async def main(tmp):
    ctx = LocalContexts(os.path.join(tmp, "ctx.db"), session_id="seq-test")
    qa = GroundedRagService(
        ctx,
        RetrievalCoordinator(get_service(), HybridRetriever(None, include_pending=True)),
        mode="local",
    )

    await run_sequence(qa, "连续单查再比较", [
        ("甘草适合什么时候采摘", {"entry": "甘草", "web": True}),
        ("五味子采摘", {"entry": "五味子", "web": True}),
        ("两个药材对比", {"subjects": ["甘草", "五味子"], "contains": ["采收", "甘草", "五味子"],
                     "not_contains": ["主治"], "web": True}),
        ("第二个的归经呢", {"entry": "五味子", "web": True}),
    ])
    await run_sequence(qa, "指定字段优先", [
        ("黄连的归经", {"entry": "黄连"}),
        ("人参的归经", {"entry": "人参"}),
        ("比较一下这两味药材的性味", {"subjects": ["黄连", "人参"], "contains": ["性味"]}),
    ])
    await run_sequence(qa, "缺少比较对象", [
        ("甘草的性味", {"entry": "甘草"}),
        ("它的归经", {"entry": "甘草"}),
        ("两者有什么区别", {"refused": True, "not_contains": ["功效包括"]}),
    ])
    await run_sequence(qa, "三个不同对象", [
        ("黄连的归经", {"entry": "黄连"}),
        ("人参的归经", {"entry": "人参"}),
        ("甘草的归经", {"entry": "甘草"}),
        ("这三个药材对比一下", {"subjects": ["黄连", "人参", "甘草"], "contains": ["归经"]}),
    ])

    # 1. 单味：问性味 → 元回忆只报药名 → 性状回退古籍 → 性味追问
    await run_sequence(qa, "单味甘草", [
        ("甘草的性味", {"route": "KG", "entry": "甘草", "contains": ["甘", "平"]}),
        ("我问了什么药材", {"route": "CHAT", "exact": "甘草。", "not_contains": ["功效", "主治", "性味为"]}),
        ("刚才问的是哪味药？", {"route": "CHAT", "exact": "甘草。"}),
        ("甘草的性状", {"entry": "甘草", "contains": ["叶如"]}),  # 古籍形态原文（本草图经叶如槐叶）
        ("它的性味呢", {"entry": "甘草", "contains": ["甘", "平"]}),
        ("介绍一下它", {"entry": "甘草", "not_contains": ["人参"]}),
    ])

    # 2. 切换药材：元回忆应跟随当前药，而非首个药
    await run_sequence(qa, "切换", [
        ("甘草的性味", {"entry": "甘草"}),
        ("黄连的性味", {"entry": "黄连"}),
        ("我问了什么药材", {"route": "CHAT", "exact": "黄连。"}),
        ("它的归经呢", {"entry": "黄连"}),
        ("上一味药", {"entry": "甘草", "contains": ["甘", "平"]}),
    ])

    # 3. 对比：元回忆报两味；序数/代词指对位
    await run_sequence(qa, "对比甘草人参", [
        ("甘草和人参的性味区别", {"contains": ["甘草", "人参"]}),
        ("我问了什么药材", {"route": "CHAT", "contains": ["甘草", "人参"], "not_contains": ["甘、微苦"]}),
        ("它们的性味呢", {"contains": ["甘草", "人参"]}),
        ("第二个的归经呢", {"entry": "人参"}),
    ])

    # 4. 纯代词连问（他/她/它/它们）
    await run_sequence(qa, "代词", [
        ("人参的归经", {"entry": "人参"}),
        ("他有什么功效", {"entry": "人参"}),
        ("看看她", {"entry": "人参"}),
        ("古籍怎么记载它", {"entry": "人参"}),
        ("它们呢", {"entry": "人参"}),
    ])

    # 5. 性状：图谱无字段回退古籍；显式古籍/书名限定
    await run_sequence(qa, "性状", [
        ("甘草的性状", {"refused": False, "contains": ["叶"]}),
        ("古籍中甘草的性状", {"route": "VECTOR", "refused": False, "contains": ["叶"]}),
        ("《本草纲目》中甘草的性状", {"route": "VECTOR", "refused": False, "contains": ["叶"]}),
        ("人参的性状", {"refused": False}),
        ("我问了什么药材", {"route": "CHAT", "exact": "人参。"}),
    ])

    # 6. 元问答后继续追问：状态不被污染（短答不应改变当前药）
    await run_sequence(qa, "元问答不污染", [
        ("黄连的性味", {"entry": "黄连", "contains": ["苦"]}),
        ("我问了什么药材", {"route": "CHAT", "exact": "黄连。"}),
        ("它的别名呢", {"entry": "黄连"}),
        ("我刚才问的是什么", {"route": "CHAT", "exact": "黄连。"}),
        ("它的禁忌呢", {"entry": "黄连"}),
    ])

    # 7. 无上下文元问答 + 首问纠正
    await run_sequence(qa, "空上下文", [
        ("我问了什么药材", {"route": "CHAT", "exact": "这次对话里还没有问过药材。"}),
        ("甘草的性味", {"entry": "甘草"}),
        ("我问了什么药材", {"route": "CHAT", "exact": "甘草。"}),
    ])

    # 8. 截图原顺序：对比 → 元回忆 → 上一味/之前两味/它们是什么（均指上一对比组）
    await run_sequence(qa, "截图指代序列", [
        ("甘草和人参的性味区别", {"contains": ["甘草", "人参"]}),
        ("我问了什么", {"route": "CHAT", "exact": "甘草和人参。"}),
        ("上一味药材是什么", {"contains": ["甘草", "人参"], "refused": False}),
        ("之前两味是什么", {"contains": ["甘草", "人参"], "refused": False}),
        ("前两味药是什么", {"contains": ["甘草", "人参"], "refused": False}),
        ("之前那两味是什么", {"contains": ["甘草", "人参"], "refused": False}),
        ("上一次问的两味是什么", {"contains": ["甘草", "人参"], "refused": False, "not_contains": ["不能提供诊断"]}),
        ("它们是什么", {"contains": ["甘草", "人参"], "refused": False}),
        ("上一味的性味呢", {"contains": ["甘", "平"], "refused": False}),
        ("之前两味的性味呢", {"contains": ["甘草", "人参"], "refused": False}),
        # 普通词不误匹配：上火/前列腺不应被当作“上一味/前两味”指代
        ("前列腺是什么", {"not_contains": ["甘、微苦"], "refused": True}),
    ])

    print("\nALL SEQUENCES PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(main(tmp))
