"""识别服务接口。

实现类：`OnnxRecognitionService`（service.py）与 `MockRecognitionService`（mock.py）。
规则：调用方只依赖本文件，不得 import 具体实现。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, TypedDict


class Candidate(TypedDict):
    """单个候选，字段口径与 ops/contracts/recognize.schema.json 一致。"""

    plant_id: str
    herb_id: str | None
    name: str
    confidence: float
    part: str | None


class PerImage(TypedDict):
    """单图结果，供前端解释融合权重。"""

    image_id: str
    results: list[Candidate]


class RecognizeResult(TypedDict):
    """识别结果。不含 card / context_id——那是"挂接"阶段才有的。"""

    refused: bool                # 是否拒识
    reason: str | None           # LOW_CONFIDENCE | NOT_IN_VOCAB | NOT_A_HERB
    results: list[Candidate]     # 候选列表，按置信度降序，最多 3 个
    per_image: list[PerImage]
    model_version: str
    latency_ms: int


class RecognitionService(ABC):
    """识别业务接口：两个用例——只识别、识别并挂接知识。"""

    @abstractmethod
    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        """用例 A：图片 → Top-K 候选 + 阈值判定。不写库、不建上下文。"""

    @abstractmethod
    async def recognize_and_attach(self, body: dict, principal: Any) -> dict:
        """用例 B：识别 → 查图谱 → 建上下文 → 写记录（主链路 R1）。

        分支约定：
        - 拒识/候选：只写 recognize_record，不建上下文，context_id 为 null；
        - 图谱可用：degraded=false，返回 card；
        - 图谱不可用：degraded=true、card=null，识别结果照常返回。
        """
