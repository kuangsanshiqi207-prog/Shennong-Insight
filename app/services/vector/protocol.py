"""向量检索服务接口。

只做"query → 相关片段"，不重排、不生成。embedding 模型在 integration/embedding.py，
pgvector 的 SQL 在 repositories/corpus.py。
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class VectorService(ABC):
    @abstractmethod
    async def search(self, query: str, top_k: int = 5) -> list[dict]:
        """返回 [{chunk_id, doc_id, title, section, text, source, score}]，按相似度倒序。"""
