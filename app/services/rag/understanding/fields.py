"""Shared vocabulary for routing, query splitting and field inheritance."""

import re

from .traits import TRAIT, trait_key

ALIAS = re.compile(
    r"别名|别称|俗名|异名|又名|又叫|又称|其他名字|其它名字|"
    r"(?:还|另)?有(?:哪些|什么|啥)(?:其他|其它|别的)?(?:叫法|名字|称呼)|还叫(?:什么|啥)"
)
POPULATION = re.compile(
    r"人群禁忌|(?:哪些人|什么人|哪类人|什么情况|哪些情况|何种情况).{0,8}(?:禁忌|禁用|慎用|不宜|用不得|不适合|不能用)"
)
FORMULA = re.compile("方剂|药方|方子|成药|哪些方|什么方|哪几方")


def normalize_fields(text):
    return re.sub(
        r"《[^》]+》|(?:" + ALIAS.pattern + r")",
        lambda m: m[0] if m[0].startswith("《") else "别名",
        text,
    )


FIELDS = {
    "nature": ("性味", "性味|药性|气味|味道|什么性"),
    "meridian": ("归经", "归经|归.{0,5}经|入.{0,5}经|走哪.{0,2}经"),
    "effects": ("功效", "功效|功能|(?<!副)作用|有什么用"),
    "indications": ("主治", "主治|适应[症证]|用于什么|治什么|治疗哪些|治哪些|适用病症"),
    "contraindications": (
        "禁忌",
        "禁忌|注意事项|需.*注意|要注意|忌讳|禁用|慎用|使用注意|有什么忌|有哪些忌|忌什么|忌哪些|有何禁忌|避忌",
    ),
    "toxicity": ("毒性", "有毒|毒性|有没有毒"),
    "part": ("药用部位", "部位|哪.{0,3}入药|哪.{0,3}部分|用的是什么位置"),
    "origin": (
        "基原",
        "基原|来源植物|原植物|药材来源|植物来源|来自哪.*植物|什么植物|来源",
    ),
    "latin_name": ("拉丁名", "拉丁"),
    "storage": ("贮藏", "贮藏|储藏|贮存|储存|保存|存放|保管"),
    "harvest": ("采收", "采收|采挖|采摘|采集|采药|采季|什么时候采|收获"),
    "processing": ("炮制", "炮制|加工|修治"),
    "identification": ("鉴别", "鉴别|辨别|辨认|分辨|鉴定|辨真伪"),
    "appearance": ("性状", "性状|外观|长什么样|长啥样|" + TRAIT.pattern),
}


# A general introduction is a multi-field request, even without field words.
OVERVIEW_GROUPS = (
    ("药材来源", ("origin", "part")),
    ("性味与归经", ("nature", "meridian")),
    ("传统功效与主治", ("effects", "indications")),
    ("使用注意", ("contraindications",)),
)
OVERVIEW_FIELDS = tuple(key for _, keys in OVERVIEW_GROUPS for key in keys)


def herb_overview(question, name):
    if not name:
        return False
    text = re.sub(r"[\s，,。！!？?]", "", question)
    return bool(re.fullmatch(
        r"(?:请问|请|帮我|我想了解|我想知道|给我|能否|能不能|详细|全面|综合|简单|科普|"
        r"介绍|说说|讲讲|一下|什么是|什么叫做?|中药材?|药材)*"
        + re.escape(name)
        + r"(?:这味|这种|这是什么|这个|是一种|是什么|是个什么|是啥|样的|什么|中药材?|药材|药物|药|"
          r"的|基本|详细|全面|综合|介绍|简介|概述|资料|信息|呢|吗)*",
        text,
    )) and any(word in text.replace(name, "", 1) for word in (
        "什么", "是啥", "介绍", "了解", "简介", "概述", "科普", "资料", "信息", "说说", "讲讲"
    ))


def requested_fields(question):
    keys = [key for key, (_, pattern) in FIELDS.items() if re.search(pattern, question)]
    if POPULATION.search(question) and "contraindications" not in keys:
        keys.append("contraindications")
    return keys


def subqueries(question, name):
    """Separate conflicting retrieval paths, keeping compatible KG fields together."""
    if re.search(
        "古籍|古人|古代|古书|历代|药典|原文|《|配伍|同用|相克|一起|比较|区别|对比|除了|不要|不问|无需|不想",
        question,
    ):
        return []
    parts = []
    fields = requested_fields(question)
    if "appearance" in fields:
        fields.remove("appearance")
        trait = TRAIT.search(question)
        parts.append(("性状", name + "的" + (trait[0] if trait else "性状")))
    if fields:
        label = "、".join(FIELDS[key][0] for key in fields)
        parts.append((label, name + "的" + label))
    if ALIAS.search(question):
        parts.append(("别名", name + "的别名"))
    if FORMULA.search(question):
        parts.append(("相关方剂", name + "的相关方剂"))
    return parts if len(parts) > 1 else []


def field_labels(question):
    labels = [FIELDS[key][0] for key in requested_fields(question)]
    if "性状" in labels and (key := trait_key(question)):
        labels[labels.index("性状")] = "颜色" if key == "color" else "形状"
    if POPULATION.search(question):
        labels[labels.index("禁忌")] = "人群禁忌"
    if ALIAS.search(question):
        labels.append("别名")
    if FORMULA.search(question):
        labels.append("相关方剂")
    return labels


# Only complete field requests can implicitly target every member of a comparison.
_FIELD_NAMES = {label for label, _ in FIELDS.values()} | {
    "颜色",
    "形状",
    "药性",
    "别名",
    "方剂",
    "相关方剂",
    "作用",
}
_FIELD = "(?:" + "|".join(sorted(_FIELD_NAMES, key=len, reverse=True)) + ")"
_FIELD_ONLY = re.compile(rf"(?:那么|那)?{_FIELD}(?:[、和与及]{_FIELD})*(?:呢)?")


def bare_fields(text):
    return field_labels(text) if _FIELD_ONLY.fullmatch(text) else []
