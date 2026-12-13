"""会话上下文值对象：识别与问答共用的 Scope。"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Scope:
    name: str
    herb_id: str | None = None
    entries: tuple[str, ...] = ()
    # 识别 Top-1 置信度（0~1），仅识别建上下文时写入；自由问答解析的 Scope 为 None。
    confidence: float | None = None
