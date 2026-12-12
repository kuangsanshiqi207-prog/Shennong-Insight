"""问答记录仓库。"""
from __future__ import annotations

from app.models.qa_record import QaRecord
from app.repositories.base import BaseRepository


class QaRecordRepository(BaseRepository[QaRecord]):
    model = QaRecord
