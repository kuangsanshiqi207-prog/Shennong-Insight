"""Route retrieval only. Structured facts are separate from verbatim evidence."""

import asyncio
import re
from itertools import combinations, zip_longest

from app.core.config import settings
from app.services.context.scope import Scope

from ..contracts import QueryPlan
from ..observability.trace import step
from .planner import prepare


def entry_variants(name, extra=()):
    """药材名 -> 古籍篇名候选（药名变体 + 植物名/别名）。

    图谱药名（如女贞子）常与古籍篇名（女贞、女贞实）不一致，
    纯按药名精确匹配会误判为无条目。候选只作篇名过滤，引用仍按原文核验。
    """
    out = []

    def add(v):
        v = (v or "").strip()
        if v and v not in out:
            out.append(v)

    add(name)
    for v in extra or ():
        add(v)
    base = name[:-1] if name.endswith("子") and len(name) > 2 else ""
    if base:
        add(base)
        add(base + "实")
    if name.endswith("实") and len(name) > 2:
        add(name[:-1])
        add(name[:-1] + "子")
    return tuple(out)


def _plant_from_origin(origin):
    m = re.search(r"植物([㐀-鿿]+?)(?:[A-Za-z]|的|。|$)", origin or "")
    return m.group(1) if m else ""


def _failure_code(exc):
    return "UPSTREAM_TIMEOUT" if isinstance(exc, TimeoutError) else "UPSTREAM_ERROR"


async def _lookup(channel, deadline, operation, *args):
    """Keep failures local to one lookup. Cancellation still propagates to the caller."""
    try:
        async with asyncio.timeout_at(deadline):
            return await operation(*args), ""
    except Exception as exc:  # noqa: BLE001 - adapters may raise provider-specific errors
        code = _failure_code(exc)
        step("lookup_failed", route=channel, timeout=code == "UPSTREAM_TIMEOUT")
        return None, code


