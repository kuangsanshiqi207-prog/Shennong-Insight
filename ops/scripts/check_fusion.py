"""Exercise real KG and classical retrieval with simulated web and model responses."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.services.kg.service import get_service
from app.services.rag.evidence.pool import WEB_PREFIX
from app.services.rag.generation.fusion import checked, synthesize
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.search.retrieval import HybridRetriever
from app.services.rag.service import GroundedRagService


async def check():
    coordinator = RetrievalCoordinator(get_service(), HybridRetriever(None, include_pending=True))
    model = SimpleNamespace(chat=AsyncMock())
    fallback = dict(reason="OK", route="HYBRID", answer="不能据此判断用药安全。")
    for part in (dict(degraded_reasons=["missing_cautions"]), dict(citations=[dict(section="甲·禁忌")])):
        deadline = asyncio.get_running_loop().time() + 10
        assert await synthesize(model, [], [("甲", part)], fallback, deadline=deadline) is fallback
    model.chat.assert_not_awaited()
    service = GroundedRagService(None, coordinator, llm=model, mode="course-llm")
    question = "甘草的性状、功效和别名是什么？"
    url = "https://www.nhc.gov.cn/example"
    web = dict(source_type="WEB", title="模拟页面", doc_id=url, section="example",
               snippet=WEB_PREFIX + "甘草的性状为模拟外观。", url=url)
    remote = dict(citations=[web], refused=False, reason="OK", route="WEB", evidence_count=1,
                  answer="模拟外观。[1]")
    records = [dict(subject="人参", aspect="功效", source_type="KG", text="人参资料",
                    section="功效", doc_id="a", title="图谱"),
               dict(subject="甘草", aspect="别名", source_type="VECTOR", text="甘草资料",
                    section="释名", doc_id="b", title="古籍")]
    swapped = json.dumps(dict(paragraphs=[
        dict(text="甘草的资料。", refs=[dict(id=1, quote="人参资料")]),
        dict(text="人参的资料。", refs=[dict(id=2, quote="甘草资料")]),
    ]))
    try:
        checked(swapped, records)
    except ValueError as exc:
        assert str(exc) == "Misattributed subject"
    else:
        raise AssertionError("Swapped citations accepted")

    def draft(messages, **kwargs):
        payload = json.loads(messages[-1]["content"])
        sources = {s["source_type"]: s for s in payload["sources"]}
        variants = [s for s in payload["sources"] if s["source_type"] == "VECTOR"]
        assert len({s["title"] for s in variants}) > 1, variants
        sources["VECTOR"] = next(s for s in variants if "蜜草" in s["text"])
        assert set(sources) == {"KG", "VECTOR", "WEB"} and url not in str(payload)
        def cite(kind, quote):
            assert quote in sources[kind]["text"]
            return dict(id=sources[kind]["id"], quote=quote)
        return json.dumps(dict(paragraphs=[
            dict(text="图谱记录甘草的功效包括补脾益气，古籍中还称它为蜜草。",
                 refs=[cite("KG", "补脾益气"), cite("VECTOR", "蜜草")]),
            dict(text="联网资料将甘草的性状描述为模拟外观。", refs=[cite("WEB", "模拟外观")]),
        ]))

    with patch("app.services.rag.service.supplement", return_value=remote):
        model.chat.side_effect = draft
        good = await service.ask(question=question, web_mode="auto")
        assert good["route"] == "HYBRID" and "[1][2]" in good["answer"] and "[3]" in good["answer"], good
        assert good["citations"][2]["url"] == url and good["citations"][2]["snippet"].startswith(WEB_PREFIX)
        assert "llm_local_excerpts" not in good["degraded_reasons"]
        model.chat.assert_awaited_once()
        raw = draft(model.chat.await_args.args[0])
        model.chat.side_effect = None
        forged = json.loads(raw)
        forged["paragraphs"][0]["refs"][1]["quote"] = "伪造引文"
        for invalid in (json.dumps(forged),
                        json.dumps(dict(paragraphs=json.loads(raw)["paragraphs"][:1])), "not json"):
            model.chat.return_value = invalid
            fallback = await service.ask(question=question, web_mode="auto")
            assert "fusion_fallback" in fallback["degraded_reasons"] and "蜜草" in fallback["answer"]
        model.chat.side_effect = TimeoutError
        assert "fusion_fallback" in (await service.ask(question=question, web_mode="auto"))["degraded_reasons"]
    print("PASS offline multi-source fusion")


if __name__ == "__main__":
    asyncio.run(check())
