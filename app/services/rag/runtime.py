"""Process-wide retrieval dependencies and per-session SQLite stores."""
import json
from pathlib import Path

from app.core.config import settings
from .coordinator import RetrievalCoordinator
from .local_context import LocalContexts
from .service import GroundedRagService


class DemoSearch:
    async def search(self, query, *, entries, book, **kwargs):
        if "甘草" not in entries or book is not None or "别名" not in query:
            return []
        # Synthetic fixture only. Never mark real pending sources as licensed.
        return [dict(title="联调示例（模拟资料）", section="甘草·别名", doc_id="demo",
                     chunk_id="demo-1", text="模拟条目：甘草别名蜜草。", license="授权")]


class DemoLLM:
    async def chat(self, messages, **kwargs):
        return json.dumps({"claims": [{"id": 1, "claim": "联调示例：甘草别名蜜草。",
                                       "quote": "甘草别名蜜草"}]})


def contexts(owner):
    folder = Path(settings.rag_data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    name = "demo.sqlite3" if settings.mock_mode else "qa.sqlite3"
    return LocalContexts(folder / name, owner)


class QaRuntime:
    def __init__(self):
        self.llm = None
        if settings.mock_mode:
            self.coordinator = RetrievalCoordinator(None, DemoSearch())
            self.llm = DemoLLM()
            return
        if len(settings.jwt_secret.encode()) < 32:
            raise ValueError("Set SN_JWT_SECRET to a strong secret of at least 32 bytes")
        from app.services.vector.local import LocalVectorService
        from .retrieval import HybridRetriever
        from .kg_adapter import SnapshotKG

        kg = SnapshotKG(settings.kg_snapshot_dir) if settings.kg_snapshot_dir else None
        self.coordinator = RetrievalCoordinator(kg, HybridRetriever(LocalVectorService()))

    def service(self, owner):
        return GroundedRagService(contexts(owner), self.coordinator, self.llm)
