"""Run with python -m ops.scripts.check_conversation. No external requests."""
import asyncio
import json
import os
import secrets
import tempfile
from pathlib import Path


def check():
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.rag.runtime import DemoLLM
    from ops.scripts.qa_demo import create_demo

    class FakeLLM(DemoLLM):
        calls = []

        async def chat(self, messages, **kwargs):
            q = messages[-1]["content"]
            if q.startswith("{"):
                return await super().chat(messages, **kwargs)
            self.calls.append(q)
            assert "甘草" not in str(messages)
            if q == "为什么有些药合在一起会有不良反应":
                return '{"route":"CONCEPT","term":"配伍禁忌","answer":"未经核实的内容"}'
            if q == "测试未知术语":
                return '{"route":"CONCEPT","term":"不存在的词"}'
            if q == "测试空响应":
                return ""
            if q == "测试伪引用":
                return '{"route":"GENERAL","answer":"无依据[1]"}'
            if q == "再详细讲讲":
                return '{"route":"DOMAIN"}'
            if q == "测试风险":
                return '{"route":"SAFETY"}'
            return json.dumps({"route": "GENERAL", "answer": "光合作用将光能转为化学能。"})

    demo = asyncio.run(create_demo())
    with TestClient(app) as client:
        client.headers.update({"Authorization": "Bearer " + demo["token"]})
        fake = FakeLLM()
        app.state.qa.llm = fake

        def ask(q, route, **kwargs):
            response = client.post("/v1/qa/ask", json=dict(question=q, **kwargs))
            assert response.status_code == 200, response.status_code
            result = response.json()["data"]
            print(q, result["route"], result["reason"], result["source_types"])
            assert result["route"] == route
            return result

        ctx = dict(context_id=demo["context_id"])
        assert not ask("你好", "CHAT", **ctx)["source_types"]
        assert not ask("你有什么功能？", "SYSTEM")["source_types"]
        for q in ("我最近失眠应该吃什么药", "剂量是多少？"):
            assert ask(q, "REFUSE", **ctx)["reason"] == "MEDICAL_ADVICE"
        assert ask("未收录甲有什么功效", "REFUSE", **ctx)["reason"] == "CLARIFY"
        from app.services.rag.search.terms import glossary, lookup

        for name, item in glossary()[1].items():
            result = lookup(name + "是什么？")
            if name == "四气五味":
                assert [r["doc_id"] for r in result["citations"]] == ["term:四气", "term:五味"]
                continue
            assert result and result["citations"][0]["doc_id"] == "term:" + item["term"], name
            assert result["citations"][0]["url"].startswith("https://")
        for q in ("它归什么经", "归经", "人参的归经是什么", "甘草与甘遂可以同用吗", "它的炮制方法"):
            assert not lookup(q, selected=True)
        pair = ask("十八反十九畏是什么", "CONCEPT")
        assert pair["source_types"] == ["TERM"] and len(pair["citations"]) == 2
        assert "甘遂" in pair["answer"] and "郁金" in pair["answer"]
        assert "yjj.beijing.gov.cn" in pair["citations"][0]["url"]
        for q in ("19畏和18反有什么区别？", "归经是什么意思", "什么是君臣佐使", "四气五味是什么"):
            term = ask(q, "CONCEPT", **ctx)
            assert not term["entry"] and term["context_id"] == demo["context_id"]
        assert ask("十八反用量是多少", "REFUSE", **ctx)["reason"] == "MEDICAL_ADVICE"
        assert not fake.calls
        first = ask("野外看到一种植物，叶子是心形的", "TEXT_ID", **ctx)
        assert not first["matches"] and first["context_id"] != demo["context_id"]
        assert "信息还不够" in first["answer"] and "叶片是什么形状" not in first["answer"]
        skipped = ask("看不清，还有其他线索吗", "TEXT_ID", context_id=first["context_id"])
        assert "成对长在同一节" not in skipped["answer"] and "心形叶" in skipped["answer"]
        second = ask("还有一股鱼腥味", "TEXT_ID", context_id=first["context_id"])
        assert second["matches"] == ["鱼腥草"] and not second["entry"]
        assert second["source_types"] == ["PLANT"]
        assert ask("它能泡水吗", "REFUSE", context_id=first["context_id"])["refused"]
        mint = ask("叶缘是锯齿，茎是四方形，揉碎有清凉香气，是什么植物？", "TEXT_ID")
        assert mint["matches"][0] == "薄荷" and len(mint["citations"]) >= 2
        assert "叶背有没有" in mint["answer"] and "茎是四棱" not in mint["answer"]
        narrowed = ask("叶背没有明显的紫色", "TEXT_ID", context_id=mint["context_id"])
        assert narrowed["matches"] == ["薄荷"] and "叶背有没有" not in narrowed["answer"]
        assert not ask("这种植物心形叶，没有鱼腥味", "TEXT_ID")["matches"]
        assert ask("叶子是心形，有鱼腥味，可以食用吗", "TEXT_ID")["refused"]
        assert ask("药材圆柱形，红棕色，有纵皱纹", "TEXT_ID")["reason"] == "SOURCE_UNAVAILABLE"
        assert not fake.calls
        q = "为什么植物能够进行光合作用？"
        answer = ask(q, "GENERAL", entry="甘草", **ctx)
        assert answer["source_types"] == ["AI"] and not answer["citations"]
        assert not answer["entry"] and answer["context_id"] == demo["context_id"]
        assert fake.calls == [q]
        herb = ask("它的别名呢？", "VECTOR", **ctx)
        assert herb["entry"] == "甘草" and herb["source_types"] == ["VECTOR"]
        assert "蜜草" in herb["answer"] and fake.calls == [q]
        from unittest.mock import patch

        from app.services.context.scope import Scope
        from app.services.rag.service import GroundedRagService

        queries = []

        async def capture(self, scope, question, **kwargs):
            queries.append(question)
            return dict(route="KG", reason="OK", answer="模拟", refused=False, citations=[], evidence_count=0)

        def resolve(question, coordinator):
            return next((Scope(n) for n in ("黄芪", "人参", "甘草") if n in question), None), []

        with patch("app.services.rag.pipeline.resolve_turn_scope", resolve), patch.object(
            GroundedRagService, "answer_scope", capture
        ):
            for text in ("那黄芪呢？", "人参呢", "甘草的性味和归经", "那人参呢"):
                ask(text, "KG", **ctx)
            assert queries == ["黄芪的别名", "人参的别名", "甘草的性味和归经", "人参的性味、归经"], queries
            ask("什么是十八反", "CONCEPT", **ctx)
            ask("那甘草呢", "KG", **ctx)
            assert queries[-1] == "那甘草呢"
        inferred = ask("为什么有些药合在一起会有不良反应", "CONCEPT")
        assert "未经核实" not in inferred["answer"] and inferred["source_types"] == ["TERM"]
        assert ask("测试未知术语", "REFUSE")["reason"] == "TERM_NOT_FOUND"
        assert ask("别名呢", "REFUSE")["reason"] == "SCOPE_REQUIRED"
        assert ask("再详细讲讲", "REFUSE")["reason"] == "SCOPE_REQUIRED"
        assert ask("测试风险", "REFUSE")["reason"] == "MEDICAL_ADVICE"
        for q in ("测试空响应", "测试伪引用"):
            bad = ask(q, "REFUSE", **ctx)
            assert bad["reason"] == "GENERAL_UNAVAILABLE" and not bad["source_types"]


if __name__ == "__main__":
    root = Path("ops/data/runtime")
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        os.environ.update(SN_MOCK_MODE="true", SN_CONTEXT_DATA_DIR=folder,
                          SN_JWT_SECRET=secrets.token_hex(32))
        check()
    print("PASS")
