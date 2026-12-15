"""Literal search across the same local passages used for RAG."""

from collections import Counter

from app.services.rag.search.router import BOOKS


class Classics:
    def __init__(self, engine):
        self.rows = engine.rows
        self.names = engine.names
        counts = Counter(r["title"] for r in self.rows)
        self.books = [{"title": name, "count": counts[name]} for name in BOOKS]

    def search(self, query, book, page):
        if (
            len(query) > 100
            or (book and book not in BOOKS)
            or not page.isdecimal()
            or len(page) > 5
        ):
            raise ValueError
        terms = list(dict.fromkeys(query.split()))
        hits = []
        for i, row in enumerate(self.rows):
            if book and row["title"] != book:
                continue
            fields = (row["title"], row["section"], self.names[i], row["text"])
            if not all(any(t in field for field in fields) for t in terms):
                continue
            rank = (
                self.names[i] in terms,
                sum(t in row["section"] for t in terms),
                sum(row["text"].count(t) for t in terms),
            )
            hits.append((rank, row))
        if terms:
            hits.sort(key=lambda pair: pair[0], reverse=True)
        size = 10
        start = int(page) * size
        fields = ("title", "section", "entry_name", "chunk_id", "text")
        return {
            "books": self.books,
            "total": len(hits),
            "size": size,
            "items": [
                {key: row[key] for key in fields}
                for _, row in hits[start : start + size]
            ],
        }
