"""识别兜底：视觉大模型（DeepSeek 多模态）——ONNX 拒识时看图给药材名。

与 OnnxRecognitionService 同形状（protocol.RecognitionService），产出 RecognizeResult；
不做阈值判定、不建上下文、不查图谱——这些是编排层 orchestrate.py 的活。
confidence 用配置里的名义值（LLM 没有真实概率）。
"""
from __future__ import annotations

import time
from typing import Any

from app.core.config.recognition import VLM_MAX_TOKENS, VLM_NAME_MAX_CHARS

from .protocol import Candidate, PerImage, RecognizeResult

_SYSTEM = (
    "你是中药原植物识别助手。根据图片判断图中是哪种中药材的基原植物或药材，"
    "只回答一个规范的中药材中文名（如「薄荷」「甘草」）。"
    "如果无法确定或图中不是药材，只回答「无法识别」。不要解释，不要输出名字以外的任何内容。"
)

_NOT_A_HERB_MARKERS = (
    "无法识别", "不确定", "无法判断", "不认识", "不是药材", "非药材", "未知", "无法确定",
)


class VlmRecognitionService:
    """视觉大模型识别。构造时注入 LLMClient（app.integration.llm）。"""

    def __init__(self, llm: Any, *, confidence: float, model: str | None = None) -> None:
        self.llm = llm
        self.confidence = confidence
        self.model = model

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        started = time.perf_counter()
        try:
            raw = await self.llm.vision(
                images,
                self._prompt(text),
                system=_SYSTEM,
                model=self.model,
                max_tokens=VLM_MAX_TOKENS,
                disable_thinking=True,
            )
        except Exception:
            # 大模型不可用/超时：维持拒识，交由上层沿用 ONNX 的拒识结果
            return self._refused(started)

        name = self._parse(raw)
        if not name:
            return self._refused(started)

        results: list[Candidate] = [{
            "plant_id": "",
            "herb_id": None,
            "name": name,
            "confidence": self.confidence,
            "part": None,
        }]
        n = len(images)
        weight = round(1.0 / n, 4) if n else 0.0
        per_image: list[PerImage] = [
            {"image_id": str(i), "results": results, "weight": weight} for i in range(n)
        ]
        return {
            "refused": False,
            "reason": None,
            "suggestion_key": None,
            "results": results,
            "per_image": per_image,
            "fusion_degraded": n <= 1,
            "model_version": "vlm-" + (self.model or "llm"),
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    @staticmethod
    def _prompt(text: str | None) -> str:
        if text:
            return f"请识别图中的中药材。用户补充描述：{text}。只回答药材中文名。"
        return "请识别图中的中药材，只回答药材中文名。"

    @staticmethod
    def _parse(raw: str) -> str:
        name = (raw or "").strip()
        if not name:
            return ""
        for marker in _NOT_A_HERB_MARKERS:
            if marker in name:
                return ""
        first = name.splitlines()[0].strip()
        first = first.strip("。.；;：:、，,「」“”‘’（）()《》<> \t")
        # 名字过长视为模型在解释而非给出干净药名
        return first if first and len(first) <= VLM_NAME_MAX_CHARS else ""

    @staticmethod
    def _refused(started: float) -> RecognizeResult:
        return {
            "refused": True,
            "reason": "LOW_CONFIDENCE",
            "suggestion_key": "suggest_retake",
            "results": [],
            "per_image": [],
            "fusion_degraded": True,
            "model_version": "vlm-refused",
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
