"""方剂出参（Pydantic）。`usage` 禁止外发，故不在本 schema。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class FormulaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    formula_id: str
    name: str
    source: str
    indications: str | None = None
    caution_note: str | None = None
