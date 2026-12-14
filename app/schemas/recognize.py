"""识别接口出参（Pydantic）。请求为 multipart 文件上传，见路由签名。"""
from __future__ import annotations

from pydantic import BaseModel


class RecognizeCandidate(BaseModel):
    plant_id: str
    herb_id: str | None = None
    name: str = ""
    confidence: float
    part: str | None = None
    herb_name: str | None = None


class PerImage(BaseModel):
    image_id: str
    results: list[RecognizeCandidate]
    weight: float = 0.0


class HerbCard(BaseModel):
    """知识卡片：与 KG 的 `_herb_card` 输出对齐，缺失字段归入 missing_fields。"""

    herb_id: str
    name: str
    latin_name: str | None = None
    plant: str | None = None
    part: str | None = None
    aliases: list[str] = []
    toxic: bool | None = None
    toxicity: str | None = None
    origin: str | None = None
    nature: str | None = None
    meridian: list[str] = []
    effects: list[str] = []
    indications: list[str] = []
    processing: str | None = None
    storage: str | None = None
    identification: str | None = None
    harvest: str | None = None
    seasons: list[str] = []
    contraindications: list[str] = []
    source: str | None = None
    image: str | None = None
    missing_fields: list[str] = []
    related_formulas: list[dict] = []


class RecognizeData(BaseModel):
    """用例 B 返回体：纯识别字段 + 挂接字段（context_id / card / degraded）。"""

    refused: bool
    reason: str | None = None
    suggestion_key: str | None = None
    results: list[RecognizeCandidate]
    per_image: list[PerImage]
    fusion_degraded: bool = False
    model_version: str
    latency_ms: int
    context_id: str | None = None
    card: HerbCard | None = None
    degraded: bool = True
    degraded_reasons: list[str] = []
    engine: str = ""
    llm_fallback: bool = False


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
