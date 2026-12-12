"""药材出参（Pydantic）。`dosage` 禁止外发，故不在本 schema。"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class HerbRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    herb_id: str
    name: str
    latin: str | None = None
    aliases: list | None = None
    medicinal_part: str | None = None
    plant_latin: str | None = None
    toxic: bool = False
    origin_plant: str | None = None
    nature: str | None = None
    meridians: list | None = None
    efficacy: list | None = None
    indications: list | None = None
    processing: str | None = None
    storage: str | None = None
    identification: str | None = None
    contraindications: list | None = None
    field_sources: dict | None = None
    source: str
