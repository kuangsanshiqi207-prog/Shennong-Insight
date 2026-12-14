"""识别运行时装配：进程级共享依赖（识别器 + 图谱）+ 按会话的服务工厂。

对应 RAG 的 QaRuntime.service(owner)：每个请求用 owner（guest:会话ID 或
user:用户ID）绑定各自的 SQLite 上下文仓库，识别结果写入同一仓库供追问读取。
"""
from __future__ import annotations

from typing import Any

from app.core.config import settings
from app.services.context.runtime import contexts


class RecognitionRuntime:
    def __init__(self, recognizer: Any, kg: Any = None, fallback: Any = None) -> None:
        self.recognizer = recognizer
        self.kg = kg
        self.fallback = fallback

    def service(self, owner: str):
        from .orchestrate import RecognitionOrchestrator

        return RecognitionOrchestrator(
            self.recognizer, contexts(owner), self.kg, top_k=settings.top_k_default,
            fallback=self.fallback,
        )
