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
    answer = render("枸杞子的果实颜色", snippet)
    assert answer.startswith("枸杞子的果实是红色。")
    assert "《本草图经》中提到“结红实”[1]" in answer
    assert render("枸杞花是什么颜色", snippet).startswith("枸杞子的花是红紫色。")
    assert render("枸杞子的果实颜色", "生小红紫花。").startswith("现有引文不足")
    assert render("枸杞的颜色原文", snippet) == "原始回答"


def test_conditions_and_conflicts():
    assert "不足" in render("果实的颜色", "果实不呈红色，花白。")
    assert "不足" in render("果实的颜色", "果实初绿后红。")
    assert "黄色、白色" in render("花的颜色", "花黄、白。")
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
        broad = await service.ask(question="甘草的颜色")
        summary = broad["answer"].splitlines()[0]
        assert all(v in summary for v in ("苗是青色", "花是紫色", "茎是赤黄色", "根皮是红色")), broad
        assert "不足" not in summary and broad["citations"]
        specific = await service.ask(broad["context_id"], "它的花是什么颜色？")
        assert specific["answer"].startswith("甘草的花是紫色。"), specific
        root = await service.ask(question="甘草的根是什么颜色")
        assert "花是紫色" not in root["answer"].splitlines()[0]
        for herb, parts in [
            ("五味子", ("花", "茎")),
            ("枸杞子", ("花", "果实")),
            ("菊花", ("花", "茎")),
            ("人参", ("根", "花")),
            ("丹参", ("根", "花")),
        ]:
            result = await service.ask(question=herb + "的颜色")
            summary = result["answer"].splitlines()[0]
            assert all(part in summary.replace(herb + "的", "") for part in parts), result
            assert result["citations"] and "不足" not in summary
        plant = await service.ask(question="枸杞的颜色")
        assert plant["entry"] == "枸杞"
        assert "果实是红色" in plant["answer"].splitlines()[0]
        follow = await service.ask(plant["context_id"], "它的叶是什么形状")
        assert "叶如石榴叶" in follow["answer"]
        for question, expected in [
            ("枸杞子的果实颜色", "果实是红色"),
            ("菊花的颜色", "白色、黄色"),
            ("黄芪的药用部位", "根"),
            ("甘草的性味", "甘，平"),
        ]:
            result = await service.ask(question=question)
            assert expected in result["answer"].splitlines()[0], result
            assert result["citations"]
            if question == "枸杞子的果实颜色":
                assert "花" not in result["answer"]

    asyncio.run(case())


def test_trait_search_fallback():
    import asyncio
    from unittest.mock import AsyncMock, patch

    from app.services.kg.service import SnapshotKGService
    from app.services.rag.search import web_search
    from app.services.rag.search.coordinator import RetrievalCoordinator
    from app.services.rag.search.retrieval import HybridRetriever
    from app.services.rag.service import GroundedRagService

    async def case():
        coordinator = RetrievalCoordinator(
            SnapshotKGService(), HybridRetriever(None, include_pending=True)
        )
        offline = SimpleNamespace(chat=AsyncMock(side_effect=RuntimeError("offline")))
        service = GroundedRagService(None, coordinator, llm=offline, mode="course-llm")
        text = "甘草根颜色为黄色"
        ref = dict(source_type="WEB", title="模拟资料", snippet=text,
                   section="测试", doc_id="mock", url="https://example.edu.cn/")
        with patch.object(web_search, "search", AsyncMock(return_value=[(text, [ref])])) as search:
            q = "甘草的根是什么颜色"
            await service.ask(question=q, web_mode="off")
            await service.ask(question="甘草的颜色", web_mode="auto")
            search.assert_not_awaited()
            result = await service.ask(question=q, web_mode="auto")
            assert result["route"] == "WEB" and text in result["answer"], result
            topic = search.await_args.args[0]
            assert "根颜色" in topic
            assert list(web_search.relevant_herb_parts(topic, [(text, [ref])]))
            assert not list(web_search.relevant_herb_parts(topic, [("甘草花颜色为紫色", [ref])]))
            search.return_value = "timeout"
            partial = await service.ask(question=q, web_mode="auto")
            assert "超时" in partial["answer"] and partial["citations"]
            search.reset_mock()
            await service.ask(question="牡丹皮的颜色", web_mode="auto")
            search.assert_awaited_once()

    asyncio.run(case())


def test_web_trait_citations(tmp_path):
    import asyncio
    from unittest.mock import patch
    import httpx
    from app.services.rag.search import web_search as web

    fake = SimpleNamespace(mock_mode=False, llm_api_key="mock", llm_api_base=web.LLM_BASE_URL,
                           llm_model=web.LLM_MODEL_FLASH, context_data_dir=tmp_path, web_daily_limit=5)
    url = "https://www.example.edu.cn/test"
    text = "模拟药材的根颜色为黄色"
    message = dict(content=text, server_tool_calls=[dict(calls=[
        dict(type="deepseek_web_search", status="completed", sources=[dict(url=url)])
    ])], annotations=[dict(type="url_citation", url_citation=dict(
        url=url, start_index=0, end_index=len(text)))])
    transport = httpx.MockTransport(lambda req: httpx.Response(
        200, json=dict(choices=[dict(finish_reason="stop", message=message)])))
    client = httpx.AsyncClient
    with patch.object(web, "settings", fake), patch.object(
        web.httpx, "AsyncClient", lambda **kw: client(transport=transport, **kw)
    ):
        topic = "中药科普：模拟药材，根颜色，公开资料，测试"
        result = asyncio.run(web.supplement(topic))
        assert result["route"] == "WEB" and result["citations"][0]["url"] == url
        wrong = asyncio.run(web.supplement(topic.replace("根颜色", "花颜色")))
        assert wrong["reason"] == "WEB_UNVERIFIED"
