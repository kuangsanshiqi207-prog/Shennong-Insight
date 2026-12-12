"""会话上下文值对象：识别与问答共用的 Scope。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Scope:
    name: str
    herb_id: str | None = None
    entries: tuple[str, ...] = ()
