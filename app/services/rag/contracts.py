"""Public QA interface and immutable retrieval contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from app.services.context.scope import Scope


@dataclass(frozen=True)
class Plan:
    route: str
    books: tuple[str, ...] = ()
    formulas: bool = False
    reason: str = ""
    compat: str = ""  # single: 单味药配伍资料, pair: 指定组合, food: 饮食禁忌
    targets: tuple[str, ...] = ()


@dataclass(frozen=True)
class QueryPlan:
    question: str
    scope: Scope
    decision: Plan
    fields: tuple[str, ...]
    exclude_chunks: tuple[str, ...] = ()
    card: dict | None = field(default=None, repr=False, compare=False)
    card_error: str = ""
    focus: tuple[str, ...] = ()
    overview: bool = False

    @property
    def appearance_only(self):
        return (
            self.fields == ("appearance",)
            and not self.decision.compat
            and not self.decision.books
            and not any(
                word in self.question
                for word in (
                    "古籍",
                    "古代",
                    "古人",
                    "古书",
                    "原文",
                    "《",
                    "历代",
                    "配伍",
                )
            )
        )


class RagService(ABC):
    """追问：取上下文 → 意图路由 → 召回 → 融合 → 生成 → 回写。"""

    @abstractmethod
    async def ask(
        self,
        context_id: str | None,
        question: str,
        entry: str | None = None,
        *,
        web_mode="off",
    ) -> dict:
        """返回 {answer, citations, refused, reason, route, evidence_count}。

        约束（SRS FR-RAG-02/03/06）：
        - refused=false 时 citations 至少 1 条；
        - 证据不足必须拒答，不得生成；
        - 不得输出诊断、剂量、疗程。
        """
