"""Offline regression checks for semantic snapshots, migration and atomic writes."""
import asyncio
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from app.core.exceptions import ContextExpired
from app.services.context.scope import Scope
from app.services.context.store import LocalContexts
from app.services.kg.service import get_service
from app.services.rag.dialogue.state import Turn
from app.services.rag.dialogue.store import load_state
from app.services.rag.search.coordinator import RetrievalCoordinator
from app.services.rag.service import GroundedRagService


class TracedContexts(LocalContexts):
    def _open(self):
        db = super()._open()
        db.set_trace_callback(self.statements.append)
        return db

    def __init__(self, *args):
        self.statements = []
        super().__init__(*args)


def answer(name):
    return dict(route="KG", entry=name, refused=False, answer="long-answer" * 400,
                citations=[{"doc_id": "source-1", "snippet": "private-snippet"}])


async def check(path):
    store = TracedContexts(path, "user-a")
    coordinator = RetrievalCoordinator(get_service(), None)
    qa = GroundedRagService(store, coordinator, mode="local")
    uid = await store.create(Scope("甘草"))
    for i in range(40):
        await store.record(uid, "甘草的性味", answer("甘草"))
    resumed = await qa.ask(uid, "那人参呢")
    assert resumed["entry"] == "人参" and "性味" in resumed["answer"]
    assert any("FROM rag_history" in s for s in store.statements)
    store.statements.clear()
    follow = await qa.ask(uid, "它的归经呢")
    assert "归经" in follow["answer"]
    _, memory, revision = load_state(store, uid)
    assert not any("FROM rag_history" in s for s in store.statements)
    assert memory.last_turn.fields == ["归经"] and memory.last_turn.cited_ids
    assert [g.names for g in memory.history] == [["人参"], ["甘草"]]
    assert memory.history[0].subjects[0].id
    body = json.dumps(memory.dump(), ensure_ascii=False)
    assert "long-answer" not in body and "private-snippet" not in body and "answer" not in body
    assert len(await store.history(uid)) == 42

    # Two requests started from the same snapshot must both survive completion.
    a, b = Turn(store, uid, "当归的性味"), Turn(store, uid, "薄荷的归经")
    await a.load()
    await b.load()
    for turn, name in [(a, "当归"), (b, "薄荷")]:
        turn.scope = Scope(name)
        await turn.finish(answer(name))
    _, merged, _ = load_state(store, uid)
    assert [g.names for g in merged.history[:3]] == [["薄荷"], ["当归"], ["人参"]]
    for i in range(10):
        turn = Turn(store, uid, "测试药的归经")
        await turn.load()
        turn.scope = Scope(f"测试药{i}")
        await turn.finish(answer(turn.scope.name))
    before, state, revision = load_state(store, uid)
    assert len(state.history) == 8 and state.history[-1].names == ["测试药2"]
    assert state.last_turn.cited_ids == ["source-1"]

    for contexts, key in [(LocalContexts(path, "user-b"), uid),
                          (store, await LocalContexts(path, "user-a", ttl=-1).create(Scope("")))]:
        try:
            load_state(contexts, key)
        except ContextExpired:
            pass
        else:
            raise AssertionError("foreign or expired snapshot exposed")

    photo = Turn(store, uid, "观察到的植物")
    await photo.load()
    opened = await photo.finish(dict(route="TEXT_ID", observations={"dry": True}))
    assert opened["context_id"] != uid
    _, isolated, _ = load_state(store, opened["context_id"])
    assert not isolated.history and isolated.observations == {"dry": True}

    old = await store.create(Scope(""))
    await store.record(old, "甘草和人参的功效", dict(route="KG", matches=["甘草", "人参"]))
    changed = await qa.ask(old, "不是第二个，是当归")
    assert changed["matches"] == ["甘草", "当归"]
    await qa.ask(old, "它的性味呢")
    pending = load_state(store, old)[1].pending
    assert pending and pending.candidates == changed["matches"]
    reopened = GroundedRagService(LocalContexts(path, "user-a"), coordinator, mode="local")
    assert (await reopened.ask(old, "选2"))["entry"] == "当归"

    with closing(store._open()) as db:
        db.execute("""CREATE TRIGGER fail_scope BEFORE UPDATE ON rag_context
                      BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
    count = len(await store.history(uid))
    try:
        await qa.ask(uid, "人参的性味")
    except sqlite3.IntegrityError as exc:
        assert "test rollback" in str(exc)
    else:
        raise AssertionError("write failure not propagated")
    assert load_state(store, uid) == (before, state, revision)
    assert len(await store.history(uid)) == count
    print("PASS migration, snapshot-only reads, ownership, expiry, isolation, concurrency and rollback")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="ops/data") as folder:
        asyncio.run(check(Path(folder) / "qa.sqlite3"))
