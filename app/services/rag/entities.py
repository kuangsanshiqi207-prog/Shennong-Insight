"""Per-turn entity resolution for QA.

The conversation is no longer locked to one herb: each turn first looks for a
herb/entry named (directly, or via a verified alias) in the question text;
only when the question names none (e.g. “它的别名呢”) does the caller fall
back to a soft hint, then to the recognition-built context.
"""
import csv
import re
from dataclasses import dataclass

from app.services.context.scope import Scope
from app.services.vector.index import DATA


@dataclass(frozen=True)
class EntityIndex:
    # canonical entry name -> herb_id (None when only in the classics corpus)
    herbs: dict
    # alias text -> canonical entry names it may refer to
    alias_to_entries: dict


def _alias_map():
    out = {}
    path = DATA / "alias_sources.csv"
    try:
        with path.open(encoding="utf-8-sig") as f:
            for source in csv.DictReader(f):
                entry = (source.get("entry") or "").strip()
                if not entry:
                    continue
                for alias in (source.get("aliases") or "").split():
                    out.setdefault(alias, set()).add(entry)
    except OSError:
        pass
    return out


def build_index(coordinator) -> EntityIndex:
    cached = getattr(coordinator, "_entity_index", None)
    if cached is not None:
        return cached
    herbs = {}
    alias_to_entries = _alias_map()
    kg = getattr(coordinator, "kg", None)
    repo = getattr(kg, "_repo", None) if kg is not None else None
    live = getattr(coordinator, "retriever", None)
    if repo is not None:
        for name, node in (getattr(repo, "herb_by_name", None) or {}).items():
            herbs[name] = node.get("id")
        for node in (getattr(repo, "herb_by_id", None) or {}).values():
            for alias in node.get("aliases") or ():
                if alias:
                    alias_to_entries.setdefault(alias, set()).add(node.get("name"))
        # 植物名->药材名映射（识别模型输出植物名，如密花豆->鸡血藤）：
        # 唯一对应直接进 herbs 供直查，多对应进别名表走候选确认。
        plant_index = getattr(repo, "plant_index", None) or {}
        herb_by_name = getattr(repo, "herb_by_name", None) or {}
        if isinstance(plant_index, dict):
            for plant, cands in plant_index.items():
                plant = (plant or "").strip()
                if len(plant) < 2 or plant in herbs:
                    continue
                herb_names = []
                for c in cands or ():
                    hn = (c.get("herb") or "").strip() if isinstance(c, dict) else ""
                    if hn and hn not in herb_names:
                        herb_names.append(hn)
                if len(herb_names) == 1:
                    node = herb_by_name.get(herb_names[0]) or {}
                    herbs[plant] = node.get("id")
                elif len(herb_names) > 1:
                    alias_to_entries.setdefault(plant, set()).update(herb_names)
    for name in getattr(live, "names", None) or ():
        name = (name or "").strip()
        if name and len(name) >= 2:
            herbs.setdefault(name, None)
    # 古籍篇名（别名表里的 entry）也是正名候选，图谱缺失时至少能走纯古籍检索。
    for entries in alias_to_entries.values():
        for entry in entries:
            if entry:
                herbs.setdefault(entry, None)
    index = EntityIndex(herbs=herbs, alias_to_entries=alias_to_entries)
    try:
        coordinator._entity_index = index
    except Exception:
        pass
    return index


def _resolve_id(canonical, index, coordinator):
    herb_id = index.herbs.get(canonical)
    if herb_id:
        return herb_id
    kg = getattr(coordinator, "kg", None)
    resolve = getattr(kg, "resolve_herb", None)
    if resolve is not None:
        try:
            resolved = resolve(canonical)
        except Exception:
            return None
        if isinstance(resolved, dict):
            return resolved.get("herb_id")
    return None


def _canonical_name(name, index, coordinator):
    resolved_id = _resolve_id(name, index, coordinator)
    if not resolved_id:
        return name, None
    kg = getattr(coordinator, "kg", None)
    resolve = getattr(kg, "resolve_herb", None)
    if resolve is not None:
        try:
            resolved = resolve(name)
        except Exception:
            resolved = None
        if isinstance(resolved, dict):
            return resolved.get("herb") or resolved.get("name") or name, resolved_id
    return name, resolved_id


def _scope_for(name, index, coordinator):
    canonical, herb_id = _canonical_name(name, index, coordinator)
    return Scope(canonical, herb_id, tuple(dict.fromkeys((canonical, name))))


def _hits(question, names):
    """All (position, name) substring hits, longest names preferred on overlap."""
    found = []
    for name in names:
        if len(name) < 2:
            continue
        start = 0
        while True:
            pos = question.find(name, start)
            if pos < 0:
                break
            found.append((pos, name))
            start = pos + max(1, len(name))
    found.sort(key=lambda item: (item[0], -len(item[1])))
    picked, occupied = [], []
    for pos, name in found:
        span = (pos, pos + len(name))
        if any(span[0] < end and start < span[1] for start, end in occupied):
            continue
        occupied.append(span)
        picked.append((pos, name))
    return picked


def resolve_turn_scope(question, coordinator, *, fallback=None, entry_hint=None):
    """Return (scope|None, candidates).

    Priority: herb/entry named in the question (earliest mention wins; a
    second mention still feeds the pair-compatibility path downstream)
    > uniquely-resolving alias named in the question > soft entry hint
    > recognition context (fallback). Ambiguous aliases yield candidates.
    """
    index = build_index(coordinator)
    text = re.sub(r"《[^》]*》", " ", question or "")
    direct = _hits(text, index.herbs.keys())
    if direct:
        return _scope_for(direct[0][1], index, coordinator), []
    alias_hits = _hits(text, index.alias_to_entries.keys())
    candidates = []
    for _pos, alias in alias_hits:
        entries = sorted(index.alias_to_entries.get(alias) or ())
        if len(entries) == 1:
            return _scope_for(entries[0], index, coordinator), []
        candidates.extend(e for e in entries if e not in candidates)
    if entry_hint:
        hint = entry_hint.strip()
        if hint:
            if hint in index.herbs or hint in index.alias_to_entries:
                canonical = hint
                if hint not in index.herbs:
                    entries = sorted(index.alias_to_entries.get(hint) or ())
                    if len(entries) == 1:
                        canonical = entries[0]
                return _scope_for(canonical, index, coordinator), candidates
            return _scope_for(hint, index, coordinator), candidates
    if fallback is not None and getattr(fallback, "name", "").strip():
        return fallback, candidates
    return None, candidates
