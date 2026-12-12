"""会话上下文（SRS §3.7.1 表 8，`expires_at` = 创建后 +30min）。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SessionContext(Base):
    __tablename__ = "session_context"

    context_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    # 与 recognize_record 1—1
    record_id: Mapped[str] = mapped_column(String(36))
    session_id: Mapped[str] = mapped_column(String(36))
    plant_id: Mapped[str] = mapped_column(String(64))
    confidence: Mapped[float] = mapped_column(Float)
    card_snapshot: Mapped[dict | None] = mapped_column(JSON)
    degraded: Mapped[bool] = mapped_column(Boolean)
    history: Mapped[list | None] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
