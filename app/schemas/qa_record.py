"""问答记录出参（Pydantic）。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class QaRecordRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    qa_id: str
    session_id: str
    user_id: str | None = None
    context_id: str
    plant_id: str | None = None
    question: str
    answer: str
    citations: list | None = None
    refused: bool
    created_at: datetime
