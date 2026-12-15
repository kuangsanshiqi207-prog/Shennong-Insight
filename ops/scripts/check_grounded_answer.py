"""Offline checks for source attribution, partial evidence and fallback rendering."""
import asyncio
import json

from app.services.context.scope import Scope
from app.services.rag.search.router import plan
from app.services.rag.service import GroundedRagService
from app.services.rag.validation.citation import validate


class Fixtures:
    retriever = None
    warning = "不宜与模拟乙同用"

    async def retrieve(self, request):
        scope = request.scope
        return dict(reason="RETRIEVED", preview=False,
                    facts=[dict(herb_id="mock", name=scope.name, effects=["模拟功效"],
                                indications=["模拟主治"], contraindications=self.warning)],
                    passages=[dict(doc_id="book", chunk_id="test", title="示例古籍",
                                   section="甲篇", text="【主治】模拟古籍记录。", license="授权")])


class Model:
    forged = False

    async def chat(self, messages, **kwargs):
        sources = json.loads(messages[-1]["content"])["sources"]
        graph = next(x for x in sources if x["section"].endswith("功效"))
        book = next(x for x in sources if x["source_type"] == "VECTOR")
        return json.dumps({"paragraphs": [
            {"text": "图谱收录了模拟功效。", "refs": [{"id": graph["id"], "quote": graph["text"]}]},
            {"text": "古籍中有模拟古籍记录。", "refs": [
                {"id": book["id"], "quote": "虚构引文" if self.forged else book["text"]}]}
        ]})


async def check():
    scope = Scope("示例甲", "mock", ("示例甲",))
    question = "示例甲的主要功效和使用注意事项"
    assert plan(question, scope).route == "HYBRID"
    assert plan("《本草纲目》如何记载示例甲", scope).route == "VECTOR"
    model, db = Model(), Fixtures()
    service = GroundedRagService(None, db, model, mode="course-llm")
    full = await service.answer_scope(scope, question)
    assert not full["refused"] and "图谱收录了模拟功效。" in full["answer"]
    assert db.warning in full["answer"] and len(full["citations"]) == 3
    class Retry(Model):
        calls = 0

        async def chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return ""
            return await super().chat(messages, **kwargs)

    retry = GroundedRagService(None, db, Retry(), mode="course-llm")
    db.warning = "模拟条件" * 46 + "不宜与模拟乙同用"
    retried = await retry.answer_scope(scope, question)
    assert "llm_compact_retry" in retried["degraded_reasons"]
    assert db.warning in retried["answer"] and retried["citations"][-1]["snippet"] == db.warning
    db.warning = Fixtures.warning
    model.forged = True
    fallback = await service.answer_scope(scope, question)
    assert "llm_validate_failed_local_excerpts" in fallback["degraded_reasons"]
    assert "虚构" not in fallback["answer"] and db.warning in fallback["answer"]
    model.forged = False
    db.warning = None
    partial = await service.answer_scope(scope, question)
    assert "不能据此判断用药安全" in partial["answer"]
    assert "missing_cautions" in partial["degraded_reasons"]

    row = dict(source_type="KG", doc_id="mock", section="甲·功效", title="中国药典", text="模拟功效")
    valid = dict(id=1, quote="模拟功效")
    for field, original, quote, claim, accepted in [
        ("功效", "模拟功效", "模拟功效", "具有模拟功效。", True),
        ("功效", "模拟功效", "模拟功效", "具有模拟功效，还能改善睡眠。", False),
        ("功效", "未证实具有模拟功效", "模拟功效", "具有模拟功效。", False),
        ("功效", "未证实具有模拟功效", "未证实具有模拟功效", "具有模拟功效。", False),
        ("功效", "模拟功效", "模拟功效", "临床证实具有模拟功效。", False),
        ("性味", "甘，微温", "甘，微温", "味甘，性微温。", True),
        ("性味", "甘，微温", "甘，微温", "味苦，性微温。", False),
        ("性味", "甘，微温", "甘，微温", "味甘，性寒。", False),
        ("归经", "肺、脾", "肺、脾", "归肺、脾经。", True),
        ("归经", "肺", "肺", "归肺经。", True),
        ("归经", "肺、脾", "肺", "归肺经。", False),
        ("功效", "补", "补", "补。", False),
        ("归经", "肺、脾", "肺、脾", "归肺、肝经。", False),
    ]:
        record = dict(row, text=original, section="甲·" + field)
        raw = json.dumps({"paragraphs": [dict(text=claim, refs=[dict(id=1, quote=quote)])]})
        try:
            validate(raw, [record], plan("功效", scope))
        except ValueError:
            assert not accepted, claim
        else:
            assert accepted, claim
    for text, refs in [
        ("据2025年版记载。", [valid]),
        ("根据《编造的书》记载。", [valid]),
        ("可以放心使用。", [valid]),
        ("部分引用无效。", [valid, dict(id=1, quote="虚构原文")]),
        ("不存在的编号。", [dict(id=9, quote="模拟功效")]),
    ]:
        try:
            validate(json.dumps({"paragraphs": [dict(text=text, refs=refs)]}), [row], plan("功效", scope))
        except ValueError:
            continue
        raise AssertionError(text)
    print("PASS grounded answers")


if __name__ == "__main__":
    asyncio.run(check())
