import asyncio

from app.services.context.scope import Scope
from app.services.context.store import LocalContexts
from app.services.kg.service import SnapshotKGService
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.service import GroundedRagService


def test_formula_followup(tmp_path):
    async def case():
        kg = SnapshotKGService()
        store = LocalContexts(tmp_path / "qa.db", "test")
        herb = kg.resolve_herb("枸杞子")
        uid = await store.create(Scope("枸杞子", herb["herb_id"], ("枸杞子",)))
        service = GroundedRagService(store, RetrievalCoordinator(kg, None), mode="course-llm")
        listing = await service.ask(uid, "有哪些含它的经典方剂？")
        assert listing["citations"], listing
        detail = await service.ask(uid, "介绍一下第二味方剂")
        assert "山东阿胶膏" in detail["answer"]
        assert "补益气血" in detail["answer"]
        assert "五子衍宗丸" not in detail["answer"]
        assert [r["doc_id"] for r in detail["citations"]] == [listing["citations"][1]["doc_id"]]
        assert (await service.ask(uid, "第9个方剂"))["reason"] == "CLARIFY"
        third = await service.ask(uid, "第三个方剂呢？")
        assert "五子衍宗丸" in third["answer"]

    asyncio.run(case())
