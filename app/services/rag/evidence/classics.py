"""Field-specific, contiguous quotations from historical entries."""

import re

from ..understanding.fields import POPULATION
from ..understanding.traits import COLORS, SHAPES, SKIN, trait_key
from ..validation.safety import unsafe

# Avoid treating narrative phrases like 畏人得其法、反掌、恶汁 as drug relationships.
_RELATION = r"相反|相恶|相畏|(?:^|[，、；∶：])(?:反|恶|畏)(?!人|掌|汁|物|心|风|寒|热|之)[㐀-鿿]{2,10}(?=[、，。；）]|$)"
_PATTERNS = {
    "contraindications": r"禁忌|禁用|禁服|慎用|慎服|不宜(?:用|服|食|与|同)|不可(?:同用|同服|与|服|食)|勿(?:食|用|服)|(?:^|[，；∶：])忌[㐀-鿿]"
    + "|"
    + _RELATION,
    "population": r"(?:者|人|证|病|虚|热|寒|满|渴|妇|孕|嗽|喘|泻|血|火|痛|痰|症|儿)[^。；]{0,14}(?:不宜(?:用|食|服)|禁用|慎用|勿用|勿食|勿服|禁服|不可食|不可服|不可用)",
    "pair": _RELATION + r"|不宜与|不可同用|不可同服|不可与|配伍禁忌",
    "toxicity": r"^(?:【气味】)?(?:味?[酸苦甘辛咸淡涩平寒热凉温微大，、\s]{1,18})?(?:有毒|无毒|有?[大小微甚]毒)(?:。|$)",
    "effects": r"【主治】|^主(?:治)?[^，。]{2,30}",
    "indications": r"【主治】|^主(?:治)?[^，。]{2,30}",
    "nature": r"【气味】|^味[甘辛苦酸咸淡]",
    "part": r"入药|药用|用其(?:根|叶|花|子|茎)",
    "origin": r"【集解】|^生[㐀-鿿]{2,12}(?:川谷|山谷|山中)",
    "identification": r"辨真伪|伪者|真者|辨之|辨别",
    "appearance": r"形如|状如|茎叶|叶似|叶如|根如|花如|叶形",
    "meridian": r"(?:入|归|走|通入)[^。；]{0,24}经|手足十二经",
    "harvest": r"采收|采挖|采摘|采(?:根|叶|花|实|茎|子)|月[^。]{0,8}采",
    "processing": r"【修治】|炮制|修治|酒制|蜜炙|炒黄|炮炙",
    "storage": r"贮藏|贮存|密封|收藏|封贮|阴干藏|收贮",
    "latin_name": r"[A-Z][a-z]{2,} [a-z]{2,}",
}
PATTERNS = {key: re.compile(value) for key, value in _PATTERNS.items()}
PATTERNS.update(color=re.compile(f"{COLORS.pattern}|{SKIN.pattern}"), shape=SHAPES)


def focus_keys(question, keys):
    if keys == ("appearance",):
        # 古籍记形态用“叶如/茎赤/形如”等原词，不用现代药典“性状”一节。
        return (trait_key(question) or "appearance",)
    if keys == ("contraindications",) and POPULATION.search(question):
        return ("population",)
    if keys == ("contraindications",) and "配伍" in question:
        return ("pair",)
    # Keep the existing heading-based selection for these common stand-alone topics.
    headings = {"effects", "indications", "nature", "appearance", "identification"}
    if set(keys) - headings and all(k in PATTERNS for k in keys):
        return tuple(keys)
    return ()


def supported_relation(quote, names):
    """Require a named relation object instead of treating arbitrary prose as a drug pair."""
    objects = re.findall(
        r"(?:^|[，、；∶：])(?:反|恶|畏)([㐀-鿿]{2,10})(?=[、，。；）]|$)", quote
    )
    return any(obj in names for obj in objects) or (
        "相" in quote
        and any(word in names for word in re.findall(r"[㐀-鿿]{2,8}", quote))
    )


def passages(text, keys, names=None):
    """Never combine clauses from different locations or remove their negations."""
    for match in re.finditer(r"[^。！？\n]+[。！？]?", text):
        quote = match[0].strip().lstrip("）")
        if quote.startswith("（") and "）" not in quote:
            quote = quote[1:]
        if not 2 <= len(quote) <= 180 or quote.endswith("？") or unsafe(quote):
            continue
        if "【释名】" in quote or re.search(r"一名|又名|亦名", quote):
            continue
        if (
            names
            and re.search(_RELATION, quote)
            and not supported_relation(quote, names)
        ):
            continue
        if any(PATTERNS[key].search(quote) for key in keys):
            yield quote


def focused_records(records, keys, names=None):
    for row in records:
        if row["source_type"] != "VECTOR":
            yield row
            continue
        for quote in passages(row["text"], keys, names):
            yield dict(row, text=quote)
