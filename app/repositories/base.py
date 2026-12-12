"""通用仓库基类：封装「按主键查 / 增 / 删 / 查列表」四个每张表都要的操作。

子类只要做两件事：
1. `model = 某张表的 ORM 模型`（告诉基类管哪张表）
2. 补自己特有的查询（例如 UserRepository.get_by_account）
"""
from __future__ import annotations

from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, pk: str) -> ModelT | None:
        """按主键查一条，没有则返回 None。"""
        return await self.session.get(self.model, pk)

    async def create(self, obj: ModelT) -> ModelT:
        """新增一条；真正落库由 get_session 在请求结束统一 commit。"""
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def delete(self, obj: ModelT) -> None:
        """删除一条（obj 需来自同一个 session）。"""
        await self.session.delete(obj)

    async def list(self, limit: int = 100, offset: int = 0) -> list[ModelT]:
        """查列表（分页）；过滤、排序等具体条件由子类自己写。"""
        result = await self.session.execute(
            select(self.model).limit(limit).offset(offset)
        )
        return list(result.scalars().all())
