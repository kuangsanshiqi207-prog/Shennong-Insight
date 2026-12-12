"""语料切片仓库。

向量检索（pgvector）暂未接入：`vector` 列目前是 JSON 占位，
等 pgvector 启用后在此补 `search_similar` 查询。
"""
from __future__ import annotations

from app.models.corpus_chunk import CorpusChunk
from app.repositories.base import BaseRepository


class CorpusChunkRepository(BaseRepository[CorpusChunk]):
    model = CorpusChunk
