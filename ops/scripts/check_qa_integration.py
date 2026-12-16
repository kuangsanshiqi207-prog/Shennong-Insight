"""Offline route failures, citation attribution, concurrent traces and privacy."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.core.exceptions import QaTimeout, RagUnavailable
from app.services.context.scope import Scope
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.service import GroundedRagService
from app.services.rag.understanding.entities import EntityIndex

NAME = "示例甲"
QUERY = "《本草纲目》和药典中的性味"
SCOPE = Scope(NAME, "private-id", (NAME,))
CARD = dict(name=NAME, herb_id=SCOPE.herb_id, nature="甘，平")
BOOK = dict(doc_id="s", chunk_id="t", title="本草纲目", section=NAME,
            text="【气味】甘，平。", license="授权")


def build(card, books):
    kg = SimpleNamespace(get_card=AsyncMock(return_value=card))
    co = RetrievalCoordinator(kg, SimpleNamespace(search=AsyncMock(return_value=books)), timeout=0.2)
    co._entity_index = EntityIndex({NAME: SCOPE.herb_id}, {}, {})
    return GroundedRagService(None, co, mode="local")


async def failures():
    for channel in ("KG", "VECTOR"):
        for error in (None, TimeoutError, RuntimeError):
            qa = build(CARD, [BOOK])
            call = qa.coordinator.kg.get_card if channel == "KG" else qa.coordinator.retriever.search
            call.return_value = None if channel == "KG" else []
            call.side_effect = error
            result = await qa.answer_scope(SCOPE, QUERY)
            assert result["reason"] == "PARTIAL" and not result["refused"], result
            assert "partial_channel_" + channel.lower() in result["degraded_reasons"]
            assert {c["source_type"] for c in result["citations"]} == {"KG", "VECTOR"} - {channel}
            assert "暂未找到可核对的性味" not in result["answer"]
            if error:
                assert ("超时" if error is TimeoutError else "不可用") in result["answer"]
            call.assert_awaited_once()

    qa = build(None, [])
    for exc, expected in ((TimeoutError, QaTimeout), (RuntimeError, RagUnavailable)):
        qa.coordinator.retriever.search.side_effect = exc
        try:
            await qa.answer_scope(SCOPE, QUERY)
        except expected:
            pass
        else:
            raise AssertionError("Total retrieval failure silently swallowed")

    async def delayed(query, *, book, **kwargs):
        if book == "神农本草经":
            await asyncio.sleep(1)
        return [BOOK]

    qa = build(CARD, [])
    qa.coordinator.retriever.search.side_effect = delayed
    row = await qa.answer_scope(SCOPE, "《本草纲目》和《神农本草经》的性味")
    assert row["reason"] == "PARTIAL" and "未取得《神农本草经》" in row["answer"]
    assert [r["title"] for r in row["citations"]] == ["本草纲目"]


async def routing():
    qa = build(None, [BOOK])
    qa.coordinator._entity_index.herbs[NAME] = None
    row = await qa.ask(question=NAME + "在" + QUERY)
    assert row["reason"] == "PARTIAL" and row["citations"][0]["source_type"] == "VECTOR", row
    qa.coordinator.kg.get_card.assert_not_awaited()
    qa.coordinator.retriever.search.assert_awaited_once()

    qa = build(CARD, [BOOK])
    row = await qa.answer_scope(Scope(NAME, SCOPE.herb_id, ()), QUERY)
    assert row["reason"] == "PARTIAL" and row["citations"][0]["source_type"] == "KG", row
    qa.coordinator.retriever.search.assert_not_awaited()

    kg = qa.coordinator.kg
    herbs = qa.coordinator._entity_index.herbs
    herbs["示例乙"] = "second"
    kg.resolve_herb = lambda name: {"herb_id": herbs.get(name)}
    row = await qa.ask(question="示例甲、示例乙配伍禁忌")
    assert row["reason"] == "TABOO_RULES_UNAVAILABLE", row
    kg.check_taboo = AsyncMock(return_value=[{"rule_text": "模拟配伍条文"}])
    for sep in ("、", "和", "以及", "，", "与"):
        kg.check_taboo.reset_mock()
        row = await qa.ask(question=NAME + sep + "示例乙的配伍禁忌")
        kg.check_taboo.assert_awaited_once_with([SCOPE.herb_id, "second"])
        assert "模拟配伍条文" in row["answer"], row
    kg.check_taboo = AsyncMock(side_effect=[[], [{"rule_text": "反向条文", "source": "模拟资料"}]])
    row = await qa.ask(question="示例甲、示例乙配伍禁忌")
    assert [call.args[0] for call in kg.check_taboo.await_args_list] == [
        [SCOPE.herb_id, "second"], ["second", SCOPE.herb_id]
    ]
    assert row["citations"][0]["snippet"] == "反向条文"
    assert row["citations"][0]["section"] == "模拟资料·示例甲、示例乙·配伍禁忌"
    kg.check_taboo.reset_mock()
    row = await qa.ask(question=NAME + "可以一起用吗")
    assert row["reason"] == "CLARIFY", row
    row = await qa.ask(question=NAME + "的配伍禁忌")
    assert row["reason"] == "EVIDENCE_NOT_FOUND", row
    kg.check_taboo.assert_not_awaited()


def attribution():
    from app.services.rag.generation.responses import answer_pair
    data = dict(compat={"names": ["甲药", "乙药", "丙药"]},
                taboo=[dict(pair_names=["甲药", "乙药"], rule_text=""),
                       dict(pair_names=["乙药", "丙药"], rule_text="模拟条文")])
    result = answer_pair(SCOPE, data)
    assert "乙药与丙药" in result["answer"] and "甲药" not in result["answer"]
    assert len(result["citations"]) == 1 and "乙药、丙药" in result["citations"][0]["section"]


async def traces():
    qa = build(CARD, [BOOK])
    with patch("app.services.rag.observability.trace._log.info") as log, patch(
        "app.services.rag.observability.trace.settings", qa_trace=False
    ) as config:
        await qa.ask(question="你好")
        log.assert_not_called()
        config.qa_trace = True
        await asyncio.gather(qa.ask(question=NAME + "的性味"), qa.ask(question="你好"))
        events = [json.loads(call.args[1]) for call in log.call_args_list]
        assert len(events) == len({e["turn"] for e in events}) == 2
        assert {e["events"][-1]["route"] for e in events} == {"CHAT", "KG"}
        for row in events:
            stages = [event["stage"] for event in row["events"]]
            assert stages[0] == "context" and stages[-1] == "finish"
            assert ("retrieve" in stages) == (row["events"][-1]["route"] == "KG")
        assert not any(value in str(events) for value in [NAME, "你好", SCOPE.herb_id, CARD["nature"]])


async def main():
    await routing()
    await failures()
    attribution()
    await traces()
    print("PASS channel failures, partial book timeout, pair attribution and isolated trace logs")


if __name__ == "__main__":
    asyncio.run(main())
