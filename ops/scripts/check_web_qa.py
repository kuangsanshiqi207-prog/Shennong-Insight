"""No external requests. Exercise routing, cache, citation offsets and failure recovery."""
import asyncio
import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.schemas.qa import Answer, AskRequest
from app.services.rag import web_search as web
from app.services.rag.service import GroundedRagService


async def run(folder):
    fake = SimpleNamespace(context_data_dir=folder, mock_mode=False, llm_api_base=web.BASE,
                           llm_api_key="mock", llm_model="deepseek-flash")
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
        assert request.url == web.BASE + "/chat/completions"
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
    print("PASS web routing, no network")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(run(directory))
