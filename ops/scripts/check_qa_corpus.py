"""Local-only HTTP integration check. Never sends candidate texts to a model."""
import asyncio
import json
import os
import secrets
import tempfile
import time
from pathlib import Path
from uuid import uuid4

CASES = [
    ("甘草", "甘草", "《本草纲目》里它有哪些别名？", ("本草纲目",), "蜜草"),
    ("人参", "人参", "《神农本草经》怎么描述它的性味？", ("神农本草经",), "味甘"),
    ("甘露子", "草石蚕", "《本草纲目》中它又叫什么？", ("本草纲目",), "甘露子"),
    ("虎耳草", "虎耳草", "《本草纲目》说它生长在哪里？", ("本草纲目",), "阴湿"),
    ("甘草", "甘草", "《本草纲目》和《神农本草经》如何记载甘草？",
     ("本草纲目", "神农本草经"), "甘草"),
]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class NoGeneration:
    async def chat(self, *args, **kwargs):
        raise AssertionError("Preview or refusal reached generation")


class Comparison:
    def __init__(self, fault=None):
        self.fault = fault

    async def chat(self, messages, **kwargs):
        sources = json.loads(messages[-1]["content"])["sources"]
        refs = []
        for book, quote in (("本草纲目", "蜜甘"), ("神农本草经", "密甘")):
            source = next(s for s in sources if s["title"] == book and quote in s["text"])
            refs.append({"id": source["id"], "quote": quote})
        text = "古籍中甘草的别名写法略有差异，《本草纲目》作“蜜甘”，《神农本草经》作“密甘”。"
        if self.fault == "missing":
            refs.pop()
        elif self.fault == "forged":
            refs[1]["quote"] = "不存在的引文"
        elif self.fault == "list":
            text = "1. " + text
        elif self.fault == "swapped":
            text = text.replace("蜜甘", "TEMP").replace("密甘", "蜜甘").replace("TEMP", "密甘")
        return json.dumps({"paragraphs": [{"text": text, "refs": refs}]})


class StubGeneration:
    async def chat(self, messages, **kwargs):
        sources = json.loads(messages[-1]["content"])["sources"]
        require("蜜草" in sources[0]["text"], "Missing course evidence")
        return json.dumps({"paragraphs": [{"text": "古籍记载别名蜜草。",
                                           "refs": [{"id": 1, "quote": "蜜草"}]}]})


def run():
    from dataclasses import replace
    from unittest.mock import patch

    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.core.constants import Role
    from app.core.security import issue_token
    from app.main import app
    from app.schemas.qa import Answer
    from app.services.context.runtime import contexts
    from app.services.context.scope import Scope

    sid = uuid4().hex
    token, _ = issue_token(role=Role.GUEST, session_id=sid)
    store = contexts("guest:" + sid)
    # Only the recognition startup branch uses the mock. QA keeps the real index.
    with patch("app.main.settings", replace(settings, mock_mode=True)), TestClient(app) as client:
        client.headers["Authorization"] = "Bearer " + token
        runtime = app.state.qa
        require(runtime is not None, "QA runtime unavailable; check model and index")
        runtime.llm = NoGeneration()
        coordinator = runtime.coordinator
        vector = coordinator.retriever.vector
        print("Loaded", vector.matrix.shape if vector is not None else "BM25 only")
        original = coordinator.retrieve
        observed = []

        async def trace(question, scope=None):
            result = await original(question, scope)
            observed.append(result)
            return result

        coordinator.retrieve = trace

        def ask(uid, question, expected):
            observed.clear()
            t = time.monotonic()
            response = client.post("/v1/qa/ask", json={"context_id": uid, "question": question})
            require(response.status_code == 200, f"HTTP {response.status_code}")
            result = response.json()["data"]
            require(result["reason"] == expected, f"{question}: expected {expected}, got {result['reason']}")
            if expected in ("OK", "DEGRADED"):
                require(not result["refused"] and result["citations"], "Missing citations")
            else:
                require(result["refused"] and not result["citations"], "Unexpected exposure")
            saved = asyncio.run(store.history(uid))
            require(Answer.model_validate(saved[-1]["result"]).model_dump(mode="json") == result,
                    "History differs from response")
            return time.monotonic() - t

        coordinator.preview = True
        for name, entry, question, books, fragment in CASES:
            uid = asyncio.run(store.create(Scope(name, entries=(entry,))))
            elapsed = ask(uid, question, "EVIDENCE_NOT_FOUND")
            hits = observed[0]["passages"]
            require({h["title"] for h in hits} == set(books), "Book scope mismatch")
            require(all(h["entry_name"] == entry for h in hits), "Entry scope mismatch")
            require(fragment in hits[0]["text"], f"Expected source not ranked first: {name}")
            print("Preview", name, [r["chunk_id"] for r in hits[:len(books)]], f"{elapsed:.2f}s")

        ask(uid, "我每天应该吃多少克？", "MEDICAL_ADVICE")
        require(not observed, "Sensitive question reached retrieval")
        coordinator.preview = False
        for name, entry, question, books, fragment in CASES:
            uid = asyncio.run(store.create(Scope(name, entries=(entry,))))
            ask(uid, question, "DEGRADED")
            result = asyncio.run(store.history(uid))[-1]["result"]
            require({c["title"] for c in result["citations"]} == set(books), "Missing source")
            require(fragment in result["answer"] or len(books) > 1, "Wrong quote")
            print("Local", name, result["answer"][:55])
        runtime.llm = StubGeneration()
        with patch("app.services.rag.runtime.settings", replace(settings, rag_mode="course-llm")):
            ask(uid, CASES[0][2], "OK")
            saved = asyncio.run(store.history(uid))
            require(saved[-1]["result"]["answer"] == "古籍记载别名蜜草。[1]", "Wrong model reply")
            question = "《本草纲目》和《神农本草经》中甘草有哪些别名？"
            runtime.llm = Comparison()
            ask(uid, question, "OK")
            result = asyncio.run(store.history(uid))[-1]["result"]
            require(result["answer"].endswith("[1][2]") and "\n" not in result["answer"],
                    "Expected one paragraph with two citations")
            require([c["snippet"] for c in result["citations"]] == ["蜜甘", "密甘"], "Citation order")
            print("PASS", result["answer"])
            for fault in ("missing", "forged", "list", "swapped"):
                runtime.llm = Comparison(fault)
                ask(uid, question, "DEGRADED")
                fallback = asyncio.run(store.history(uid))[-1]["result"]
                require("llm_validate_failed_local_excerpts" in fallback["degraded_reasons"], fault)
                require({c["title"] for c in fallback["citations"]} == set(CASES[-1][3]), fault)
        runtime.llm = NoGeneration()
        coordinator.retriever.include_pending = False
        if all(r["license"] == "pending" for r in coordinator.retriever.rows):
            ask(uid, "《本草纲目》里它有哪些别名？", "EVIDENCE_NOT_FOUND")
            require(not observed[0]["passages"], "Pending text reached normal retrieval")
            print("PASS: pending records excluded")
        print("PASS: scope, retrieval, SQLite history, refusal and preview isolation")


if __name__ == "__main__":
    root = Path("ops/data/runtime")
    root.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=root) as db:
        os.environ.update(SN_MOCK_MODE="false", SN_RAG_MODE="local", SN_CONTEXT_DATA_DIR=db,
                          SN_JWT_SECRET=secrets.token_hex(32), SN_LLM_API_KEY="",
                          SN_LLM_API_BASE="", HF_HUB_OFFLINE="1")
        run()
