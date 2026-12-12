"""方剂主数据（SRS §3.7.1 表 3）。

注意：`usage`（用法）禁止对外输出，仅管理端可读写。
"""
from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Formula(Base):
    __tablename__ = "formula"

    formula_id: Mapped[str] = mapped_column(String(12), primary_key=True)
    name: Mapped[str] = mapped_column(String(30))
    source: Mapped[str] = mapped_column(String(100))
    indications: Mapped[str | None] = mapped_column(String(500))
    usage: Mapped[str | None] = mapped_column(String(200))
    caution_note: Mapped[str | None] = mapped_column(String(200))
