from types import SimpleNamespace

from app.services.rag.generation.formatter import render_local


def render(question, snippet):
    request = SimpleNamespace(
        question=question, scope=SimpleNamespace(name="枸杞子"),
        decision=SimpleNamespace(compat=False, route="VECTOR"), fields=(), card={"part": "成熟果实"},
    )
    refs = [dict(source_type="VECTOR", section="枸杞", title="本草图经", snippet=snippet)]
    return render_local(request, "原始回答", refs)


def test_color_before_evidence():
    snippet = "六月、七月生小红紫花；随便结红实，形微长如枣核。"
    answer = render("枸杞的颜色", snippet)
    assert answer.startswith("枸杞子的果实是红色。")
    assert "《本草图经》中提到“结红实”[1]" in answer
    assert render("枸杞花是什么颜色", snippet).startswith("枸杞子的花是红紫色。")
    assert render("枸杞的颜色", "生小红紫花。").startswith("现有引文不足")
    assert render("枸杞的颜色原文", snippet) == "原始回答"


def test_conditions_and_conflicts():
    assert "不足" in render("果实的颜色", "果实不呈红色，花白。")
    assert "不足" in render("果实的颜色", "果实初绿后红。")
    assert "红色、黄色" in render("果实的颜色", "果实红色；果实黄色。")
    assert "叶如竹叶" in render("叶是什么形状", "叶如竹叶，生白花。")


def test_offline_qa_across_subjects(tmp_path):
    import asyncio

    from app.services.context.store import LocalContexts
    from app.services.kg.service import SnapshotKGService
    from app.services.rag.search.coordinator import RetrievalCoordinator
    from app.services.rag.search.retrieval import HybridRetriever
    from app.services.rag.service import GroundedRagService

    async def case():
        coordinator = RetrievalCoordinator(
            SnapshotKGService(), HybridRetriever(None, include_pending=True)
        )
        service = GroundedRagService(
            LocalContexts(tmp_path / "qa.db", "traits"), coordinator, mode="local"
        )
        plant = await service.ask(question="枸杞的颜色")
        assert plant["entry"] == "枸杞"
        assert "果实是红色" in plant["answer"].splitlines()[0]
        follow = await service.ask(plant["context_id"], "它的叶是什么形状")
        assert "叶如石榴叶" in follow["answer"]
        for question, expected in [
            ("枸杞子的颜色", "果实是红色"),
            ("菊花的颜色", "白色、黄色"),
            ("黄芪的药用部位", "根"),
            ("甘草的性味", "甘，平"),
        ]:
            result = await service.ask(question=question)
            assert expected in result["answer"].splitlines()[0], result
            assert result["citations"]
            if question == "枸杞子的颜色":
                assert "花" not in result["answer"]

    asyncio.run(case())
