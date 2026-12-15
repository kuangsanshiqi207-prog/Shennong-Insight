"""Development smoke test on pending sources. Never sends passages to an LLM."""
from app.services.rag.search.retrieval import HybridRetriever
from app.services.vector.local import LocalVectorService


def main():
    engine = HybridRetriever(LocalVectorService())
    cases = [("甘草", "本草纲目", "甘草有哪些别名？"),
             ("人参", "神农本草经", "人参的性味是什么？"),
             ("草石蚕", "本草纲目", "甘露子又叫什么？"),
             ("虎耳草", "本草纲目", "虎耳草生长在哪里？")]
    for entry, book, q in cases:
        hits = engine.retrieve(q, entries=[entry], book=book, preview=True)
        assert hits and all(r["title"] == book for r in hits), (book, entry)
        row = hits[0]
        if entry in ("甘草", "草石蚕"):
            assert "【释名】" in row["topics"]
        print(q, row["chunk_id"], row["section"], row["text"][:50])
    assert not engine.retrieve("甘草", entries=[], preview=True)
    assert not engine.retrieve("甘草", book="不存在的书", preview=True)
    assert all(r["license"] in ("公版", "授权") for r in engine.retrieve("甘草"))
    print("Unfiltered entry rankings (book scope only)")
    extra = [("龙葵", "本草纲目", "龙葵有哪些别称？"),
             ("杜衡", "本草纲目", "杜衡又叫什么？"),
             ("鼠曲草", "本草纲目", "鼠曲草的别名有哪些？")]
    for entry, book, q in cases + extra:
        hits = engine.retrieve(q, book=book, preview=True)
        print(entry, [r["entry_name"] for r in hits])
        assert hits[0]["entry_name"] == entry, entry


if __name__ == "__main__":
    main()
