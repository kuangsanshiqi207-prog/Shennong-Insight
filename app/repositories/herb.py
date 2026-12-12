"""药材仓库。"""
from __future__ import annotations

from app.models.herb import Herb
from app.repositories.base import BaseRepository


class HerbRepository(BaseRepository[Herb]):
    model = Herb
