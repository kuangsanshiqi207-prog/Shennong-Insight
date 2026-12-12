"""识别记录仓库。"""
from __future__ import annotations

from sqlalchemy import select

from app.models.recognize_record import RecognizeRecord
from app.repositories.base import BaseRepository


class RecognizeRecordRepository(BaseRepository[RecognizeRecord]):
    model = RecognizeRecord

    async def list_by_user(
        self, user_id: str, limit: int = 20, offset: int = 0
    ) -> list[RecognizeRecord]:
        """某用户的历史识别记录（新的在前）。"""
        stmt = (
            select(RecognizeRecord)
            .where(RecognizeRecord.user_id == user_id)
            .order_by(RecognizeRecord.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
