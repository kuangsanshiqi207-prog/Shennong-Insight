"""Offline integrity, alias resolution and retrieval tests on repository data."""
import asyncio
from collections import defaultdict

from app.services.kg.service import get_service
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import HybridRetriever, entry_context
from app.services.rag.service import GroundedRagService
from app.services.rag.understanding.aliases import AliasIndex, entry_map
from app.services.rag.understanding.entities import resolve_turn_scope


async def check():
    engine = HybridRetriever(None, include_pending=True)
    coordinator = RetrievalCoordinator(get_service(), engine)
    service = GroundedRagService(None, coordinator, mode="local")
    docs = defaultdict(list)
    for i, row in enumerate(engine.rows):
        docs[row["doc_id"]].append(i)
    assert len({r["title"] for r in engine.rows}) == 7
    for indices in docs.values():
        text = ""
        for i in sorted(indices, key=lambda j: engine.rows[j]["start"]):
            row = engine.rows[i]
            start, end = row["start"], row["end"]
            assert 0 <= start <= len(text) < end and len(row["text"]) == end-start
            assert text[start:] == row["text"][:len(text)-start], row["chunk_id"]
            text += row["text"][len(text)-start:]
        if len(indices) > 1:
            anchor = indices[-1]
            selected = entry_context(engine.rows, indices, [anchor], {"【释名】"}, 4)
            assert anchor == selected[0] and indices[-2] in selected
            assert set(selected) <= set(indices) and len(selected) == len(set(selected))
    print("PASS contiguous entries", len(docs), "chunks", len(engine.rows))
    index = AliasIndex(engine.rows)
    for alias, entries in index.reverse.items():
        scope, choices = resolve_turn_scope(alias, coordinator)
        if len(entries) > 1:
            assert not scope and entries <= set(choices), alias
        else:
            assert scope and scope.name in entries, alias
            result = await service.ask(question=f"{alias}是什么药")
            assert result["route"] == "VECTOR" and result.get("entry") == scope.name, alias
            assert result["citations"] and all(alias in ref["snippet"] for ref in result["citations"]), alias
    for name, variants in entry_map().items():
        assert set(variants) <= set(engine.names)
        assert set(variants) <= set(resolve_turn_scope(name, coordinator)[0].entries)
    for q, expected in (("王连是什么药", "黄连"), ("古籍中的干归是什么", "当归"),
                        ("黄花地丁指什么", "蒲公英")):
        answer = await service.ask(question=q)
        assert answer["entry"] == expected and answer["route"] == "VECTOR", answer
        assert len({r["title"] for r in answer["citations"]}) >= 2
    ambiguous = await service.ask(question="神草是什么药", entry="甘草")
    assert ambiguous["reason"] == "CLARIFY" and len(ambiguous["candidates"]) >= 2
    for name, entry in (("黄芪", "黄耆"), ("干姜", "干姜")):
        result = await service.ask(question=f"《本草纲目》中{name}的记载")
        assert result["citations"] and all(entry in r["section"] for r in result["citations"]), result
    coordinator.preview = True
    assert (await service.ask(question="王连是什么药"))["refused"]
    print("PASS", len(index.forward), "entries", len(index.reverse), "alias names")


if __name__ == "__main__":
    asyncio.run(check())
