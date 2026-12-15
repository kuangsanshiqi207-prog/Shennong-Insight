"""Run in a fresh process: python -m ops.scripts.check_qa [--live]."""
import argparse
import asyncio
import json
import os
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.calls += 1
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if (self.path != "/v1/chat/completions" or
                self.headers.get("Authorization") != "Bearer local-only" or
                body["model"] != "test-model"):
            self.send_error(400)
            return
        mode = self.server.mode
        if mode == "failure":
            self.send_error(503)
            return
        if mode == "slow":
            time.sleep(5.5)
            return
        content = json.loads(body["messages"][-1]["content"])
        source = content["sources"][0]
        quote = source["text"] if mode != "forged" else "并不存在的引文"
        draft = {"paragraphs": [{"text": "示例别名为蜜草。",
                                 "refs": [{"id": source["id"], "quote": quote}]}]}
        data = {"choices": [{"message": {"content": json.dumps(draft)}}]}
        if mode == "malformed":
            data = {"choices": []}
        raw = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@contextmanager
def backend(live):
    if live:
        missing = [k for k in ("SN_LLM_API_BASE", "SN_LLM_MODEL", "SN_LLM_API_KEY")
                   if not os.getenv(k, "").strip()]
        if missing:
            raise SystemExit("Missing: " + ", ".join(missing))
        base = urlsplit(os.environ["SN_LLM_API_BASE"])
        if (base.scheme != "https" or base.hostname != "api.deepseek.com"
                or base.path.rstrip("/") not in ("", "/v1") or base.username
                or base.query or base.fragment or base.port not in (None, 443)):
            raise SystemExit("Expected https://api.deepseek.com or its /v1 base")
        yield None
        return
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.mode, server.calls = "ok", 0
        os.environ.update(SN_LLM_API_BASE=f"http://127.0.0.1:{server.server_port}/v1",
                          SN_LLM_MODEL="test-model", SN_LLM_API_KEY="local-only",
                          NO_PROXY="127.0.0.1,localhost", SN_LLM_TIMEOUT_S="2")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def check_recognition(client):
    """Exercise both mounted routes with one guest token, without a real photo."""
    from io import BytesIO

    from PIL import Image

    image = BytesIO()
    Image.new("RGB", (320, 320), "green").save(image, format="PNG")
    response = client.post("/v1/recognize", files={"files": ("test.png", image.getvalue(), "image/png")})
    require(response.status_code == 200, f"Recognition failed: {response.status_code}")
    result = response.json()["data"]
    require(result["results"][0]["name"] == "薄荷" and result["context_id"], "Missing mint context")
    for question in ("它有哪些别名？", "它又叫什么？", "甘草有哪些别名？", "剂量是多少？"):
        response = client.post("/v1/qa/ask", json={"context_id": result["context_id"],
                                                   "question": question})
        require(response.status_code == 200, f"Follow-up failed: {response.status_code}")
        data = response.json()["data"]
        if question.startswith("它"):
            require(not data["refused"] and "薄荷" in data["answer"]
                    and data["citations"][0]["doc_id"] == "demo-mint", "Wrong mint answer")
        elif question.startswith("甘草"):
            require(not data["refused"] and data["entry"] == "甘草"
                    and data["citations"][0]["doc_id"] == "demo" and "蜜草" in data["answer"]
                    and "薄荷" not in data["answer"], "Explicit switch still used recognition context")
        else:
            require(data["refused"] and not data["citations"] and data["reason"] == "MEDICAL_ADVICE",
                    "Unexpected answer")
        print("Mock recognition ->", question, data["reason"], data["answer"])


def check(server):
    # Settings are bound at import time. Load only after isolating the demo database.
    from fastapi.testclient import TestClient

    from app.integration.llm import LLMClient
    from app.main import app
    from ops.scripts.qa_demo import create_demo

    demo = asyncio.run(create_demo())
    with TestClient(app, raise_server_exceptions=False) as client:
        client.headers.update({"Authorization": "Bearer " + demo["token"]})
        if server is not None:
            check_recognition(client)
        # Retain the synthetic search fixture. Exercise the real HTTP client.
        app.state.qa.llm = LLMClient()

        def ask(question, status, reason):
            start = time.monotonic()
            response = client.post("/v1/qa/ask", json={
                "context_id": demo["context_id"], "question": question})
            packet = response.json()
            data = packet["data"]
            actual = packet.get("error") or data.get("reason")
            print(response.status_code, actual, f"{time.monotonic() - start:.2f}s")
            require(response.status_code == status and actual == reason and packet["request_id"],
                    f"Expected HTTP {status} / {reason}")
            if status == 200 and reason != "OK":
                require(data["refused"] and not data["citations"], "Unsafe refusal")
            return data

        question = "甘草有哪些别名？"
        data = ask(question, 200, "OK")
        require(not data["refused"] and "蜜草" in data["answer"]
                and data["citations"][0]["doc_id"] == "demo"
                and "蜜草" in data["citations"][0]["snippet"], "Wrong answer or citation")
        if server is None:
            print("Answer:", data["answer"])
            print("Citation:", data["citations"][0]["snippet"])
            return
        ask("剂量是多少？", 200, "MEDICAL_ADVICE")
        ask("《本草纲目》怎么说？", 200, "EVIDENCE_NOT_FOUND")
        require(server.calls == 1, "Refusal should not call the LLM")
        for server.mode, status, reason in [
            ("forged", 200, "EVIDENCE_NOT_FOUND"),
            ("failure", 503, "RAG_UNAVAILABLE"),
            ("malformed", 503, "RAG_UNAVAILABLE"),
            ("slow", 504, "QA_TIMEOUT"),
        ]:
            ask(question, status, reason)
        require(server.calls == 5, "Unexpected request count")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="One paid DeepSeek request with synthetic data")
    args = parser.parse_args()
    if args.live:
        os.environ.setdefault("SN_LLM_API_BASE", "https://api.deepseek.com")
        os.environ.setdefault("SN_LLM_MODEL", "deepseek-flash")
        if not os.getenv("SN_LLM_API_KEY"):
            from app.core.deepseek_key import require_key
            key = require_key()
            os.environ["SN_LLM_API_KEY"] = key
    root = Path("ops/data/runtime")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as folder, backend(args.live) as mock:
        os.environ.update(SN_MOCK_MODE="true", SN_CONTEXT_DATA_DIR=folder,
                          SN_JWT_SECRET=secrets.token_hex(32))
        check(mock)
    print("PASS", "DeepSeek" if args.live else "local HTTP stub")
