"""识别真实现：预处理 → 推理（线程池）→ 后处理 → 阈值判定。

本类**只产出识别结果**：不写库、不建上下文、不查图谱——这些是编排层（api/routes/）的事。
"""
from __future__ import annotations

import io
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from app.core.exceptions import InvalidImage

from .protocol import Candidate, PerImage, RecognizeResult

#: 与 TCMP-300 官方 eval 预处理一致：Resize(短边256) → CenterCrop(224) → Normalize
INPUT_SIZE = 224
RESIZE_SHORT = 256
MEAN = (0.485, 0.456, 0.406)
STD = (0.229, 0.224, 0.225)


def load_labels(path: str | Path) -> list[dict]:
    """加载类名映射：与模型输出索引对齐的 ``[{"plant_id", "herb_id", "name", "part"}]``。

    由 ``class_index_to_name.json`` 派生而来，plant_id/herb_id 由种子数据决定。
    """
    return list(json.loads(Path(path).read_text(encoding="utf-8")))


class OnnxRecognitionService:
    """识别业务实现。并发、超时、模型加载都不在这里（在 engine.py）。"""

    def __init__(self, engine: Any, settings: Any, labels: list[dict]) -> None:
        self.engine = engine
        self.settings = settings
        self.labels = labels

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        """四步：预处理 → 推理 → 后处理 → 判定。"""
        started = time.perf_counter()
        tensor = self._preprocess(images)
        logits = await self.engine.infer(tensor)
        results = self._postprocess(logits, top_k)
        refused, reason = self._decide(results)
        per_image = self._per_image(images, results)
        return {
            "refused": refused,
            "reason": reason,
            "results": results,
            "per_image": per_image,
            "model_version": self.engine.model_version,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    def _preprocess(self, images: list[bytes]) -> Any:
        """图片字节 → (N,3,224,224) float32 张量。"""
        tensors = []
        for raw in images:
            try:
                img = Image.open(io.BytesIO(raw)).convert("RGB")
            except Exception as exc:
                raise InvalidImage() from exc
            img = self._resize_short(img, RESIZE_SHORT)
            img = self._center_crop(img, INPUT_SIZE)
            arr = np.asarray(img, dtype=np.float32) / 255.0
            arr = (arr - np.asarray(MEAN, dtype=np.float32)) / np.asarray(STD, dtype=np.float32)
            arr = np.transpose(arr, (2, 0, 1))  # HWC → CHW
            tensors.append(arr)
        return np.stack(tensors).astype(np.float32)  # (N,3,224,224)

    @staticmethod
    def _resize_short(img: Image.Image, size: int) -> Image.Image:
        """等比缩放到短边 = size（对齐 torchvision Resize(size)）。"""
        w, h = img.size
        if h <= w:
            nw, nh = max(1, round(w * size / h)), size
        else:
            nw, nh = size, max(1, round(h * size / w))
        return img.resize((nw, nh), Image.BILINEAR)

    @staticmethod
    def _center_crop(img: Image.Image, size: int) -> Image.Image:
        w, h = img.size
        left = (w - size) // 2
        top = (h - size) // 2
        return img.crop((left, top, left + size, top + size))

    def _postprocess(self, logits: Any, top_k: int) -> list[Candidate]:
        """logits (N,C) → Top-K 候选列表。"""
        probs = self._softmax(np.asarray(logits, dtype=np.float32))
        fused = probs.mean(axis=0) if probs.ndim == 2 else probs  # 多图融合：v0 简单平均
        top_k = max(1, min(top_k, len(fused)))
        order = np.argsort(fused)[::-1][:top_k]
        results: list[Candidate] = []
        for idx in order:
            label = self.labels[int(idx)]
            results.append({
                "plant_id": label["plant_id"],
                "herb_id": label.get("herb_id"),
                "name": label.get("name", ""),
                "confidence": round(float(fused[idx]), 4),
                "part": label.get("part"),
            })
        return results

    @staticmethod
    def _softmax(logits: np.ndarray) -> np.ndarray:
        e = np.exp(logits - logits.max(axis=-1, keepdims=True))
        return e / e.sum(axis=-1, keepdims=True)

    def _decide(self, results: list[Candidate]) -> tuple[bool, str | None]:
        """阈值判定：top1 达到阈值即通过，否则拒识。"""
        if not results:
            return (True, "LOW_CONFIDENCE")
        if results[0]["confidence"] >= self.settings.confidence_threshold:
            return (False, None)
        return (True, "LOW_CONFIDENCE")

    def _per_image(self, images: list[bytes], results: list[Candidate]) -> list[PerImage]:
        """单图结果（v0：各图复用融合结果，多图逐图推理留待 C2）。"""
        return [{"image_id": str(i), "results": results} for i in range(len(images))]
