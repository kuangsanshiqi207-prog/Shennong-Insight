"""问答记录（SRS §3.7.1 表 6）。"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class QaRecord(Base):
    __tablename__ = "qa_record"

    qa_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(36))
    user_id: Mapped[str | None] = mapped_column(String(36))
    context_id: Mapped[str] = mapped_column(String(36))
    plant_id: Mapped[str | None] = mapped_column(String(64))
    question: Mapped[str] = mapped_column(String(200))
    answer: Mapped[str] = mapped_column(String(500))
    citations: Mapped[list | None] = mapped_column(JSON)
    refused: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
