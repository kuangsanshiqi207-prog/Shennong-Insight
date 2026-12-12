"""药材主数据（SRS §3.7.1 表 2）。

注意：`dosage`（用量）禁止对外输出，仅管理端可读写。
"""
from __future__ import annotations

from sqlalchemy import JSON, Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Herb(Base):
    __tablename__ = "herb"

    herb_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(20))
    latin: Mapped[str | None] = mapped_column(String(64))
    aliases: Mapped[list | None] = mapped_column(JSON)
    medicinal_part: Mapped[str | None] = mapped_column(String(32))
    plant_latin: Mapped[str | None] = mapped_column(String(64))
    toxic: Mapped[bool] = mapped_column(Boolean, default=False)
    origin_plant: Mapped[str | None] = mapped_column(String(300))
    nature: Mapped[str | None] = mapped_column(String(50))
    meridians: Mapped[list | None] = mapped_column(JSON)
    efficacy: Mapped[list | None] = mapped_column(JSON)
    indications: Mapped[list | None] = mapped_column(JSON)
    processing: Mapped[str | None] = mapped_column(String(200))
    dosage: Mapped[str | None] = mapped_column(String(100))
    storage: Mapped[str | None] = mapped_column(String(100))
    identification: Mapped[str | None] = mapped_column(String(300))
    contraindications: Mapped[list | None] = mapped_column(JSON)
    field_sources: Mapped[dict | None] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(100))
