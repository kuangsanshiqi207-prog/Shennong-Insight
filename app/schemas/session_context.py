"""会话上下文出参（Pydantic）。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SessionContextRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    context_id: str
    record_id: str
    session_id: str
    plant_id: str
    confidence: float
    card_snapshot: dict | None = None
    degraded: bool
    history: list | None = None
    expires_at: datetime
