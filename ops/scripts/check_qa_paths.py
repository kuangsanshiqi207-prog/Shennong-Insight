"""Exercise both HTTP proxies, authentication, QA, retrieval and response serialization offline."""
import os
import secrets
import sys
import tempfile
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient


@contextmanager
def proxy(module, handler, app_client):
    with patch.object(module, "CLIENT", app_client), ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def check():
    from app.main import app
    from app.services.kg.service import get_service
    from app.services.rag.search import web_search
    from app.services.rag.search.coordinator import RetrievalCoordinator
    from app.services.rag.search.retrieval import HybridRetriever
    from mobile import server as mobile
    from web import dev_server as web

    class Offline:
        async def chat(self, messages, **kwargs):
            return '{"paragraphs":[]}'

    with TestClient(app) as api, httpx.Client(trust_env=False, timeout=20) as client:
        runtime = app.state.qa
        vector = None
        scored = []
        if "--vector" in sys.argv:
            from app.services.vector.local import LocalVectorService
            vector = LocalVectorService()
            score = vector.scores

            def traced(query):
                values = score(query)
                assert len(values) and -1.001 <= float(values.max()) <= 1.001
                scored.append(float(values.max()))
                return values

            vector.scores = traced
        runtime.coordinator = RetrievalCoordinator(get_service(), HybridRetriever(vector, include_pending=True))
        runtime.llm = Offline()
        original = runtime.service

        def service(owner):
            instance = original(owner)
            instance.mode = "course-llm"
            return instance

        url = "https://www.nhc.gov.cn/example"
        ref = dict(source_type="WEB", title="模拟资料", section="示例", doc_id=url, url=url, snippet="模拟摘录")
        with (patch.object(runtime, "service", service),
              patch.object(web_search, "search", return_value=[("模拟联网结果", [ref])]) as search,
              proxy(web, web.Handler, api) as desktop, proxy(mobile, mobile.Mobile, api) as phone):
            for endpoint, headers in [(desktop + "/api/qa", {}),
                                      (phone + "/v1/qa/ask", {"Authorization": "Bearer " + web._guest_token()})]:
                def ask(question, **kwargs):
                    res = client.post(endpoint, headers=headers, json=dict(question=question, **kwargs))
                    assert res.status_code == 200, (question, res.status_code)
                    return res.json()["data"]

                first = ask("甘草的功效")
                assert first["route"] == "KG" and first["context_id"] and first["citations"], first
                scored.clear()
                follow = ask("它的别名呢", context_id=first["context_id"])
                assert follow["route"] == "VECTOR" and "蜜草" in follow["answer"]
                if vector is not None:
                    assert scored and "retrieval_bm25" not in follow["degraded_reasons"]
                    print("BGE max cosine", scored[0])
                combined = ask("甘草的功效和别名")
                assert combined["route"] == "HYBRID" and "VECTOR" in combined["source_types"]
                joint = ask("甘草和人参的功效和别名")
                assert joint["matches"] == ["甘草", "人参"] and joint["route"] == "HYBRID"
                assert all(t in joint["answer"] for t in ("蜜草", "鬼盖", "补脾益气", "大补元气"))
                cid = joint["context_id"]
                choice = ask("它的归经", context_id=cid)
                assert choice["reason"] == "CLARIFY" and choice["candidates"] == ["甘草", "人参"]
                assert ask("选3", context_id=cid)["reason"] == "CLARIFY"
                resumed = ask("第二个", context_id=cid, entry="甘草")
                assert resumed["entry"] == "人参" and "归经" in resumed["answer"] and resumed["citations"]
                switched = ask("那甘草呢", context_id=cid)
                assert switched["entry"] == "甘草" and "归经" in switched["answer"]
                pair = ask("甘草和人参的功效")
                pair_id = pair["context_id"]
                shared = ask("性味呢", context_id=pair_id)
                assert shared["matches"] == ["甘草", "人参"] and shared["answer"].count("性味") >= 2
                corrected = ask("不是第二个，是当归", context_id=pair_id)
                assert corrected["matches"] == ["甘草", "当归"] and "性味" in corrected["answer"]
                one = ask("第二个的归经呢", context_id=pair_id)
                assert one["entry"] == "当归" and "归经" in one["answer"]
                assert ask("不是当归，是人参", context_id=pair_id)["entry"] == "人参"
                ambiguous = ask("神草是什么药")
                assert ambiguous["context_id"] and "人参" in ambiguous["candidates"]
                resolved = ask("选人参", context_id=ambiguous["context_id"])
                assert resolved["entry"] == "人参" and "神草" in resolved["answer"]
                assert resolved["citations"] and all("神草" in c["snippet"] for c in resolved["citations"])
                assert ask("什么是十八反")["route"] == "CONCEPT"
                alias = ask("黄花地丁是什么药")
                assert alias["entry"] == "蒲公英" and alias["route"] == "VECTOR"
                assert ask("它的功效", context_id=alias["context_id"])["entry"] == "蒲公英"
                assert ask("神草是什么药", context_id=alias["context_id"])["reason"] == "CLARIFY"
                assert ask("甘草的剂量", web_mode="on")["reason"] == "MEDICAL_ADVICE"
                # 图谱无性状字段时回退古籍形态记载，不再拒答，也不必联网。
                appearance = ask("甘草的性状", web_mode="off")
                assert not appearance["refused"]
                assert appearance["citations"][0]["source_type"] == "VECTOR"
                search.assert_not_awaited()
                online = ask("甘草的性状", web_mode="auto")
                assert online["route"] == "VECTOR" and online["citations"]
                search.assert_not_awaited()
                search.reset_mock()
                print("PASS", endpoint)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="ops/data") as folder:
        os.environ.update(SN_MOCK_MODE="true", SN_CONTEXT_DATA_DIR=folder, SN_JWT_SECRET=secrets.token_hex(32))
        check()
