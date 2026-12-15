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
from PIL import Image, ImageOps

from app.core.config.recognition import IMAGENET_MEAN, IMAGENET_STD, INPUT_SIZE, RESIZE_SHORT
from app.core.exceptions import InvalidImage

from .protocol import Candidate, PerImage, RecognizeResult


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
        # 已上线词表：默认 300 类全上线；species.yaml 到位后按"已上线"标记裁剪。
        self.vocab = {label["plant_id"] for label in labels}

    async def extract(
        self,
        images: list[bytes],
        text: str | None = None,
        top_k: int = 3,
    ) -> RecognizeResult:
        """预处理 → 推理 → 置信度加权融合 → 判定（C1 单图 / C2 多图融合）。"""
        started = time.perf_counter()
        tensor = self._preprocess(images)
        logits = await self.engine.infer(tensor)
        probs = np.atleast_2d(self._softmax(np.asarray(logits, dtype=np.float32)))
        fused, weights, fusion_degraded = self._fuse(probs)
        results = self._top_k(fused, top_k, self.settings.confidence_threshold)
        refused, reason, suggestion_key = self._decide(results)
        per_image = self._per_image(probs, weights, top_k)
        return {
            "refused": refused,
            "reason": reason,
            "suggestion_key": suggestion_key,
            "results": results,
            "per_image": per_image,
            "fusion_degraded": fusion_degraded,
            "model_version": self.engine.model_version,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    def _preprocess(self, images: list[bytes]) -> Any:
        """图片字节 → (N,3,224,224) float32 张量。"""
        tensors = []
        for raw in images:
            try:
                img = Image.open(io.BytesIO(raw))
                img = ImageOps.exif_transpose(img).convert("RGB")
            except Exception as exc:
                raise InvalidImage() from exc
            img = self._resize_short(img, RESIZE_SHORT)
            img = self._center_crop(img, INPUT_SIZE)
            arr = np.asarray(img, dtype=np.float32) / 255.0
            arr = (arr - np.asarray(IMAGENET_MEAN, dtype=np.float32)) / np.asarray(IMAGENET_STD, dtype=np.float32)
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

    def _fuse(self, probs: np.ndarray) -> tuple[np.ndarray, list[float], bool]:
        """C2 置信度加权融合：每图权重 = 该图 top-1 置信度，加权平均得融合概率。

        返回 (融合概率向量, 各图权重, fusion_degraded)。
        - 单图：无融合，权重 [1.0]，fusion_degraded=True。
        - 多图 top-1 类分歧且融合置信度反而不如最好单图：回退最好单图，fusion_degraded=True。
        """
        n = probs.shape[0]
        if n == 1:
            return probs[0], [1.0], True

        top1_conf = [float(np.max(p)) for p in probs]
        total = sum(top1_conf)
        weights = [w / total for w in top1_conf] if total > 0 else [1.0 / n] * n
        fused = np.sum(np.asarray(weights, dtype=np.float32)[:, None] * probs, axis=0)

        per_image_top1 = [int(np.argmax(p)) for p in probs]
        if len(set(per_image_top1)) > 1 and float(np.max(fused)) < max(top1_conf):
            best = int(np.argmax(top1_conf))
            return probs[best], [1.0 if i == best else 0.0 for i in range(n)], True

        return fused, weights, False

    def _top_k(self, probs: np.ndarray, top_k: int, min_confidence: float | None = None) -> list[Candidate]:
        """概率向量 → Top-K 候选列表；给定 min_confidence 时，低于它的候选不返回。"""
        top_k = max(1, min(top_k, len(probs)))
        order = np.argsort(probs)[::-1][:top_k]
        results: list[Candidate] = []
        for idx in order:
            confidence = float(probs[idx])
            if min_confidence is not None and confidence < min_confidence:
                break  # 已按置信度降序，后续只会更低
            label = self.labels[int(idx)]
            results.append({
                "plant_id": label["plant_id"],
                "herb_id": label.get("herb_id"),
                "name": label.get("name", ""),
                "confidence": round(confidence, 4),
                "part": label.get("part"),
            })
        return results

    @staticmethod
    def _softmax(logits: np.ndarray) -> np.ndarray:
        e = np.exp(logits - logits.max(axis=-1, keepdims=True))
        return e / e.sum(axis=-1, keepdims=True)

    def _decide(self, results: list[Candidate]) -> tuple[bool, str | None, str | None]:
        """词表判定，返回 (refused, reason, suggestion_key)。

        - 候选按置信度阈值过滤后为空 → LOW_CONFIDENCE（FR-IMG-12）
        - 高置信但物种不在已上线词表 → NOT_IN_VOCAB（FR-IMG-13）
        词表默认 300 类全上线，species.yaml 到位后按"已上线"标记裁剪；
        届时 NOT_IN_VOCAB 分支需把 results 过滤为「已收录」候选。
        """
        if not results:
            return (True, "LOW_CONFIDENCE", "suggest_retake")
        top = results[0]
        if top["plant_id"] not in self.vocab:
            return (True, "NOT_IN_VOCAB", "suggest_not_in_vocab")
        return (False, None, None)

    def _per_image(self, probs: np.ndarray, weights: list[float], top_k: int) -> list[PerImage]:
        """逐图单图结果 + 融合权重（S2：可解释的融合依据）。"""
        return [
            {
                "image_id": str(i),
                "results": self._top_k(probs[i], top_k, self.settings.confidence_threshold),
                "weight": round(weights[i], 4),
            }
            for i in range(probs.shape[0])
        ]
