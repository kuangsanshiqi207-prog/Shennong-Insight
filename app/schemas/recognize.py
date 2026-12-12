"""识别接口出参（Pydantic）。请求为 multipart 文件上传，见路由签名。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class RecognizeCandidate(BaseModel):
    plant_id: str
    herb_id: str | None = None
    name: str = ""
    confidence: float
    part: str | None = None


class PerImage(BaseModel):
    image_id: str
    results: list[RecognizeCandidate]


class RecognizeData(BaseModel):
    """用例 B 返回体：纯识别字段 + 挂接字段（context_id / card / degraded）。"""

    refused: bool
    reason: str | None = None
    results: list[RecognizeCandidate]
    per_image: list[PerImage]
    model_version: str
    latency_ms: int
    context_id: str | None = None
    card: dict[str, Any] | None = None
    degraded: bool = True


class RecognizeResponse(BaseModel):
    code: int
    message: str
    data: RecognizeData
    request_id: str | None = None
    timestamp: str


class RecognizeError(BaseModel):
    code: int
    message: str
    error: str
    data: dict
    request_id: str | None = None
    timestamp: str
