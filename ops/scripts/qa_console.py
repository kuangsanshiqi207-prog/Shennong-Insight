"""Inspect the final RAG answer and verified quotations without a web server."""
import argparse
import asyncio
import os
import tempfile
from pathlib import Path

from app.core.deepseek_key import require_key

EXAMPLE = "《本草纲目》和《神农本草经》中甘草有哪些别名？"


def diagnostic(reason, count):
    detail = {
        "Empty answer": "未生成可引用的回答",
        "Unknown evidence ID": "引用编号不存在",
        "Unverifiable quote": "引文与原文不符或未通过安全校验",
        "Invalid paragraph": "段落格式或内容未通过校验",
        "Answer exceeds limits": "回答或引用超出长度限制",
        "Incomplete evidence": "引用未覆盖要求的来源或回答过长",
    }.get(reason, "返回的 JSON 结构不符合要求")
    print(f"已检索到 {count} 条候选资料，{detail}。")


def display(result):
    print("\n回答\n" + result["answer"])
    if result["refused"]:
        if result["reason"] == "EVIDENCE_NOT_FOUND" and not result["evidence_count"]:
            print("未找到覆盖指定来源的资料，请核对 --entry 篇名和书名。")
        else:
            print("原因", result["reason"])
        return
    print("\n参考来源")
    for i, item in enumerate(result["citations"], 1):
        print(f"[{i}] 《{item['title']}》{item['section']}\n    {item['snippet']}")


async def run(args):
    from app.core.exceptions import QaTimeout, RagUnavailable
    from app.services.context.scope import Scope
    from app.services.context.store import LocalContexts
    from app.services.rag.search.coordinator import RetrievalCoordinator
    from app.services.rag.search.retrieval import local_retriever
    from app.services.rag.service import GroundedRagService

    engine = local_retriever(include_pending=True)
    if args.entry not in engine.names:
        raise SystemExit("未找到该篇名，请用 --entry 指定古籍中的药材名称。")
    llm = None
    if args.demo:
        from ops.scripts.check_qa_corpus import Comparison

        llm = Comparison()
    root = Path(__file__).resolve().parents[1] / "data/runtime"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        store = LocalContexts(Path(folder) / "console.sqlite3", "console")
        uid = await store.create(Scope(args.entry, entries=(args.entry,)))
        coordinator = RetrievalCoordinator(None, engine)
        local = GroundedRagService(store, coordinator, mode="local")
        service = GroundedRagService(store, coordinator, llm, diagnostic=diagnostic,
                                     mode="local" if args.local else "course-llm")
        print("药材", args.entry, "|", "BGE + BM25" if engine.vector else "BM25")
        question = EXAMPLE if args.demo else args.question
        while True:
            q = question or input("请输入问题（/quit 退出）> ").strip()
            if q == "/quit":
                break
            from app.core.config import MAX_QUESTION_CHARS
            if not q.strip() or len(q) > MAX_QUESTION_CHARS:
                print(f"问题长度须为 1 至 {MAX_QUESTION_CHARS} 字。")
            else:
                print("问题", q)
                try:
                    result = await service.ask(uid, q)
                    if (args.live and result["reason"] == "EVIDENCE_NOT_FOUND"
                            and result["evidence_count"] and args.entry in q
                            and any(word in q for word in ("别名", "异名", "又叫", "又称", "别称"))):
                        fallback = await local.ask(uid, q)
                        if not fallback["refused"]:
                            print("以下是本地核验的别名原文，未采用模型回答。")
                            result = fallback
                    display(result)
                except QaTimeout:
                    print("问答超时，请稍后重试。")
                except RagUnavailable:
                    print("服务不可用，请检查检索配置、网络、密钥和模型名称。")
            if question:
                break


def main():
    parser = argparse.ArgumentParser(description="古籍问答与引文预览，默认演示固定样例")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--live", action="store_true", help="向 DeepSeek 发送问题和片段，可能计费")
    modes.add_argument("--local", action="store_true", help="离线摘录原文")
    parser.add_argument("--entry", default="甘草", help="指定药材篇名，默认甘草")
    parser.add_argument("question", nargs="?")
    args = parser.parse_args()
    args.demo = not args.live and not args.local
    if args.demo and (args.question is not None or args.entry != "甘草"):
        parser.error("自定义问题或篇名请指定 --local 或 --live")
    if args.live:
        print("真实生成 | 每次提问会向 DeepSeek 发送问题和检索片段（含待核语料），可能计费。")
        key = require_key()
        if not key:
            parser.error("未输入密钥")
        os.environ.update(SN_LLM_API_BASE="https://api.deepseek.com", SN_LLM_API_KEY=key,
                          SN_LLM_MODEL=os.getenv("SN_LLM_MODEL") or "deepseek-flash")
    else:
        print("真实检索 + 固定模拟回答 | 仅演示格式" if args.demo else "本地原文摘录 | 不调用大模型")
    asyncio.run(run(args))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print()
