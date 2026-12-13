"""Route retrieval only. Structured facts are separate from verbatim evidence."""
import asyncio
import re
from itertools import zip_longest

from app.core.config import settings
from app.services.context.scope import Scope

from .router import plan

_PAIR_SPLIT = re.compile(r"(?:和|与|跟|及|、|，|；|;|,)")
_SUFFIXES = ("配伍禁忌", "有什么配伍禁忌", "有何配伍禁忌", "禁忌", "相克", "相反",
             "同服", "同用", "一起用", "一起吃", "一起服", "能不能一起", "可以一起",
             "能一起吗", "可以吗", "吗", "是什么", "有哪些", "有吗")


_COMPAT_WORDS = re.compile(
    r"配伍禁忌|配伍|禁忌|相克|相反|同服|同用|一起[用吃服]|能不能|可以一起|能一起|会不会|吗|是什么|有哪些|有吗|有什么"
)


def _clean_candidate(part):
    part = part.strip(" ？?。！")
    part = re.sub(r"^(请问|想问)", "", part)
    # 在第一个配伍/疑问词处截断，保留词前的药名（如“郁金能一起用吗”→“郁金”）
    match = _COMPAT_WORDS.search(part)
    if match and match.start() > 0:
        part = part[: match.start()]
    part = part.strip(" ？?。！")
    for suffix in _SUFFIXES:
        if part.endswith(suffix) and len(part) > len(suffix):
            part = part[: -len(suffix)].strip(" ？?。！")
    if part.endswith("的") and len(part) > 1:
        part = part[:-1]
    return part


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


def pair_names(question, scope):
    """从问题中解析药材名（当前药在前，其余候选按出现顺序）。"""
    text = question
    for book in re.findall(r"《[^》]*》", text):
        text = text.replace(book, "")
    names = [scope.name] if scope.name else []
    for part in _PAIR_SPLIT.split(text):
        candidate = _clean_candidate(part)
        if scope.name and candidate == scope.name:
            continue
        if scope.name and scope.name in candidate:
            continue
        if 2 <= len(candidate) <= 8 and re.fullmatch(r"[\u4e00-\u9fff]+", candidate):
            if candidate not in names:
                names.append(candidate)
    return names


