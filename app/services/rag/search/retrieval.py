"""Offline candidate retrieval only. A hit is not an approved citation."""

import asyncio
import re
from collections import Counter
from time import perf_counter

from rank_bm25 import BM25Okapi

from app.core.config import settings
from app.core.config.rag import (
    RETRIEVAL_CANDIDATE_CAP,
    RETRIEVAL_SPECIFICITY_DIVISOR,
    RETRIEVAL_TOPIC_BONUS,
    RRF_K,
)
from app.integration.embedding import model_dir
from app.services.vector.index import document, load_rows

from ..evidence.classics import passages


def tokens(text):
    for word in re.findall(r"[㐀-鿿]+|[a-z0-9]+", text.lower()):
        if word.isascii():
            yield word
        else:
            yield from word
            yield from (word[i : i + 2] for i in range(len(word) - 1))


def rrf(*rankings):
    scores = Counter()
    for ranking in rankings:
        for rank, idx in enumerate(ranking, 1):
            scores[idx] += 1 / (RRF_K + rank)
    return scores


TOPICS = {
    "【释名】": ("别名", "又叫", "又称", "异名", "别称"),
    "【气味】": ("性味", "气味"),
    "【集解】": ("生长", "产地", "形态"),
    "【主治】": ("主治", "功效"),
    "【修治】": ("炮制", "修治"),
}


def entry_context(rows, pool, ranked, topics, limit):
    """Keep the strongest hit, then fill gaps within eligible entries, never splice quotes."""
    if not ranked or limit < 2:
        return ranked[:limit]
    grouped = {}
    for i in pool:
        grouped.setdefault(rows[i]["doc_id"], []).append(i)
    chosen = []
    anchors = {}
    for i in ranked:
        doc = rows[i]["doc_id"]
        if doc not in anchors:
            anchors[doc] = i
            chosen.append(i)
        if len(chosen) == limit:
            return chosen
    for doc, anchor in anchors.items():
        chunks = sorted(grouped[doc], key=lambda i: rows[i]["start"])
        if len(chunks) < 2:
            continue
        focus = topics or {"【气味】", "【主治】", "【集解】", "【释名】"}
        covered = set(rows[anchor]["topics"])
        for i in chunks:
            if (focus - covered).intersection(rows[i]["topics"]):
                chosen.append(i)
                covered.update(rows[i]["topics"])
        # Only true neighbors with matching offsets, even when the license filter removed a chunk.
        pos = chunks.index(anchor)
        for i in chunks[max(0, pos - 1) : pos + 2]:
            if (
                i not in chosen
                and rows[i]["start"] <= rows[anchor]["end"]
                and rows[i]["end"] >= rows[anchor]["start"]
            ):
                chosen.append(i)
    return list(dict.fromkeys(chosen + ranked))[:limit]


def local_retriever(*, include_pending=False):
    # BGE is optional: any failure (missing model/deps, bad matrix) degrades to BM25,
    # unless SN_BGE_STRICT=1 explicitly demands the model.
    vector = None
    strict = settings.bge_strict
    try:
        from app.integration.embedding import model_available

        if model_available():
            from app.services.vector.local import LocalVectorService

            vector = LocalVectorService()
        else:
            # trigger optional download attempt (no-op if disabled / offline)
            model_dir()
            if model_available():
                from app.services.vector.local import LocalVectorService

                vector = LocalVectorService()
    except Exception:
        if strict:
            raise
        vector = None
    return HybridRetriever(vector, include_pending=include_pending)


class HybridRetriever:
    def __init__(self, vector, *, include_pending=False):
        self.include_pending = include_pending
        self.vector = vector
        self.rows = vector.rows if vector is not None else load_rows()
        self.lexical = BM25Okapi([list(tokens(document(r))) for r in self.rows])
        self.names = [
            re.split(r"[（〈(【]", r["entry_name"])[0].strip() for r in self.rows
        ]
        self.entry_names = frozenset(self.names)

    def retrieve(
        self,
        query,
        top_k=5,
        *,
        entries=None,
        book=None,
        preview=False,
        timings=None,
        focus=(),
    ):
        """entries contains caller-reviewed entry names, never inferred plant IDs."""
        terms = list(dict.fromkeys(tokens(query)))
        if top_k < 1 or not terms:
            raise ValueError("Provide a nonempty query and positive top_k")
        pool = [
            i
            for i, r in enumerate(self.rows)
            if (
                preview
                or r["license"] in ("公版", "授权")
                or (self.include_pending and r["license"] == "pending")
            )
            and (book is None or r["title"] == book)
            and (entries is None or self.names[i] in entries)
        ]
        if not pool:
            return []
        start = perf_counter()
        dense = self.vector.scores(query) if self.vector is not None else None
        encoded = perf_counter()
        sparse = self.lexical.get_scores(terms)
        lexical = perf_counter()
        limit = max(RETRIEVAL_CANDIDATE_CAP, top_k)
        by_vector = (
            sorted(pool, key=lambda i: -dense[i])[:limit] if dense is not None else []
        )
        by_term = sorted((i for i in pool if sparse[i] > 0), key=lambda i: -sparse[i])[
            :limit
        ]
        # A third ranking rewards evidence from the requested subsection.
        topics = {t for t, words in TOPICS.items() if any(w in query for w in words)}
        by_topic = [
            i
            for i in (by_vector or by_term)
            if topics.intersection(self.rows[i].get("topics", []))
        ]

        # Prefer explicit multi-character names over incidental mentions.
        # A match in a historical alias section is a retrieval hint only.
        def specificity(i):
            name = self.names[i]
            if len(name) >= 2 and name in query:
                return 2 * len(name)
            text = self.rows[i]["text"]
            aliases = text.partition("【释名】")[2].partition("【")[0]
            names = re.findall(
                r"(?:^|[、，。])([㐀-鿿]{2,12})(?=[（、，。]|$)", aliases
            )
            return max((2 * len(x) - 1 for x in names if x in query), default=0)

        scores = rrf(by_vector, by_term, by_topic)
        for i in pool:
            weight = specificity(i)
            if weight:
                scores[i] += weight / RETRIEVAL_SPECIFICITY_DIVISOR
                if topics.intersection(self.rows[i].get("topics", [])):
                    scores[i] += RETRIEVAL_TOPIC_BONUS
        ranked = [i for i, _ in scores.most_common(top_k)]
        if entries and (topics or re.search("古籍|记载|原文|古人|古书|历代", query)):
            ranked = entry_context(self.rows, pool, ranked, topics, top_k)
        if focus and entries:
            # Check the whole eligible entry before top-k truncation, including low-ranked neighbors.
            ranked = [
                i
                for i in dict.fromkeys([*ranked, *pool])
                if not (
                    set(focus) & {"pair", "contraindications", "population", "toxicity"}
                    and "【附方】" in self.rows[i].get("topics", ())
                )
                and next(passages(self.rows[i]["text"], focus, self.entry_names), None)
            ][:top_k]
        if timings is not None:
            timings.update(
                vector=encoded - start,
                bm25=lexical - encoded,
                fusion=perf_counter() - lexical,
            )
        return [
            dict(
                self.rows[i],
                score=scores[i],
                cosine=float(dense[i]) if dense is not None else None,
                bm25=float(sparse[i]),
            )
            for i in ranked
        ]

    async def search(self, query, top_k=5, **filters):
        return await asyncio.to_thread(self.retrieve, query, top_k, **filters)
