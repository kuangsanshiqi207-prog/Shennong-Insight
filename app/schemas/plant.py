"""植物出参（Pydantic）。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class PlantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    plant_id: str
    name_zh: str
    name_latin: str | None = None
    no: str | None = None
    tier: str | None = None
