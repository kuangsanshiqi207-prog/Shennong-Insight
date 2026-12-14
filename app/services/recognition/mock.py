"""识别假实现：固定返回「薄荷 0.93 / 留兰香 0.04」，毫秒级。

作用有三：
1. 前端不等后端——起服务就能联调；
2. CI 不装 onnxruntime 也能跑契约测试；
3. 答辩断网/无模型时仍可演示完整链路。

herb_id/part 与真实图谱一致（薄荷 → menthae-haplocalycis-herba / 地上部分），
保证 mock 模式也能走通「识别 → 解析 herb_id → 出卡」整条链路。
"""
from __future__ import annotations

import time

from .protocol import Candidate, PerImage, RecognizeResult

_MINT: Candidate = {
    "plant_id": "mentha-haplocalyx",
    "herb_id": "menthae-haplocalycis-herba",
    "name": "薄荷",
    "confidence": 0.93,
    "part": "地上部分",
}

_OCTMINT: Candidate = {
    "plant_id": "mentha-spicata",
    "herb_id": None,  # 留兰香非药典药材，无对应 herb_id/部位
    "name": "留兰香",
    "confidence": 0.04,
    "part": None,
}


class MockRecognitionService:
    """与 RecognitionService 同形状，返回固定数据。"""

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        started = time.perf_counter()
        results = [_MINT, _OCTMINT][: max(1, min(top_k, 2))]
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
            "model_version": "mock-0.1",
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
