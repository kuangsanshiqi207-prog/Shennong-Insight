"""Route retrieval only. Structured facts are separate from verbatim evidence."""
import asyncio
from itertools import zip_longest

from app.services.context.scope import Scope

from .router import plan


class RetrievalCoordinator:
    def __init__(self, kg, retriever, *, timeout=4.0, preview=False):
        self.kg = kg
        self.retriever = retriever
        self.timeout = timeout
        self.preview = preview

    async def _graph(self, scope, formulas):
        if self.kg is None:
            return []
        card = await self.kg.get_card(scope.herb_id)
        if not card or card.get("herb_id") != scope.herb_id or card.get("name") != scope.name:
            return []
        if formulas:
            return await self.kg.get_formulas(scope.herb_id, top_k=5)
        return [card]

    async def _classics(self, question, scope, books):
        query = question if scope.name in question else scope.name + " " + question
        groups = []
        for book in books or (None,):
            hits = await self.retriever.search(query, top_k=5, entries=scope.entries,
                                               book=book, preview=self.preview)
            if not hits:
                return []
            groups.append(hits)
        # Interleave books so a comparison cannot silently omit a requested title.
        result = {}
        for batch in zip_longest(*groups):
            for hit in batch:
                if hit:
                    result.setdefault(hit["chunk_id"], hit)
        return list(result.values())[:max(5, len(groups))]

    async def retrieve(self, question: str, scope: Scope):
        decision = plan(question, scope)
        route = decision.route
        result = {"route": route, "reason": decision.reason, "facts": [], "passages": [],
                      "evidence_count": 0, "preview": self.preview}
        if route == "REFUSE":
            return result
        tasks = {}
        if route in ("KG", "HYBRID"):
            tasks["facts"] = self._graph(scope, decision.formulas)
        if route in ("VECTOR", "HYBRID"):
            tasks["passages"] = self._classics(question, scope, decision.books)
        try:
            async with asyncio.timeout(self.timeout):
                values = await asyncio.gather(*tasks.values(), return_exceptions=True)
        except TimeoutError:
            result["reason"] = "UPSTREAM_TIMEOUT"
            return result
        for value in values:
            if isinstance(value, asyncio.CancelledError):
                raise value
            if isinstance(value, Exception):
                result["reason"] = "UPSTREAM_ERROR"
                return result
        if not all(values):
            result["reason"] = "EVIDENCE_NOT_FOUND"
            return result
        result.update(zip(tasks, values, strict=True))
        result["evidence_count"] = len(result["passages"])
        result["reason"] = "RETRIEVED" if result["passages"] else "FACTS_ONLY"
        return result
