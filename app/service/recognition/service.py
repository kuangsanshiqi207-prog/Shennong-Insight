"""识别真实现：预处理 → 推理（线程池）→ 后处理 → 阈值判定。

对应 Spring 的 `@Service OnnxRecognitionServiceImpl implements RecognitionService`。
本类**只产出识别结果**：不写库、不建上下文、不查图谱——这些是编排层（api/）的事。
"""
from __future__ import annotations

from typing import Any

from .protocol import Candidate, PerImage, RecognizeResult

#: 与训练时保持一致，改这里必须同步改训练脚本
INPUT_SIZE = 224
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)


class RecognitionService:
    """识别业务实现。并发、超时、模型加载都不在这里（在 engine.py）。"""

    def __init__(self, engine: Any, settings: Any) -> None:
        self.engine = engine
        self.settings = settings

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        """四步：预处理 → 推理 → 后处理 → 判定。

        TODO:
        1. tensor = self._preprocess(images)
        2. probs = await self.engine.infer(tensor)
        3. candidates = self._postprocess(probs, top_k)
        4. status, reason, plant = self._decide(candidates)
        5. 组装 RecognizeResult（含 model_version、latency_ms）
        """
        raise NotImplementedError

    def _preprocess(self, images: list[bytes]) -> Any:
        """图片字节 → (N,3,224,224) float32 张量。

        要点：PIL 解码 → RGB → resize(INPUT_SIZE) → /255 → 按 MEAN/STD 标准化 → HWC 转 CHW。
        TODO
        """
        raise NotImplementedError

    def _postprocess(self, probs: Any, top_k: int) -> list[Candidate]:
        """概率数组 → Top-K 候选列表（附带 species_id / herb_id / name）。

        要点：softmax 已在 engine 或此处完成；按概率倒序取前 top_k（1–5）。
        species 映射表来自 species.yaml，暂用占位函数。
        TODO
        """
        raise NotImplementedError

    def _decide(self, candidates: list[Candidate]) -> tuple[str, str | None, Candidate | None]:
        """阈值判定：全系统最关键的业务分叉。

        规则（阈值来自 settings.confidence_threshold，默认 0.55）：
        - top1 >= 阈值                      → ("resolved", None, top1)
        - top1 >= 0.30 且与 top2 差 >= 0.10  → ("candidate", "LOW_CONFIDENCE", None)
        - 其余                              → ("rejected", "LOW_CONFIDENCE", None)
        TODO
        """
        raise NotImplementedError

    def _per_image(self, images: list[bytes], candidates: list[Candidate]) -> list[PerImage]:
        """单图结果（骨架直接复用融合结果）。TODO: 多图时逐图推理。"""
        raise NotImplementedError
