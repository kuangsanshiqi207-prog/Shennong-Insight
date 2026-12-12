"""用例 B 编排：识别 → 建上下文 → 查图谱。不做推理、不写 SQL。

与 RAG 的 GroundedRagService 对应：本类只串流程，纯识别交给 recognizer，
会话上下文交给 contexts（app.services.context），图谱交给 kg（KGService）。

课程版无 PostgreSQL，识别记录（recognize_record）暂不落库；识别成功后用
contexts.create(scope) 建立上下文，供 /v1/qa/ask 追问复用。
"""
from __future__ import annotations

from typing import Any

from app.services.context.scope import Scope


class RecognitionOrchestrator:
    def __init__(self, recognizer: Any, contexts: Any, kg: Any, *, top_k: int) -> None:
        self.recognizer = recognizer
        self.contexts = contexts
        self.kg = kg
        self.top_k = top_k

    async def recognize_and_attach(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int | None = None,
    ) -> dict:
        result = await self.recognizer.extract(images, text=text, top_k=top_k or self.top_k)

        context_id = None
        card = None
        degraded = True
        if not result["refused"] and result["results"]:
            top = result["results"][0]
            name = top.get("name") or ""
            herb_id = top.get("herb_id")
            if name:
                scope = Scope(name=name, herb_id=herb_id, entries=(name,))
                context_id = await self.contexts.create(scope)
            # 图谱可用（kg 与 herb_id 齐备）才查询；否则降级、card 留空
            if herb_id and self.kg is not None:
                degraded = False
                card = await self.kg.get_card(herb_id)

        return {**result, "context_id": context_id, "card": card, "degraded": degraded}
