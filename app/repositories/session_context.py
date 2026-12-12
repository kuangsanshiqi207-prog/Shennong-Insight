"""会话上下文仓库。"""
from __future__ import annotations

from sqlalchemy import select

from app.models.session_context import SessionContext
from app.repositories.base import BaseRepository


class SessionContextRepository(BaseRepository[SessionContext]):
    model = SessionContext

    async def get_by_record_id(self, record_id: str) -> SessionContext | None:
        """按识别记录找会话上下文（两者 1—1）。"""
        stmt = select(SessionContext).where(SessionContext.record_id == record_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
