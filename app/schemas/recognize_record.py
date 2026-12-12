"""识别记录出参（Pydantic）。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RecognizeRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    record_id: str
    session_id: str
    user_id: str | None = None
    context_id: str | None = None
    image_hashes: list
    plant_id: str | None = None
    confidence: float | None = None
    refused: bool
    model_version: str
    latency_ms: int
    created_at: datetime
