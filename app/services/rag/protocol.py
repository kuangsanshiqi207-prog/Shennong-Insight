"""RAG 问答服务接口。"""
from __future__ import annotations

from abc import ABC, abstractmethod


class RagService(ABC):
    """追问：取上下文 → 意图路由 → 召回 → 融合 → 生成 → 回写。"""

    @abstractmethod
    async def ask(self, context_id: str | None, question: str, entry: str | None = None, *, web_mode="off") -> dict:
        """返回 {answer, citations, refused, reason, route, evidence_count}。

        约束（SRS FR-RAG-02/03/06）：
        - refused=false 时 citations 至少 1 条；
        - 证据不足必须拒答，不得生成；
        - 不得输出诊断、剂量、疗程。
        """