class RetrievalCoordinator:
    def __init__(self, kg, retriever, *, timeout=None, preview=False, top_k=None):
        self.kg = kg
        self.retriever = retriever
        self.timeout = settings.rag_retrieval_timeout_s if timeout is None else timeout
        self.top_k = max(1, settings.rag_top_k if top_k is None else top_k)
        self.preview = preview
        self._missing_books: list[str] = []

    async def _graph(self, scope, formulas):
        if self.kg is None:
            return []
        card = await self.kg.get_card(scope.herb_id)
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
        try:
            resolved = resolve(name)
        except TypeError:
            resolved = resolve(name, None)
        if asyncio.iscoroutine(resolved):
            resolved = await resolved
        return resolved.get("herb_id") if isinstance(resolved, dict) else None

    async def _pair(self, question, scope):
        names = pair_names(question, scope)
        resolved, unresolved = {}, []
        for name in names:
            herb_id = await self._resolve_id(name, scope)
            if herb_id:
                resolved[name] = herb_id
            else:
                unresolved.append(name)
        pairs = []
        check = getattr(self.kg, "check_taboo", None) if self.kg is not None else None
        items = list(resolved.items())
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                hits = []
                if check is not None:
                    raw = await check([items[i][1], items[j][1]])
                    for hit in raw or []:
                        hits.append({**hit, "pair_names": [items[i][0], items[j][0]],
                                     "herb_ids": [items[i][1], items[j][1]]})
                pairs.append({"names": [items[i][0], items[j][0]],
                              "herb_ids": [items[i][1], items[j][1]], "hits": hits})
        return {"names": names, "resolved": resolved, "unresolved": unresolved, "pairs": pairs}

    async def resolve_scope(self, scope):
        """按检索器已收录篇名 + 图谱植物名/别名扩展古籍篇名候选。

        纯古籍查询不应因图谱药名与篇名不一致（如女贞子 vs 女贞/女贞实）
        就被要求“确认药材和药用部位”。扩展只放宽篇名过滤，引用仍逐字核验。
        """
        if scope.herb_id and self.kg is not None:
            try:
                card = await self.kg.get_card(scope.herb_id)
            except Exception:
                card = None
            if isinstance(card, dict) and card.get("name") and card["name"] != scope.name:
                scope = Scope(card["name"], scope.herb_id,
                              tuple(dict.fromkeys((card["name"], scope.name, *scope.entries))),
                              scope.confidence)
        known = set(getattr(self.retriever, "names", None) or ())
        if not known:
            return scope
        if scope.entries and any(e in known for e in scope.entries):
            return scope
        extra = []
        if self.kg is not None and scope.herb_id:
            try:
                card = await self.kg.get_card(scope.herb_id)
            except Exception:
                card = None
            if isinstance(card, dict):
                extra.append(card.get("plant"))
                extra.extend(card.get("aliases") or ())
                extra.append(_plant_from_origin(card.get("origin") or card.get("origin_plant")))
        candidates = tuple(c for c in entry_variants(scope.name, extra) if c in known)
        if candidates:
            return Scope(scope.name, scope.herb_id, candidates, scope.confidence)
        return scope

    async def _classics(self, question, scope, books):
        query = question if scope.name in question else scope.name + " " + question
        groups, missing = [], []
        for book in books or (None,):
            hits = await self.retriever.search(query, top_k=self.top_k, entries=scope.entries,
                                               book=book, preview=self.preview)
            if not hits:
                if book is not None:
                    missing.append(book)
                continue
            groups.append(hits)
        self._missing_books = missing
        if not groups:
            return []
        # Interleave books so a comparison cannot silently omit a requested title.
        result = {}
        for batch in zip_longest(*groups):
            for hit in batch:
                if hit:
                    result.setdefault(hit["chunk_id"], hit)
        return list(result.values())[:max(self.top_k, len(groups))]

    async def retrieve(self, question: str, scope: Scope):
        scope = await self.resolve_scope(scope)
        decision = plan(question, scope)
        route = decision.route
        result = {"route": route, "reason": decision.reason, "facts": [], "passages": [],
                      "evidence_count": 0, "preview": self.preview}
        if route == "REFUSE":
            return result
        if decision.compat == "pair":
            if self.kg is None:
                result["reason"] = "EVIDENCE_NOT_FOUND"
                return result
            try:
                async with asyncio.timeout(self.timeout):
                    pair = await self._pair(question, scope)
            except TimeoutError:
                result["reason"] = "UPSTREAM_TIMEOUT"
                return result
            except Exception:
                result["reason"] = "UPSTREAM_ERROR"
                return result
            result["compat"] = pair
            result["taboo"] = [hit for item in pair["pairs"] for hit in item["hits"]]
            result["reason"] = "RETRIEVED" if result["taboo"] else "EVIDENCE_NOT_FOUND"
            result["evidence_count"] = len(result["taboo"])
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
        by_key = dict(zip(tasks, values, strict=True))
        if route == "HYBRID" and not all(values):
            # 单通道缺失不整单拒答：只有事实或只有古籍时降级为部分回答，
            # 服务层会声明缺口；两通道都空才算无证据。
            if not any(values) or self.kg is None:
                result["reason"] = "EVIDENCE_NOT_FOUND"
                return result
            result["partial_channel"] = "VECTOR" if by_key.get("facts") else "KG"
            result.update(by_key)
            result["missing_books"] = list(self._missing_books)
            result["evidence_count"] = len(result.get("passages") or [])
            result["reason"] = "PARTIAL"
            return result
        if not all(values):
            result["reason"] = "EVIDENCE_NOT_FOUND"
            return result
        result.update(by_key)
        result["missing_books"] = list(self._missing_books)
        result["evidence_count"] = len(result["passages"])
        result["reason"] = "RETRIEVED" if result["passages"] else "FACTS_ONLY"
        return result
