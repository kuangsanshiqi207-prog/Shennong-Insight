"""No external requests. Exercise routing, cache, citation offsets and failure recovery."""
import asyncio
import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from app.core.config.models import (
    LLM_BASE_URL,
    LLM_CHAT_COMPLETIONS,
    LLM_MODEL_FLASH,
)
from app.schemas.qa import Answer, AskRequest
from app.services.rag.search import web_search as web
from app.services.rag.service import GroundedRagService


async def run(folder):
    class FakeSettings:
        def __init__(self):
            self.context_data_dir = folder
            self.mock_mode = False
            self.llm_api_base = LLM_BASE_URL
            self.llm_api_key = "mock"
            self.llm_model = LLM_MODEL_FLASH

        @property
        def web_daily_limit(self):
            return int(os.getenv("SN_WEB_DAILY_LIMIT", "0"))

    fake = FakeSettings()
    calls = []
    text = "这是模拟的药食同源定义。"
    url = "https://www.nhc.gov.cn/example"
    source = dict(title="示例来源", url=url)
    ref = dict(url=url, start_index=0, end_index=len(text))
    message = dict(content=text + "不带引用的内容。",
                   annotations=[dict(type="url_citation", url_citation=ref)],
                   server_tool_calls=[dict(calls=[dict(type="deepseek_web_search", status="completed",
                                                       sources=[source])])])
    assert web.cited_passages(message)[0][0] == text[:-1]
    for bad in ("https://nhc.gov.cn.invalid/", "https://nhc.gov.cn@evil.com", "javascript:alert(1)"):
        assert not web.trusted(bad)
    with patch.dict(ref, {"end_index": 1000}):
        assert not web.cited_passages(message)
    with patch.dict(ref, {"url": url + "/forged"}):
        assert not web.cited_passages(message)
    assert not web.cited_passages(dict(message, server_tool_calls=[]))
    assert not web.topic_for("药食同源，我的电话是13800000000", None, None)

    def respond(request):
        assert request.url == LLM_BASE_URL + LLM_CHAT_COMPLETIONS
        body = json.loads(request.content)
        assert body["tools"] == [{"type": "deepseek_web_search"}]
        assert "13800000000" not in str(body)
        calls.append(body)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": message}]})

    class LocalLLM:
        async def chat(self, *args, **kw):
            return '{"route":"GENERAL","answer":"普通问答"}'

    client = httpx.AsyncClient
    transport = httpx.MockTransport(respond)
    service = GroundedRagService(None, None, LocalLLM(), mode="course-llm")
    with (patch.object(web, "settings", fake), patch.dict(os.environ, SN_WEB_DAILY_LIMIT="2"),
          patch.object(web.httpx, "AsyncClient", side_effect=lambda **kw: client(transport=transport, **kw))):
        async def ask(q, mode):
            req = AskRequest(question=q, web_mode=mode)
            return Answer(**await service.ask(**req.model_dump()))

        assert (await ask("什么是药食同源", "off")).route == "GENERAL"
        assert (await ask("什么是归经", "auto")).route == "CONCEPT"
        assert (await ask("我该吃什么药", "on")).refused
        assert not calls
        for _ in range(2):
            result = await ask("什么是药食同源", "auto")
            assert result.route == "WEB" and result.source_types == ["WEB"]
            assert result.answer == text + "[1]"
        assert len(calls) == 1
        with patch.dict(message, {"content": "这是模拟的归经术语解释。"}):
            combined = await ask("什么是归经", "on")
            assert combined.source_types == ["TERM", "WEB"] and "[2]" in combined.answer
        assert (await ask("什么是道地药材", "auto")).reason == "WEB_LIMIT"
        assert len(calls) == 2
        with patch.object(web, "search", side_effect=TimeoutError):
            fallback = await ask("什么是归经", "on")
            assert fallback.route == "CONCEPT" and "超时" in fallback.answer
        with patch.object(web, "search", return_value="unverified"):
            assert (await ask("什么是中药饮片", "auto")).reason == "WEB_UNVERIFIED"
        from app.services.kg.service import get_service
        from app.services.rag.search.coordinator import RetrievalCoordinator
        # Simulate a missing card independently of the installed KG snapshot.
        kg = get_service()
        async def missing_card(herb_id):
            card = await kg.get_card(herb_id)
            return None if card and card["name"] == "黄芪" else card
        service.coordinator = RetrievalCoordinator(SimpleNamespace(
            _repo=kg._repo, resolve_herb=kg.resolve_herb, get_card=missing_card,
            get_formulas=kg.get_formulas,
        ), None)
        sample = "黄芪的功效为模拟测试字段。"
        with (patch.dict(message, {"content": sample}), patch.dict(ref, {"end_index": len(sample)}),
              patch.dict(os.environ, SN_WEB_DAILY_LIMIT="6")):
            one = await ask("黄芪有什么功效", "auto")
            assert one.entry == "黄芪" and one.route == "WEB" and sample in one.answer, one
            both = await ask("人参和黄芪的功效", "auto")
            assert both.route == "HYBRID" and both.citations[-1].source_type == "WEB", both
            assert sample + f"[{len(both.citations)}]" in both.answer
            assert len(calls) == 3
            assert (await ask("黄芪的剂量", "on")).refused
            assert (await ask("黄芪有什么功效", "off")).refused
            # A general efficacy summary must not masquerade as a classical reference.
            assert (await ask("古籍中黄芪的记载", "auto")).reason == "WEB_UNVERIFIED"
            assert len(calls) == 4
            with patch.dict(message, {"content": sample.replace("黄芪", "人参")}):
                assert (await ask("黄芪的别名", "auto")).refused
            with patch.object(web, "search", return_value="timeout") as search:
                failed = await ask("黄芪的功效", "on")
                assert failed.reason == "WEB_TIMEOUT"
                search.assert_awaited_once()
            with patch.object(web, "search", return_value="timeout") as search:
                assert (await ask("人参的功效", "auto")).route == "KG"
                search.assert_not_awaited()
        with patch.dict(os.environ, SN_WEB_DAILY_LIMIT="0"):
            for q, label in [
                ("黄芪的归经", "归经"),
                ("黄芪的药用部位", "药用部位"),
                ("黄芪的主治", "主治"),
                ("黄芪的炮制", "炮制"),
                ("黄芪的别名", "别名"),
                ("黄芪的主要成分", "成分"),
                ("含黄芪的方剂有哪些", "方剂"),
            ]:
                summary = f"黄芪的{label}模拟资料。" if label != "方剂" else "模拟方剂包含黄芪。"
                with patch.dict(message, content=summary), patch.dict(ref, end_index=len(summary)):
                    result = await ask(q, "auto")
                    assert result.route == "WEB" and summary in result.answer, (q, result)
                    assert label in calls[-1]["messages"][0]["content"]
            with patch.object(web, "search", AsyncMock()) as search:
                await ask("不要联网，黄芪的功效和归经", "auto")
                search.assert_not_awaited()
            async def partial_card(herb_id):
                return dict(await kg.get_card(herb_id), meridian=[])
            summary = "人参的归经模拟资料。"
            with (patch.object(service.coordinator.kg, "get_card", partial_card),
                  patch.dict(message, content=summary), patch.dict(ref, end_index=len(summary))):
                mixed = await ask("人参的功效和归经", "auto")
                assert mixed.route == "HYBRID" and summary in mixed.answer, mixed
                assert {"KG", "WEB"} == {c.source_type for c in mixed.citations}
                prompt = calls[-1]["messages"][0]["content"]
                assert "归经" in prompt and "功效" not in prompt
            for q, summary in [
                ("《本草纲目》中黄芪的禁忌", "《本草纲目》中黄芪禁忌的模拟文献概述。"),
                ("黄芪的采收", "黄芪的采收模拟资料。"),
                ("黄芪如何贮藏", "黄芪的贮藏模拟资料。"),
            ]:
                before = len(calls)
                with patch.dict(message, content=summary), patch.dict(ref, end_index=len(summary)):
                    assert (await ask(q, "off")).refused
                    remote = await ask(q, "auto")
                    assert remote.route == "WEB" and summary in remote.answer, remote
                    assert remote.citations[0].url == url
                    assert (await ask(q, "auto")).route == "WEB"
                    assert len(calls) == before + 1
                if "《" in q:
                    assert "未核对古籍原文" in remote.answer
            wrong = "《本草纲目》中黄芪禁忌的模拟文献概述。"
            with patch.dict(message, content=wrong), patch.dict(ref, end_index=len(wrong)):
                assert (await ask("《汤液本草》中黄芪的禁忌", "auto")).reason == "WEB_UNVERIFIED"
            from app.core.exceptions import QaTimeout
            from app.services.context.scope import Scope
            scope = Scope("人参", "test", ("人参",))
            summary = "人参的贮藏模拟资料。"
            with (patch("app.services.rag.service.answer_local", side_effect=QaTimeout()),
                  patch.dict(message, content=summary), patch.dict(ref, end_index=len(summary))):
                assert (await service.answer_scope(scope, "人参的贮藏", web_mode="auto"))["route"] == "WEB"
            with patch.object(web, "search") as search:
                assert (await web.supplement("测试", deadline=0))["reason"] == "WEB_TIMEOUT"
                search.assert_not_awaited()
            local_book = dict(doc_id="one", chunk_id="a", title="本草纲目", section="甘草",
                              text="【气味】甘，平。", license="授权")
            async def book_lookup(query, *, book, **kw):
                return [local_book] if book == "本草纲目" else []
            summary = "《汤液本草》中甘草的性味为模拟字段。"
            topic_q = "《本草纲目》和《汤液本草》中甘草的性味"
            with (patch.object(service.coordinator, "retriever", SimpleNamespace(search=book_lookup)),
                  patch.dict(message, content=summary), patch.dict(ref, end_index=len(summary))):
                both = await ask(topic_q, "auto")
                assert both.source_types == ["VECTOR", "WEB"] and both.reason == "PARTIAL", both
                assert "[1]" in both.answer and "[2]" in both.answer and "未核对古籍原文" in both.answer
                prompt = calls[-1]["messages"][0]["content"]
                assert "《汤液本草》" in prompt and "《本草纲目》" not in prompt
                with patch.object(web, "search", AsyncMock(return_value="timeout")):
                    partial = await ask(topic_q, "auto")
                    assert partial.source_types == ["VECTOR"] and not partial.refused and "超时" in partial.answer
        with patch.dict(os.environ, SN_WEB_DAILY_LIMIT="10"):
            sample = "甘草的性状为模拟圆柱形，表面红棕色。"
            with patch.dict(message, {"content": sample}), patch.dict(ref, {"end_index": len(sample)}):
                assert (await ask("甘草的性状是什么", "auto")).source_types == ["WEB"]
                assert (await ask("甘草的性状是什么", "off")).refused
            sample = "甘草：圆柱形，表面红棕色，有纵皱纹。"
            with patch.dict(message, {"content": sample}), patch.dict(ref, {"end_index": len(sample)}):
                dry = await ask("药材圆柱形，红棕色，有纵皱纹", "auto")
                assert dry.matches == ["甘草"] and dry.route == "TEXT_ID" and not dry.entry, dry
                assert dry.source_types == ["WEB"]
                from pathlib import Path

                from app.services.context.store import LocalContexts
                service.contexts = LocalContexts(Path(folder) / "traits.sqlite3", "test")
                first = await service.ask(question="药材圆柱形，红棕色", web_mode="auto")
                follow = await service.ask(first["context_id"], "有纵皱纹", web_mode="auto")
                assert follow["matches"] == ["甘草"] and not follow["entry"]
                assert not (await service.contexts.resolve(first["context_id"])).name
                denied = await service.ask(first["context_id"], "没有纵皱纹", web_mode="auto")
                assert not denied["matches"]
                service.contexts = None
                assert not (await ask("药材圆柱形，红棕色，有纵皱纹，没有皮孔，质硬", "auto")).matches
            with patch.object(web, "search") as search:
                await ask("药材呈圆柱形", "auto")
                await ask("药材圆柱形，红棕色，有纵皱纹", "off")
                search.assert_not_awaited()
    print("PASS web routing, no network")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(run(directory))
