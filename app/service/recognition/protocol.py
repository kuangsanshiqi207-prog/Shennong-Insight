"""识别服务契约：只声明"要什么、给什么"，不含任何实现。

对应 Spring 的 `interface RecognitionService`。
mock.py 与 service.py 都必须实现它，契约测试据此断言两者形状一致。
"""
from __future__ import annotations

from typing import Protocol, TypedDict, runtime_checkable


class Candidate(TypedDict):
    """单个候选。字段口径与 contracts/recognize.schema.json 一致。"""

    species_id: str
    herb_id: str | None
    name: str
    confidence: float
    part: str | None


class PerImage(TypedDict):
    """单图结果，供前端解释融合权重。"""

    image_id: str
    candidates: list[Candidate]


class RecognizeResult(TypedDict):
    """识别结果。注意：不含 card / context_id——那是编排层加上去的。"""

    status: str                 # resolved | candidate | rejected
    reason: str | None          # LOW_CONFIDENCE | NOT_IN_VOCAB | NOT_A_HERB
    plant: Candidate | None     # 仅 resolved 时非空
    candidates: list[Candidate]  # 最多 3 个
    per_image: list[PerImage]
    model_version: str
    latency_ms: int


@runtime_checkable
class RecognitionServiceProtocol(Protocol):
    """插座孔的形状：调用方只认这个接口，不关心背后是 mock 还是真模型。"""

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        """输入 1–4 张图片（可附一句描述），返回 Top-K 候选与判定结果。"""
        ...
