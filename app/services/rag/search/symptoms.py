"""Educational lookup of symptom → TREATS → formula, without patient inference."""

import re
import sqlite3
import unicodedata

from app.integration.triplestore import KGStoreError

from ..evidence.records import _kg_formula_records, citations_of
from ..generation.responses import refusal
from ..validation.safety import medical_request, unsafe

# Only fully consumed symptom descriptions may enter this read-only route.
PREFIX = re.compile(r"^(?:我|本人|最近|近来|这几天|这两天|有点|有些|有|出现了?|总是|经常|一直|感觉|偶尔|症状是|请问)+")
LOOKUP = re.compile(
    r"(?:[,，。；;]?)(?:请问|想了解|想查查|科普一下|图谱中|药典里|请|帮我查查)*"
    r"(?:有哪(?:些|几种)|有何|有什么|有没有|哪些|有|查找|看看)?(?:推荐一下|推荐的?)?"
    r"(?:相关的?|关联的?|对应的?)?(?:方剂|药方|方子)(?:有哪些|有什么|资料|记载|吗|推荐|呢)?$"
)
ALIASES = {"睡不着": "失眠", "头疼": "头痛", "拉肚子": "腹泻", "发烧": "发热"}
EXCLUDE = re.compile(
    r"孕|哺乳|孩子|儿童|宝宝|婴儿|幼儿|岁|老人|出血|咯血|吐血|咳血|胸痛|胸闷|呼吸困难|"
    r"喘不上气|昏迷|抽搐|剧烈|突发|高烧|高热|中毒|过敏|意识不清|晕厥|自杀|急性|"
    r"适合我|给我|帮我开|怎么治|怎么用|吃什么|该吃|剂量|用量|服用|诊断|处方|没有|不是|不伴|无[症咳]"
)
NOTICE = "这些是主治原文中的症状关联，不能据此判断你适合哪种方剂。请勿自行按条目用药，症状持续或加重请就医。"


def symptom_terms(question):
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", question)).strip("。?!！？，,")
    if unsafe(text):
        return ()
    body, lookup = LOOKUP.subn("", text)
    if EXCLUDE.search(body) or medical_request(body):
        return ()
    if not lookup and not body.startswith(("我", "本人", "最近", "近来", "这几天", "这两天")):
        return ()
    parts = re.split(r"[,，、;；]|同时伴有|伴有|还有|并且|以及|和|伴", body.strip("，,。"))
    if not 1 <= len(parts) <= 4:
        return ()
    terms = [PREFIX.sub("", part) for part in parts]
    if not all(re.fullmatch(r"[㐀-鿿]{2,12}", term) for term in terms):
        return ()
    return tuple(dict.fromkeys(ALIASES.get(term, term) for term in terms))


def linked_ids(kg, term):
    # Match the exact node, not a narrower syndrome that merely contains the word.
    page = 0
    while True:
        batch = kg.list_nodes(ntype="symptom", q=term, size=200, page=page)
        if not isinstance(batch, dict) or not batch.get("items"):
            return None
        for node in batch["items"]:
            if node["name"] == term:
                return {edge["peer"] for edge in kg.neighbors(node["id"])["in"]
                        if edge["predicate"] == "TREATS" and edge.get("peer")}
        page += 1
        if page * 200 >= batch["total"]:
            return None


def symptom_answer(kg, terms):
    if not all(callable(getattr(kg, key, None)) for key in ("list_nodes", "neighbors", "get_formula")):
        return None
    try:
        groups = [linked_ids(kg, term) for term in terms]
        if all(ids is None for ids in groups):
            return None
        if any(ids is None for ids in groups):
            return dict(refusal("REFUSE", "CLARIFY"),
                        answer="有部分描述无法对应到图谱症状，未按单个症状列方。请用简短症状名分别查询。")
        records = []
        for key in sorted(set.intersection(*groups)):
            row = kg.get_formula(key)
            if not row or not row.get("source") or unsafe(row["name"]):
                continue
            refs = _kg_formula_records(row)
            if refs and all(term in refs[0]["text"] for term in terms):
                records.append(refs[0])
    except (KGStoreError, sqlite3.Error):
        return dict(refusal("REFUSE", "EVIDENCE_NOT_FOUND"),
                    answer="辨证寻方图谱暂不可用，暂时无法核对方剂主治。")
    label = "、".join(terms)
    if not records:
        return dict(refusal("REFUSE", "EVIDENCE_NOT_FOUND"),
                    answer=f"未找到主治原文同时明确提及「{label}」的关联方剂。请勿仅凭症状自行选药。")
    records.sort(key=lambda ref: ref["title"])
    shown = records[:3]
    lines = [f"辨证寻方｜图谱中有 {len(records)} 条方剂主治提到「{label}」。"
             "以下按名称排列，最多展示 3 条，不代表适用程度。"]
    lines.extend(f"{ref['title']}：{ref['text']}[{n}]" for n, ref in enumerate(shown, 1))
    lines.append(NOTICE)
    return dict(route="KG", answer="\n\n".join(lines), refused=False, reason="OK",
                evidence_count=len(records), citations=citations_of(shown), _formula_list=True)
