"""识别假实现：固定返回"薄荷 0.93 / 留兰香 0.04"，毫秒级。

对应 Spring 的 `@Service @Profile("mock") MockRecognitionServiceImpl`。
作用有三：
1. 前端不等后端——起服务就能联调；
2. CI 不装 onnxruntime 也能跑契约测试；
3. 答辩断网/无模型时仍可演示完整链路。

本文件是唯一"完整可运行"的实现，其余三个文件留待团队填充。
"""
from __future__ import annotations

import time

from .protocol import Candidate, PerImage, RecognizeResult

_MINT: Candidate = {
    "species_id": "mentha-haplocalyx",
    "herb_id": "mentha",
    "name": "薄荷",
    "confidence": 0.93,
    "part": "leaf",
}

_OCTMINT: Candidate = {
    "species_id": "mentha-spicata",
    "herb_id": "mentha-spicata",
    "name": "留兰香",
    "confidence": 0.04,
    "part": "leaf",
}


class MockRecognitionService:
    """与 RecognitionServiceProtocol 同形状，返回固定数据。"""

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        started = time.perf_counter()
        candidates = [_MINT, _OCTMINT][: max(1, min(top_k, 2))]
        per_image: list[PerImage] = [
            {"image_id": str(i), "candidates": candidates} for i in range(len(images))
        ]
        return {
            "status": "resolved",
            "reason": None,
            "plant": _MINT,
            "candidates": candidates,
            "per_image": per_image,
            "model_version": "mock-0.1",
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
