"""LLM 客户端：调大模型生成回答（OpenAI 兼容接口）。

与 redis/session 同理：LLM 是外部系统，这里是自己的薄包装，走 HTTP（httpx）。
配置在 core/config.py 的 SN_LLM_* 里。

本文件只做「发请求 → 取文本」，prompt 怎么拼、错误怎么映射 AppError 都是 service 的活。
"""
from __future__ import annotations

import base64

import httpx

from app.core.config import settings
from app.core.config.models import (
    DEEPSEEK_CHAT_COMPLETIONS,
    DEEPSEEK_MODEL_MARKER,
    DEEPSEEK_THINKING_DISABLED,
)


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
        model = self._model(model)
        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if disable_thinking and DEEPSEEK_MODEL_MARKER in model.lower():
            payload["thinking"] = DEEPSEEK_THINKING_DISABLED
        return await self._post(payload)

    async def vision(
        self,
        images: list[bytes],
        prompt: str,
        *,
        system: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        disable_thinking: bool = False,
    ) -> str:
        """图片 + 文本 → 生成文本（OpenAI 兼容多模态 content 数组）。

        图片以 base64 data URL 内联进 user 消息；模型/超时/thinking 与 chat 共用。
        """
        model = self._model(model)
        content: list[dict] = [
            {"type": "image_url", "image_url": {"url": self._data_url(img)}} for img in images
        ]
        content.append({"type": "text", "text": prompt})
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": content})

        payload: dict = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if disable_thinking and DEEPSEEK_MODEL_MARKER in model.lower():
            payload["thinking"] = DEEPSEEK_THINKING_DISABLED
        return await self._post(payload)

    @staticmethod
    def _model(model: str | None) -> str:
        if not settings.llm_api_base or not settings.llm_api_key:
            raise RuntimeError("SN_LLM_API_BASE / SN_LLM_API_KEY 未配置")
        model = model or settings.llm_model
        if not model:
            raise RuntimeError("未指定 LLM 模型（SN_LLM_MODEL）")
        return model

    async def _post(self, payload: dict) -> str:
        url = settings.llm_api_base.rstrip("/") + DEEPSEEK_CHAT_COMPLETIONS
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"}
        async with httpx.AsyncClient(timeout=settings.llm_timeout_s) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        return data["choices"][0]["message"]["content"] or ""

    @staticmethod
    def _data_url(raw: bytes) -> str:
        mime = "image/jpeg"
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            mime = "image/webp"
        return f"data:{mime};base64,{base64.b64encode(raw).decode()}"
