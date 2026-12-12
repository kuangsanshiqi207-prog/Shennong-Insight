"""方剂仓库。"""
from __future__ import annotations

from app.models.formula import Formula
from app.repositories.base import BaseRepository


class FormulaRepository(BaseRepository[Formula]):
    model = Formula
