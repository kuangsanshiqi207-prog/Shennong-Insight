"""Compile positive catalogue filters and run them only against graph evidence."""

import asyncio
import json
import re
from dataclasses import dataclass

import httpx

from app.core.config.rag import INTENT_MAX_TOKENS, INTENT_TIMEOUT_S
from app.core.exceptions import QaTimeout, RagUnavailable

from ..evidence.records import _kg_herb_records, citations_of
from ..generation.responses import refusal
from ..generation.templates import prompt
from ..validation.safety import unsafe

FILTER_PROMPT = prompt("filters")
LABELS = {"effects": "功效", "nature": "性味", "meridian": "归经", "part": "药用部位"}
FORMULA = re.compile("方剂|药方|方子")
HEAD = re.compile(r"(?:哪些|哪几味|哪种|哪一?味|哪个|什么)(?:中草药|中药材|药材|草药|中药|药物|方剂|药方|方子)?")
UNSUPPORTED = re.compile(r"不|没有|除了|排除|或者|或|无|非|至少|之一|以外|不能|禁忌|相克|毒性|用量")


@dataclass(frozen=True)
class FilterPlan:
    # Every predicate must hold on the same entity.
    conditions: tuple[tuple[str, str], ...]
    group: tuple[str, ...] | None = None


def clarify(message):
    return dict(refusal("REFUSE", "CLARIFY"), answer=message)


def clauses(question):
    text = re.sub(r"[，,？?。！!\s]", "", question).rstrip("呢")
    text = re.sub(
        r"^(?:请问|请|帮我查一下|全库中?|整个知识库中?|所有药材中?|全部药材中?|它们中?|其中|两者中?|"
        r"上述药材中?|这[两三几]味药材中?|刚才的药材中?)+", "", text
    )
    text = re.sub(r"^有(?=哪些|什么)", "", text)
    if HEAD.match(text):
        text = HEAD.sub("", text, count=1)
    else:
        text = re.sub(r"的?(?:中药材|药材|中药|草药|方剂|药方|方子)有哪些$", "", text)
    return [s for s in re.split(r"以及|并且|同时|并|且|和|与|、", text) if s]


def literal(term, formula):
    if formula:
        return "composition", re.sub(r"^(?:含有|含|包含|由|包括)", "", term).removesuffix("组成")
    for key, pattern in (
        ("nature", r"(?:药?性|味)(?:为|偏)?(.+)"),
        ("meridian", r"(?:归|入)(.+?)经"),
        ("part", r"(?:药用部位为|以)(.+?)(?:入药)?"),
        ("effects", r"(?:具有|具备|可以|能|有)(.+?)(?:的)?(?:功效|作用)?"),
        ("effects", r"(.+?)(?:的)?(?:功效|作用)"),
    ):
        match = re.fullmatch(pattern, term)
        if match:
            return key, match[1]


async def interpret(terms, client):
    if not client:
        return []
    try:
        async with asyncio.timeout(INTENT_TIMEOUT_S):
            raw = await client.chat(
                [{"role": "system", "content": FILTER_PROMPT},
                 {"role": "user", "content": json.dumps(terms, ensure_ascii=False)}],
                temperature=0, max_tokens=INTENT_MAX_TOKENS, disable_thinking=True,
            )
        data = json.loads(raw)
        if not isinstance(data, list) or len(data) != len(terms):
            return []
        if any(not isinstance(pair, list) or len(pair) != 2 or
               not all(isinstance(v, str) for v in pair) for pair in data):
            return []
        return data
    except (ValueError, TypeError, TimeoutError, RuntimeError, httpx.HTTPError, QaTimeout, RagUnavailable):
        return []


async def plan_filters(question, group, client):
    formula = bool(FORMULA.search(question))
    if formula and not re.search(r"含|包括|组成", question):
        return None
    terms = clauses(question)
    if not terms or len(terms) > 5 or UNSUPPORTED.search(question):
        return None
    pairs = [literal(t, formula) for t in terms]
    if not all(pairs):
        pairs = await interpret(terms, client)
    if not pairs:
        return None
    checked = []
    for term, (key, value) in zip(terms, pairs, strict=True):
        if key not in ({"composition"} if formula else LABELS) or value not in term:
            return None
        if not re.fullmatch(r"[㐀-鿿]{1,16}", value) or value in LABELS.values():
            return None
        if key == "effects" and len(value) < 2:
            return None
        checked.append((key, value))
    return FilterPlan(tuple(checked), group)


def catalogue(kg, formula):
    fetch = kg.list_formulas if formula else kg.list_herbs
    page = 0
    while True:
        batch = fetch(page=page, size=100)
        yield from batch["items"]
        page += 1
        if not batch["items"] or page * 100 >= batch["total"]:
            break


def matches(row, key, value):
    data = row.get(key) or []
    if key in {"composition", "meridian"}:
        return value in data
    if key == "nature":
        return value in re.split(r"[、，。；,\s]+", data or "")
    if key == "effects":
        return any(value in item for item in data)
    return value == data