class RetrievalCoordinator:
    def __init__(self, kg, retriever, *, timeout=None, preview=False, top_k=None):
        self.kg = kg
        self.retriever = retriever
        self.timeout = settings.rag_retrieval_timeout_s if timeout is None else timeout
        self.top_k = max(1, settings.rag_top_k if top_k is None else top_k)
        self.preview = preview

    async def _graph(self, scope, formulas, card):
        if self.kg is None:
            return []
        if not card or card.get("herb_id") != scope.herb_id:
            return []
        if formulas:
            return await self.kg.get_formulas(scope.herb_id, top_k=5)
        return [card]

    async def _resolve_id(self, name, scope):
        if name == scope.name and scope.herb_id:
            return scope.herb_id
        resolve = getattr(self.kg, "resolve_herb", None)
        if resolve is None:
            return None
        resolved = resolve(name)
        if asyncio.iscoroutine(resolved):
            resolved = await resolved
        return resolved.get("herb_id") if isinstance(resolved, dict) else None

    async def _pair(self, names, scope):
        resolved, unresolved = {}, []
        for name in names:
            herb_id = await self._resolve_id(name, scope)
            if herb_id:
                resolved[name] = herb_id
            else:
                unresolved.append(name)
        pairs = []
        check = getattr(self.kg, "check_taboo", None) if self.kg is not None else None
        for (left, left_id), (right, right_id) in combinations(resolved.items(), 2):
            if left_id == right_id:
                continue
            ids = [left_id, right_id]
            labels = [left, right]
            raw = []
            if check is not None:
                raw = await check(ids)
                # Some graph edges have a quotable rule only on the other endpoint.
                if not any((hit.get("rule_text") or "").strip() for hit in raw or []):
                    raw = await check(ids[::-1])
            hits = [{**hit, "pair_names": labels, "herb_ids": ids} for hit in raw or []]
            pairs.append({"names": labels, "herb_ids": ids, "hits": hits})
        return {
            "names": names,
            "rules_available": check is not None,
            "resolved": resolved,
            "unresolved": unresolved,
            "pairs": pairs,
        }

    async def resolve_for_query(self, scope):
        """按检索器已收录篇名 + 图谱植物名/别名扩展古籍篇名候选。

        纯古籍查询不应因图谱药名与篇名不一致（如女贞子 vs 女贞/女贞实）
        就被要求“确认药材和药用部位”。扩展只放宽篇名过滤，引用仍逐字核验。
        """
        card, error = None, ""
        if scope.herb_id and self.kg is not None:
            deadline = asyncio.get_running_loop().time() + self.timeout
            card, error = await _lookup(
                "KG", deadline, lambda: self.kg.get_card(scope.herb_id)
            )
            if not isinstance(card, dict) or card.get("herb_id") != scope.herb_id:
                card = None
            if card and card.get("name") and card["name"] != scope.name:
                scope = Scope(
                    card["name"],
                    scope.herb_id,
                    tuple(dict.fromkeys((card["name"], scope.name, *scope.entries))),
                    scope.confidence,
                )
        known = set(getattr(self.retriever, "names", None) or ())
        if not known:
            return scope, card, error
        if scope.entries and any(e in known for e in scope.entries):
            return scope, card, error
        extra = []
        if card:
            extra.append(card.get("plant"))
            extra.extend(card.get("aliases") or ())
            extra.append(
                _plant_from_origin(card.get("origin") or card.get("origin_plant"))
            )
        candidates = tuple(c for c in entry_variants(scope.name, extra) if c in known)
        if candidates:
            return (
                Scope(scope.name, scope.herb_id, candidates, scope.confidence),
                card,
                error,
            )
        return scope, card, error

    async def _classics(self, request):
        question, scope = request.question, request.scope
        books, exclude_chunks = request.decision.books, request.exclude_chunks
        query = question if scope.name in question else scope.name + " " + question
        groups, missing, error = [], [], ""
        deadline = asyncio.get_running_loop().time() + self.timeout

        async def search_book(book):
            hits = await self.retriever.search(
                query,
                top_k=self.top_k + len(exclude_chunks),
                entries=scope.entries,
                book=book,
                preview=self.preview,
                **({"focus": request.focus} if request.focus else {}),
            )
            return [hit for hit in hits if hit["chunk_id"] not in exclude_chunks]

        for book in books or (None,):
            hits, failure = await _lookup("VECTOR", deadline, search_book, book)
            if failure == "UPSTREAM_TIMEOUT" or not error:
                error = failure
            if not hits:
                if book is not None:
                    missing.append(book)
                continue
            groups.append(hits)
        if not groups:
            return [], missing, error
        # Interleave books so a comparison cannot silently omit a requested title.
        result = {}
        for batch in zip_longest(*groups):
            for hit in batch:
                if hit:
                    result.setdefault(hit["chunk_id"], hit)
        return list(result.values())[: max(self.top_k, len(groups))], missing, error

    async def retrieve(self, question: str | QueryPlan, scope: Scope | None = None):
        request = (
            question
            if isinstance(question, QueryPlan)
            else await prepare(self, question, scope)
        )
        scope, decision = request.scope, request.decision
        route = decision.route
        result = {
            "route": route,
            "reason": decision.reason,
            "facts": [],
            "passages": [],
            "evidence_count": 0,
            "preview": self.preview,
        }
        if route == "REFUSE":
            return result
        if decision.compat == "pair":
            if self.kg is None:
                result["reason"] = "TABOO_RULES_UNAVAILABLE"
                return result
            deadline = asyncio.get_running_loop().time() + self.timeout
            pair, error = await _lookup(
                "KG", deadline, self._pair, decision.targets, scope
            )
            if error:
                result["reason"] = error
                return result
            result["compat"] = pair
            result["taboo"] = [hit for item in pair["pairs"] for hit in item["hits"]]
            result["reason"] = "RETRIEVED" if result["taboo"] else "EVIDENCE_NOT_FOUND"
            result["evidence_count"] = len(result["taboo"])
            return result
        tasks, failures = {}, {}
        if route in ("KG", "HYBRID") and scope.herb_id:
            if request.card_error:
                failures["KG"] = request.card_error
            else:
                tasks["KG"] = asyncio.wait_for(
                    self._graph(scope, decision.formulas, request.card), self.timeout
                )
        if (
            route in ("VECTOR", "HYBRID")
            and scope.entries
            and self.retriever is not None
        ):
            tasks["VECTOR"] = self._classics(request)
        values = await asyncio.gather(*tasks.values(), return_exceptions=True)
        for channel, value in zip(tasks, values, strict=True):
            if isinstance(value, asyncio.CancelledError):
                raise value
            if isinstance(value, Exception):
                failures[channel] = _failure_code(value)
            elif channel == "KG":
                result["facts"] = value
            else:
                result["passages"], result["missing_books"], error = value
                if error:
                    failures[channel] = error
        result["failures"] = failures
        result["evidence_count"] = len(result["passages"]) + len(result["facts"])
        if not result["evidence_count"]:
            result["reason"] = next(iter(failures.values()), "EVIDENCE_NOT_FOUND")
        elif failures or (
            route == "HYBRID" and not (result["passages"] and result["facts"])
        ):
            result["reason"] = "PARTIAL"
        else:
            result["reason"] = "RETRIEVED" if result["passages"] else "FACTS_ONLY"
        return result
