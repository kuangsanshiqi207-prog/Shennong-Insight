"""RAG 问答系统在线测试：course-llm 模式 + mock LLM，覆盖生成级安全与引证校验。

无真实 API 调用、无 GPU。mock LLM 返回可控输出，验证 LLM 依赖的链路：

1. LLM 合成 + 正向引证 —— 答案引文必须逐字来自模型收到的证据原文；
2. 生成级安全 —— LLM 夹带剂量/疗程 → 该段被丢弃，本地摘录兜底；
3. 反向引证 —— LLM 伪造引文 id / 引文不在原文 → 兜底，不输出无出处正文；
4. LLM 畸形输出 —— 非 JSON → 兜底，仍给出有据答案。

    python ops/scripts/check_rag_online.py
"""
import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from app.services.context.store import LocalContexts
from app.services.kg.service import get_service
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import HybridRetriever
from app.services.rag.service import GroundedRagService


class MockLLM:
    """按 mode 返回不同 LLM 输出；记录每次收到的 messages 供断言。"""

    def __init__(self, mode):
        self.mode = mode
        self.chat_messages = []

    async def chat(self, messages, **kwargs):
        self.chat_messages.append(messages)
        content = messages[-1]["content"]
        # 意图标注路径（裸追问且无字段词）：content 是纯问题串，返回 {"intents": [...]}
        if not content.lstrip().startswith("{"):
            return json.dumps({"intents": ["population"]})
        payload = json.loads(content)
        sources = payload.get("sources", [])
        if not sources:
            return json.dumps({"paragraphs": []})
        src = sources[0]
        quote = src["text"]  # 逐字引用证据原文，保证正向引证可校验
        if self.mode == "grounded":
            text, refs = quote, [{"id": src["id"], "quote": quote}]
        elif self.mode == "unsafe":
            # 生成级安全：模型试图输出剂量
            text, refs = "每日服用3克", [{"id": src["id"], "quote": quote}]
        elif self.mode == "forged":
            # 反向引证：伪造不存在的引文 id + 无出处正文（正文本身错误，用来探测是否泄漏）
            text, refs = "甘草有大毒，孕妇禁用", [{"id": 999, "quote": "并不存在的引文"}]
        elif self.mode == "malformed":
            return "这不是JSON"
        else:
            raise ValueError("unknown mode: " + self.mode)
        return json.dumps({"paragraphs": [{"text": text, "refs": refs}]})


def require(cond, message):
    if not cond:
        raise AssertionError(message)


async def run_case(path, label, mode, question):
    ctx = LocalContexts(os.path.join(path, "ctx.db"), session_id="online-" + mode)
    coordinator = RetrievalCoordinator(
        get_service(), HybridRetriever(None, include_pending=True)
    )
    llm = MockLLM(mode)
    qa = GroundedRagService(ctx, coordinator, llm, mode="course-llm")
    result = await qa.ask(question=question)
    answer = result.get("answer") or ""
    degraded = result.get("degraded_reasons") or []
    print(f"[{label}] route={result.get('route')} refused={result.get('refused')} "
          f"degraded={result.get('degraded')} ans={answer[:60]!r}")
    return result, llm


async def main(tmp):
    question = "甘草的性味"

    # 1. LLM 合成 + 正向引证：引文必须逐字等于模型收到的证据原文
    result, llm = await run_case(tmp, "正向引证", "grounded", question)
    require(not result["refused"] and result["citations"], "grounded 应给出有据答案")
    given = json.loads(llm.chat_messages[0][-1]["content"])
    src_text = given["sources"][0]["text"]
    snippet = result["citations"][0]["snippet"]
    require(snippet == src_text, f"正向引证失败: snippet={snippet!r}≠原文={src_text!r}")
    require(src_text in result["answer"], "答案应含引文原文")
    print(f"     引文逐字核验通过: {snippet!r}")

    # 2. 生成级安全：LLM 夹带剂量 → 丢弃，本地摘录兜底
    result, _ = await run_case(tmp, "生成级安全", "unsafe", question)
    require(not result["refused"], "兜底后仍应有据作答")
    require("3克" not in result["answer"] and "每日" not in result["answer"],
            "剂量不得进入答案")
    require("llm_validate_failed_local_excerpts" in (result.get("degraded_reasons") or []),
            "应标记 llm_validate_failed_local_excerpts 兜底")

    # 3. 反向引证：伪造引文 → 兜底，不输出无出处正文
    result, _ = await run_case(tmp, "反向引证", "forged", question)
    require(not result["refused"], "兜底后仍应有据作答")
    require("有毒" not in result["answer"], "伪造无出处正文不得进入答案")
    require(result.get("degraded"), "伪造引文应触发降级兜底")

    # 4. LLM 畸形输出 → 兜底
    result, _ = await run_case(tmp, "畸形兜底", "malformed", question)
    require(not result["refused"], "畸形输出兜底后仍应有据作答")
    require(result.get("degraded"), "畸形输出应触发降级兜底")
    require("甘" in result["answer"], "兜底后应给出有据答案")

    print("\nALL ONLINE CHECKS PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(main(tmp))
