"""Process-wide retrieval dependencies and per-session service assembly."""

import json

from app.core.config import settings
from app.services.context.runtime import contexts

from .search.coordinator import RetrievalCoordinator
from .service import GroundedRagService

# Synthetic fixtures, isolated from real data and model calls.
DEMO_ALIASES = {"甘草": ("demo", "蜜草"), "薄荷": ("demo-mint", "蕃荷菜")}


class DemoSearch:
    async def search(self, query, *, entries, book, **kwargs):
        if book is not None or not any(
            word in query for word in ("别名", "又叫", "又称", "异名")
        ):
            return []
        names = [name for name in DEMO_ALIASES if name in query]
        if len(names) != 1 or names[0] not in entries:
            return []
        name = names[0]
        doc, alias = DEMO_ALIASES[name]
        return [
            {
                "title": "联调示例（模拟资料）",
                "section": f"{name}·别名",
                "doc_id": doc,
                "chunk_id": f"{doc}-1",
                "text": f"模拟条目：{name}别名{alias}。",
                "license": "授权",
            }
        ]


class DemoLLM:
    async def chat(self, messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        source = payload["sources"][0]
        quote = source["text"].removeprefix("模拟条目：")
        return json.dumps(
            {
                "paragraphs": [
                    {
                        "text": "联调示例：" + quote,
                        "refs": [{"id": source["id"], "quote": quote}],
                    }
                ]
            }
        )


class QaRuntime:
    def __init__(self):
        self.llm = None
        if settings.mock_mode:
            self.coordinator = RetrievalCoordinator(None, DemoSearch())
            self.llm = DemoLLM()
            return
        if len(settings.jwt_secret.encode()) < 32:
            raise ValueError(
                "Set SN_JWT_SECRET to a strong secret of at least 32 bytes"
            )

        from app.services.kg.service import get_service

        from .search.retrieval import local_retriever

        # 正式链路只接同事真实 KG 单例；旧 herb_table 快照已淘汰。
        kg = get_service()
        if settings.rag_mode not in ("local", "course-llm", "strict"):
            raise ValueError("Unknown SN_RAG_MODE")
        retriever = local_retriever(include_pending=settings.rag_mode != "strict")
        self.coordinator = RetrievalCoordinator(
            kg,
            retriever,
            timeout=settings.rag_retrieval_timeout_s,
            top_k=settings.rag_top_k,
        )

    def service(self, owner):
        return GroundedRagService(
            contexts(owner),
            self.coordinator,
            self.llm,
            mode="strict" if settings.mock_mode else settings.rag_mode,
        )
