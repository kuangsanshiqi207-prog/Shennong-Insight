"""管理端服务接口。

只服务管理后台，鉴权在 api/routes/（role=admin）完成。
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class AdminService(ABC):
    @abstractmethod
    async def upsert_herb(self, data: dict, operator: str) -> dict:
        """新增/更新药材：校验编码唯一、来源必填，写入后记录变更日志。"""

    @abstractmethod
    async def reindex(self, scope: str, doc_ids: list[str] | None = None) -> dict:
        """触发索引重建（corpus / graph / all）。失败回滚，不进入半更新状态。"""
