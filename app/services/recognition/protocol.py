"""识别服务接口。

实现类：`OnnxRecognitionService`（service.py）与 `MockRecognitionService`（mock.py）。
规则：调用方只依赖本文件，不得 import 具体实现。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TypedDict


class Candidate(TypedDict):
    """单个候选，字段口径与 ops/contracts/recognize.schema.json 一致。"""

    plant_id: str
    herb_id: str | None
    name: str
    confidence: float
    part: str | None


class PerImage(TypedDict):
    """单图结果 + 融合权重，供前端解释融合依据（S2）。"""

    image_id: str
    results: list[Candidate]
    weight: float


class RecognizeResult(TypedDict):
    """识别结果。不含 card / context_id——那是"挂接"阶段才有的。"""

    refused: bool                # 是否拒识
    reason: str | None           # LOW_CONFIDENCE | NOT_IN_VOCAB | NOT_A_HERB
    results: list[Candidate]     # 候选列表，按置信度降序，最多 3 个
    per_image: list[PerImage]
    fusion_degraded: bool        # 融合是否降级（单图 / 强分歧回退到最好单图）
    model_version: str
    latency_ms: int
    suggestion_key: str | None   # 拍摄建议文案 key；拒识时给，正常识别为 None


class RecognitionService(ABC):
    """识别业务接口：只产出识别结果（用例 A）。不写库、不建上下文、不查图谱。

    用例 B（识别并挂接知识）的编排在 orchestrate.RecognitionOrchestrator，
    由 runtime.RecognitionRuntime 装配，不属于本接口。
    """

    @abstractmethod
    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        """图片 → Top-K 候选 + 阈值判定。"""
