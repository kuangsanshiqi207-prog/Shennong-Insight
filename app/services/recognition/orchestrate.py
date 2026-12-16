"""用例 B 编排：识别 → 建上下文 → 查图谱。不做推理、不写 SQL。

与 RAG 的 GroundedRagService 对应：本类只串流程，纯识别交给 recognizer，
会话上下文交给 contexts（app.services.context），图谱交给 kg（KGService）。

课程版无 PostgreSQL，识别记录（recognize_record）暂不落库；识别成功后用
contexts.create(scope) 建立上下文，供 /v1/qa/ask 追问复用。
"""
from __future__ import annotations

from typing import Any

from app.core.exceptions import ContextExpired
from app.services.context.scope import Scope


class RecognitionOrchestrator:
    def __init__(
        self,
        recognizer: Any,
        contexts: Any,
        kg: Any,
        *,
        top_k: int,
        fallback: Any = None,
    ) -> None:
        self.recognizer = recognizer
        self.contexts = contexts
        self.kg = kg
        self.top_k = top_k
        self.fallback = fallback

    async def recognize_and_attach(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int | None = None,
        context_id: str | None = None,
    ) -> dict:
        result = await self.recognizer.extract(images, text=text, top_k=top_k or self.top_k)

        # 拒识兜底：视觉大模型看图给候选。失败/仍拒识时保持 ONNX 原结果不动。
        llm_fallback = False
        if result["refused"] and self.fallback is not None:
            try:
                fb = await self.fallback.extract(images, text=text, top_k=top_k or self.top_k)
            except Exception:
                fb = None
            if fb is not None and not fb.get("refused") and fb.get("results"):
                result = fb
                llm_fallback = True

        card = None
        degraded = True
        if not result["refused"] and result["results"]:
            # labels.json 里 herb_id/part 全 null，用图谱把植物名解析成 herb_id + part
            resolve = getattr(self.kg, "resolve_herb", None)
            if resolve is not None:
                for r in result["results"]:
                    if r.get("name"):
                        resolved = resolve(r["name"])
                        if resolved:
                            if not r.get("herb_id"):
                                r["herb_id"] = resolved["herb_id"]
                            # 即使识别器已给出 herb_id，也补 herb_name/part，
                            # 否则前端无法说明“植物名→药材名”的对应关系（易被误认串卡）。
                            r.setdefault("herb_name", resolved.get("herb") or resolved.get("name"))
                            if not r.get("herb_name"):
                                r["herb_name"] = resolved.get("herb") or resolved.get("name")
                            r["part"] = r.get("part") or resolved.get("part")

            top = result["results"][0]
            name = top.get("name") or ""
            herb_id = top.get("herb_id")
            if name:
                conf = top.get("confidence")
                canonical = top.get("herb_name") or name
                scope = Scope(name=canonical, herb_id=herb_id,
                              entries=tuple(dict.fromkeys((canonical, name))),
                              confidence=float(conf) if conf is not None else None)
                if context_id:
                    try:
                        await self.contexts.update_scope(context_id, scope)
                    except ContextExpired:
                        context_id = await self.contexts.create(scope)
                else:
                    context_id = await self.contexts.create(scope)
                await self.contexts.record_subject(
                    context_id, canonical, herb_id=herb_id
                )
            # 卡片取第一个能解析出 herb_id 的候选：top-1 未映射（非药典植物）时退而求其次
            mapped = next((r for r in result["results"] if r.get("herb_id")), None)
            if mapped and self.kg is not None:
                degraded = False
                card = await self.kg.get_card(mapped["herb_id"])
                if card is not None:
                    card["related_formulas"] = await self.kg.get_formulas(mapped["herb_id"], top_k=10)

        degraded_reasons: list[str] = []
        model_version = str(result.get("model_version") or "")
        if model_version.startswith("mock"):
            degraded_reasons.append("mock_recognition")
            engine = "mock"
        elif model_version.startswith("stub"):
            degraded_reasons.append("stub_recognition")
            engine = "stub"
        elif model_version.startswith("vlm") or model_version.startswith("llm"):
            engine = "vlm"
        else:
            engine = "onnx" if model_version else type(self.recognizer).__name__
        if degraded:
            degraded_reasons.append("kg_card_unavailable")
        return {**result, "context_id": context_id, "card": card,
                "degraded": bool(degraded_reasons), "degraded_reasons": degraded_reasons,
                "engine": engine, "llm_fallback": llm_fallback}
