"""植物主数据（SRS §3.7.1 表 1）。"""
from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Plant(Base):
    __tablename__ = "plant"

    plant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name_zh: Mapped[str] = mapped_column(String(32))
    name_latin: Mapped[str | None] = mapped_column(String(64))
    no: Mapped[str | None] = mapped_column(String(8))
    tier: Mapped[str | None] = mapped_column(String(4))
