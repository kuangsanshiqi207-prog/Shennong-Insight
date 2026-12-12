"""进程级上下文仓库工厂：按 owner（guest:会话ID / user:用户ID）绑定各自的 SQLite 仓库。"""
from pathlib import Path

from app.core.config import settings

from .store import LocalContexts


def contexts(owner):
    folder = Path(settings.context_data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = "demo.sqlite3" if settings.mock_mode else "qa.sqlite3"
    return LocalContexts(folder / name, owner)
