"""Per-turn entity resolution for QA.

The conversation is no longer locked to one herb: each turn first looks for a
herb/entry named (directly, or via a verified alias) in the question text;
only when the question names none (e.g. “它的别名呢”) does the caller fall
back to a soft hint, then to the recognition-built context.
"""

import re
from dataclasses import dataclass

from app.repositories.kg import _botanical_names
from app.services.context.scope import Scope

from ..observability.trace import step
from .aliases import alias_map, entry_map


@dataclass(frozen=True)
class EntityIndex:
    # canonical entry name -> herb_id (None when only in the classics corpus)
    herbs: dict
    # alias text -> canonical entry names it may refer to
    alias_to_entries: dict
    # plant/common name -> preferred herb name when the plant has one obvious
    # medicinal part whose name extends the plant name (e.g. 枸杞 -> 枸杞子).
    preferred: dict


def build_index(coordinator) -> EntityIndex:
    cached = getattr(coordinator, "_entity_index", None)
    if cached is not None:
        return cached
    herbs = {}
    alias_to_entries = alias_map(getattr(coordinator, "retriever", None))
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
        plant_index = getattr(repo, "plant_index", None) or {}
        herb_by_name = getattr(repo, "herb_by_name", None) or {}
        botanical_aliases = {}
        for node in (getattr(repo, "herb_by_id", None) or {}).values():
            if not isinstance(node, dict):
                continue
            herb_name = (node.get("name") or "").strip()
            if not herb_name:
                continue
            keys = set(_botanical_names(node.get("origin_plant") or ""))
            if node.get("plant_latin"):
                keys.update(_botanical_names(node["plant_latin"]))
            for key in keys:
                botanical_aliases.setdefault(key, set()).add((herb_name, node.get("id")))
        plant_candidates = {}
        preferred = {}
        for plant, cands in plant_index.items():
            plant = (plant or "").strip()
            if not plant:
                continue
            names = {
                (c.get("herb") or "").strip()
                for c in cands or ()
                if isinstance(c, dict) and (c.get("herb") or "").strip()
            }
            if plant in getattr(repo, "plant_by_name", None) or {}:
                node = repo.plant_by_name[plant]
                keys = {plant}
                keys.update(_botanical_names(node.get("name_latin") or ""))
                # Transitive bridge: a plant's first species may also be cited
                # by another medicinal part (枸杞 -> lycium chinense -> 地骨皮
                # -> lycium barbarum -> 枸杞子). Walk aliases until stable.
                while True:
                    grown = set(keys)
                    for key in tuple(keys):
                        for herb_name, _ in tuple(botanical_aliases.get(key, ())):
                            if herb_name not in names:
                                continue
                            herb = next(
                                (n for n in (getattr(repo, "herb_by_id", None) or {}).values()
                                 if (n or {}).get("name") == herb_name),
                                None,
                            )
                            if herb is None:
                                continue
                            grown.update(_botanical_names(herb.get("origin_plant") or ""))
                            if herb.get("plant_latin"):
                                grown.update(_botanical_names(herb["plant_latin"]))
                    if grown == keys:
                        break
                    keys = grown
                for key in keys:
                    for herb_name, _ in botanical_aliases.get(key, ()):
                        names.add(herb_name)
            for key in tuple(botanical_aliases.get(plant, ())):
                names.add(key[0])
            plant_candidates[plant] = names
            alias_to_entries.setdefault(plant, set()).update(names)
            # A plant name stays an alias with candidates; it is promoted to a
            # preferred herb only when one candidate is literally the plant
            # name plus a medicinal-part suffix (枸杞 -> 枸杞子). Ambiguous
            # multi-part plants (桑/葛/银杏) always return their candidates.
            named = sorted(n for n in names if n.startswith(plant) and n != plant)
            if plant in herb_by_name:
                node = herb_by_name.get(plant) or {}
                herbs[plant] = node.get("id")
            elif len(named) == 1:
                preferred[plant] = named[0]
                herbs[plant] = herb_by_name.get(named[0], {}).get("id")
        # Classic entry names may rediscover a plant as a bare entry. Never let
        # that create a scope without a herb id when the plant is ambiguous.
        ambiguous_plants = {
            plant for plant, names in plant_candidates.items()
            if plant not in herbs and len(names) > 1
        }
    for name in getattr(live, "names", None) or ():
        name = (name or "").strip()
        if name and len(name) >= 2 and name not in ambiguous_plants:
            herbs.setdefault(name, None)
    # 古籍篇名（别名表里的 entry）也是正名候选，图谱缺失时至少能走纯古籍检索。
    for entries in alias_to_entries.values():
        for entry in entries:
            if entry and entry not in ambiguous_plants:
                herbs.setdefault(entry, None)
    # Public query names only. Never synthesize graph ids or medicinal claims.
    if kg is not None or live is not None:
        for name in (
            *entry_map(),
            "西洋参",
            "太子参",
            "党参",
            "枸杞子",
            "金银花",
            "白术",
            "茯苓",
        ):
            if name not in alias_to_entries and name not in ambiguous_plants:
                herbs.setdefault(name, None)
    index = EntityIndex(
        herbs=herbs,
        alias_to_entries=alias_to_entries,
        preferred=preferred,
    )
    try:
        coordinator._entity_index = index
    except (AttributeError, TypeError):
        step("index_uncached")
    return index


