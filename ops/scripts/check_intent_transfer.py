"""Offline cross-herb intent transfer, source scope and semantic abstention."""

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.services.context.store import LocalContexts
from app.services.kg.service import get_service
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import local_retriever
from app.services.rag.service import GroundedRagService
from app.services.rag.understanding.intent import infer_labels

HERBS = ("甘草", "人参", "当归", "黄连", "半夏", "干姜", "白芷", "薄荷", "茯苓", "大黄")


async def main():
    retriever = local_retriever(include_pending=True)
    vector = retriever.vector
    assert vector is not None, "Local BGE required"
    coordinator = RetrievalCoordinator(get_service(), retriever)
    client = SimpleNamespace(chat=AsyncMock(return_value='{"intents":["population"]}'))
    source = "《本草纲目》"
    assert await infer_labels(source + "中甘草有什么讲究", "甘草", client) == [
        source,
        "人群禁忌",
    ]
    client.chat.assert_awaited_once()
    client.chat.reset_mock()
    assert await infer_labels("《未知书》甘草有什么讲究", "甘草", client) == []
    client.chat.assert_not_awaited()
    with tempfile.TemporaryDirectory(dir="ops/data") as tmp:
        store = LocalContexts(Path(tmp) / "qa.db", "offline")
        qa = GroundedRagService(store, coordinator, mode="local")
        for name in HERBS:
            row = await qa.ask(question=f"古籍中怎么记载{name}的禁忌")
            assert (
                row["entry"] == name and row["route"] == "VECTOR" and row["citations"]
            ), row
            for ref in row["citations"]:
                assert name in ref["section"], ref
                assert not any(
                    t in ref["snippet"]
                    for t in (
                        "反胃",
                        "相反如此",
                        "恶水涌出",
                        "一名",
                        "【释名】",
                        "忌说话",
                    )
                ), ref
        for text, expected in [("偏温还是偏凉", "性味"), ("何时采最好", "采收")]:
            for name in HERBS[:3]:
                labels = await infer_labels(
                    f"{source}中{name}{text}？", name, None, vector
                )
                assert labels == [source, expected], (text, labels)
        first = await qa.ask(question="《本草纲目》中甘草哪些人用不得")
        assert first["citations"], first
        for name in ("人参", "半夏"):
            row = await qa.ask(first["context_id"], "那" + name + "呢？")
            assert (
                row["entry"] == name
                and "人群禁忌" in row["answer"]
                and row["citations"]
            ), row
            assert all(
                c["title"] == "本草纲目" and name in c["section"]
                for c in row["citations"]
            ), row
        missing = await qa.ask(first["context_id"], "那当归呢？")
        assert (
            missing["refused"]
            and not missing["citations"]
            and source in missing["answer"]
        ), missing
        explicit = await qa.ask(first["context_id"], "人参的性味")
        assert explicit["route"] == "KG" and "人群禁忌" not in explicit["answer"], (
            explicit
        )
    print(
        "PASS 10 herbs, semantic paraphrases, source inheritance and missing evidence"
    )


if __name__ == "__main__":
    asyncio.run(main())
