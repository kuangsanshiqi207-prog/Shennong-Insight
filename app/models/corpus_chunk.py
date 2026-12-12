"""古籍语料切片（SRS §3.7.1 表 5）。

`vector` 为嵌入向量，接入 pgvector 后应改用 `pgvector.sqlalchemy.Vector(dim)`，
当前以 JSON 占位以便在不装 pgvector 时也能 import。
"""
from __future__ import annotations

from sqlalchemy import JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CorpusChunk(Base):
    __tablename__ = "corpus_chunk"

    chunk_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    doc_id: Mapped[str] = mapped_column(String(12))
    title: Mapped[str] = mapped_column(String(50))
    section: Mapped[str | None] = mapped_column(String(50))
    source: Mapped[str] = mapped_column(String(100))
    # enum: 公版 / 授权
    license: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(String(1000))
    vector: Mapped[list] = mapped_column(JSON)