def _canonical_name(name, index, coordinator):
    """Resolve name and ID together without repeating the graph lookup."""
    herb_id = index.herbs.get(name)
    resolve = getattr(getattr(coordinator, "kg", None), "resolve_herb", None)
    if resolve is not None:
        try:
            resolved = resolve(name)
        except (KeyError, ValueError, TypeError, RuntimeError, OSError):
            step("mapping_unavailable")
            resolved = None
        if (
            isinstance(resolved, dict)
            and herb_id
            and resolved.get("herb_id")
            and resolved.get("herb_id") == herb_id
        ):
            # Only rewrite a verified herb name under the *same* herb id.
            # A plant/entry synonym such as 枸杞 must not be silently
            # rewritten by resolve_herb into 地骨皮 when the resolved scope
            # is actually 枸杞子 (same plant, different medicinal part).
            return resolved.get("herb") or resolved.get(
                "name"
            ) or name, herb_id or resolved.get("herb_id")
    return name, herb_id


def _scope_for(name, index, coordinator):
    canonical, herb_id = _canonical_name(name, index, coordinator)
    variants = entry_map().get(canonical, ())
    # For a plant/common name resolved to a preferred herb, use the herb's
    # verified name for evidence while keeping the query name as an alias.
    if herb_id and index.preferred.get(name) == canonical:
        canonical = index.preferred[name]
    return Scope(canonical, herb_id, tuple(dict.fromkeys((name, canonical, *variants))))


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


def named_scope(name, index, coordinator):
    """Prefer exact names, but never choose an ambiguous alias silently."""
    if name in index.herbs:
        return _scope_for(name, index, coordinator), []
    choices = sorted(index.alias_to_entries.get(name) or ())
    if len(choices) == 1:
        return _scope_for(choices[0], index, coordinator), []
    return None, choices


def first_mention(question, index):
    text = re.sub(r"《[^》]*》", lambda m: " " * len(m[0]), question or "")
    hits = _hits(text, index.herbs.keys() | index.alias_to_entries.keys())
    for pos, name in hits:
        if (
            name not in index.herbs
            and pos
            and not re.search(
                r"(?:^|[\s，,、。？?「“]|请问|什么是|介绍|一下|古籍中|古书中|的|与|和|跟|那|换成|比较|对比|关于|了解|叫|是)$",
                text[:pos],
            )
        ):
            continue
        return pos, name
    return None


def resolve_turn_scope(question, coordinator, *, fallback=None, entry_hint=None):
    """Use the first longest mention, then the selected entry or previous scope."""
    index = build_index(coordinator)
    mention = first_mention(question, index)
    if mention:
        return named_scope(mention[1], index, coordinator)
    if entry_hint and entry_hint.strip():
        hint = entry_hint.strip()
        scope, candidates = named_scope(hint, index, coordinator)
        if scope or candidates:
            return scope, candidates
        if not fallback or fallback.name != hint:
            return None, []
    return fallback, []
