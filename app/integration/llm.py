"""LLM 客户端：调大模型生成回答（OpenAI 兼容接口）。

与 redis/session 同理：LLM 是外部系统，这里是自己的薄包装，走 HTTP（httpx）。
配置在 core/config.py 的 SN_LLM_* 里。

本文件只做「发请求 → 取文本」，prompt 怎么拼、错误怎么映射 AppError 都是 service 的活。
"""
from __future__ import annotations

import httpx

from app.core.config import settings


class LLMClient:
    """OpenAI 兼容的 chat completions 客户端。"""

    async def chat(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        disable_thinking: bool = False,
    ) -> str:
        """发送一轮对话，返回模型生成的文本。

        messages 是 OpenAI 格式：[{"role": "system"|"user"|"assistant", "content": "..."}]。
        disable_thinking=True 时对 DeepSeek 模型关闭推理模式，避免 reasoning tokens
        耗尽 max_tokens 导致正文为空（RAG 生成/意图分类等短任务应开启）。
        """
        if not settings.llm_api_base or not settings.llm_api_key:
            raise RuntimeError("SN_LLM_API_BASE / SN_LLM_API_KEY 未配置")
        model = model or settings.llm_model
        if not model:
            raise RuntimeError("未指定 LLM 模型（SN_LLM_MODEL）")

        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if disable_thinking and "deepseek" in model.lower():
            payload["thinking"] = {"type": "disabled"}

        url = settings.llm_api_base.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
        async with httpx.AsyncClient(timeout=settings.llm_timeout_s) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        return data["choices"][0]["message"]["content"] or ""
