"""Offline checks for source attribution, partial evidence and fallback rendering."""
import asyncio
import json

from app.services.context.scope import Scope
from app.services.rag.generation import validate
from app.services.rag.router import plan
from app.services.rag.service import GroundedRagService


class Fixtures:
    retriever = None
    warning = "不宜与模拟乙同用"

    async def retrieve(self, question, scope):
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