async def evidence(kg, plan):
    formula = plan.conditions[0][0] == "composition"
    records = []
    rows = await asyncio.to_thread(lambda: list(catalogue(kg, formula)))
    keys = {key for key, _ in plan.conditions}
    for index, row in enumerate(rows):
        if index % 32 == 0:
            await asyncio.sleep(0)
        if plan.group is not None and row["name"] not in plan.group:
            continue
        if keys & {"meridian", "nature"}:
            row = await kg.get_card(row["herb_id"])
            if not row:
                continue
        if not all(matches(row, k, v) for k, v in plan.conditions):
            continue
        if formula:
            text = "组成：" + "、".join(row["composition"])
            if unsafe(text):
                continue
            refs = [dict(source_type="KG", doc_id=row["formula_id"], title=row["name"],
                         section="知识图谱·方剂组成", text=text)]
        else:
            labels = {LABELS[k] for k in keys}
            refs = [r for r in _kg_herb_records(row) if r["section"].split("·")[-1] in labels]
            if len(refs) != len(labels):
                continue
        records.append((row["name"], refs))
    return records


async def shared_effects(kg, group):
    """Compare exact effect tags only; do not infer interchangeability."""
    rows = await asyncio.to_thread(lambda: list(catalogue(kg, False)))
    tags = {}
    refs = {}
    for row in rows:
        name = row["name"]
        if name not in group:
            continue
        for ref in _kg_herb_records(row):
            if ref["section"].endswith("·功效"):
                refs[name] = ref
                for tag in row["effects"]:
                    tags.setdefault(tag, set()).add(name)
    citations, lines = [], []
    for tag, owners in tags.items():
        if len(owners) < 2:
            continue
        names = []
        for name in group:
            if name in owners:
                if refs[name] not in citations:
                    citations.append(refs[name])
                names.append(f"{name}[{citations.index(refs[name]) + 1}]")
        lines.append(f"{tag}：" + "、".join(names))
    if not lines:
        return dict(refusal("REFUSE", "EVIDENCE_NOT_FOUND"),
                    answer="上轮药材未检索到完全相同的功效条目，不能据此排除近义表述。")
    missing = [name for name in group if name not in refs]
    if missing:
        lines.append("缺少功效资料：" + "、".join(missing))
    return dict(route="KG", answer="上轮药材中相同的功效条目如下。\n" + "\n".join(lines),
                refused=False, reason="PARTIAL" if missing else "OK",
                evidence_count=len(citations), citations=citations_of(citations))


async def search_collection(service, question, group):
    if group == ():
        return clarify("请先说明要从哪几味药材中筛选。")
    kg = getattr(service.coordinator, "kg", None)
    if (group and not UNSUPPORTED.search(question)
            and re.search(r"(?:相似|相同|共同|类似|一样)的?(?:功效|作用)|功效(?:相似|相同|类似|一样)", question)):
        if not callable(getattr(kg, "list_herbs", None)):
            return clarify("图谱目录暂不可用，请稍后再试。")
        return await shared_effects(kg, group)
    client = service.llm if service.mode == "course-llm" else None
    plan = await plan_filters(question, group, client)
    if not plan or (group and FORMULA.search(question)):
        return clarify("请说明按条件筛选的范围和属性，例如“哪些药材性寒且归肺经”或“哪些方剂含有人参和甘草”。")
    formula = plan.conditions[0][0] == "composition"
    if formula and len(plan.conditions) == 1:
        # Single ingredient lookups already support aliases, dialogue and web fallback.
        from ..understanding.entities import resolve_turn_scope

        scope, candidates = resolve_turn_scope(plan.conditions[0][1], service.coordinator)
        if scope or candidates:
            return None
    if not callable(getattr(kg, "list_formulas" if formula else "list_herbs", None)):
        return clarify("图谱目录暂不可用，请稍后再试。")
    records = await evidence(kg, plan)
    scope = "上轮药材" if group else "本地图谱"
    criteria = "、".join(f"{LABELS.get(k, '组成')}含“{v}”" for k, v in plan.conditions)
    if not records:
        return dict(refusal("REFUSE", "EVIDENCE_NOT_FOUND"),
                    answer=f"{scope}中未找到符合「{criteria}」的原文记录，不能据此排除其他表述。")
    unit = "个方剂" if formula else "味药材"
    lines = [f"{scope}中有 {len(records)} {unit}符合「{criteria}」。"]
    if len(records) > 8:
        lines.append("以下展示前 8 条。")
    citations = []
    for name, refs in records[:8]:
        parts = []
        for ref in refs:
            citations.append(ref)
            parts.append(f"{ref['text']}[{len(citations)}]")
        lines.append(name + "：" + "；".join(parts))
    return dict(route="KG", answer="\n".join(lines), refused=False, reason="OK",
                evidence_count=sum(len(r) for _, r in records), citations=citations_of(citations))
