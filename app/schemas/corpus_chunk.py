"""语料切片出参（Pydantic）。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class CorpusChunkRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    chunk_id: str
    doc_id: str
    title: str
    section: str | None = None
    source: str
    license: str
    text: str
    vector: list | None = None
