"""应用配置包：所有设置项集中在这里。

历史代码里 `from app.core.config import settings / Settings / MAX_QUESTION_CHARS /
JWT_SECRET_PLACEHOLDER` 继续可用；按域细分的常量见各子模块：

- paths.py        —— 仓库内静态路径
- models.py       —— 外部模型标识（BGE / DeepSeek）
- recognition.py  —— 识别链路固定参数
- rag.py          —— RAG 配额 / 预算 / 阈值
- kg.py           —— 知识图谱接入与结构约定
- settings.py     —— 可被 SN_* 环境变量覆盖的运行配置
"""
from __future__ import annotations

from .settings import (
    JWT_SECRET_PLACEHOLDER,
    MAX_QUESTION_CHARS,
    Settings,
    settings,
)

__all__ = [
    "JWT_SECRET_PLACEHOLDER",
    "MAX_QUESTION_CHARS",
    "Settings",
    "settings",
]
