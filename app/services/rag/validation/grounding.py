"""Conservative checks for generated prose. Failure retains the local extracts."""

import re
import unicodedata


def compact(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))


NEGATIVE = re.compile(
    r"不宜|不可|不得|不能|不应|不具|不含|不适|不属于|不建议|并非|未见|未证实|尚无|没有|禁止|忌用|禁用|慎用|避免|无毒|不归|不主治|不治|无效|不用于"
)
STRONG = re.compile(
    r"疗效确切|临床证实|现代研究证实|研究表明|首选|特效|显著|必然|完全安全|保证|可替代|推荐使用|长期服用"
)


def check_quote_context(original, quote):
    """Reject quotes snipped out of a negated or qualified clause."""
    body, piece = compact(original), compact(quote)
    for occurrence in re.finditer(re.escape(piece), body):
        prefix = re.split(r"[。；;！？\n]", body[: occurrence.start()])[-1]
        if not NEGATIVE.search(prefix) and not re.search(r"[不无未非禁忌]$", prefix):
            return
    raise ValueError("Missing context around quotation")


def check_claims(text, refs):
    text = compact(text)
    quotes = [compact(ref["snippet"]) for ref in refs]
    evidence = " ".join(quotes)
    variants = re.findall(r"《([^》]+)》(?:作|写作|记作)“([^”]+)”", text)
    for book, wording in variants:
        if not any(r["title"] == book and wording in r["snippet"] for r in refs):
            raise ValueError("Misattributed book quotation")
    if (
        len({book for book, _ in variants}) >= 2
        and len({word for _, word in variants}) >= 2
    ):
        text = text.replace("写法略有差异", "")
    for pattern in (NEGATIVE, STRONG):
        if any(term not in evidence for term in pattern.findall(text)):
            raise ValueError("Unsupported qualification")
    if any(NEGATIVE.search(q) for q in quotes):
        # A matching negative word elsewhere is not enough to preserve its object.
        for q in quotes:
            for clause in re.split(r"[。；;！？]", q):
                if NEGATIVE.search(clause) and clause not in text:
                    raise ValueError("Changed negative statement")
    for ref, quote in zip(refs, quotes, strict=True):
        if ref["source_type"] != "KG":
            continue
        field = ref["section"].split("·")[-1]
        if field == "归经":
            organs = re.findall(r"大肠|小肠|膀胱|三焦|心包|[心肝脾肺肾胃胆]", text)
            if any(organ not in quote for organ in organs) and len(refs) == 1:
                raise ValueError("Unsupported meridian")
        if field == "性味":
            for match in re.finditer(
                r"(?:性(?:为|属)?|药性(?:为)?)(微寒|微温|大热|大寒|寒|热|温|凉|平)",
                text,
            ):
                if match[1] not in quote:
                    raise ValueError("Unsupported nature")
            for taste in re.findall(r"味(?:为)?([酸苦甘辛咸淡涩])", text):
                if taste not in quote:
                    raise ValueError("Unsupported taste")
    # Detect unsupported additions even when another part of the paragraph is verbatim.
    support = " ".join(
        compact(r["title"] + " " + r["section"] + " " + r.get("subject", ""))
        for r in refs
    )
    support += " " + evidence
    if any(ref["source_type"] == "WEB" for ref in refs):
        text = text.replace("联网资料概述", "联网资料")
    prose = re.sub(
        r"知识图谱|图谱|古籍|文献|药典|联网|网页|网络资料|资料|记载|记录|收录|提到|描述|显示|指出|"
        r"又名|别称|别名|又称|又叫|还称|称为|功效|性状|包括|主要|具有|传统|相关|其中|此外|以及|可以|"
        r"根据|见于|可见|分别|还有|也有|通常|一般|归经|归入|药性|性味|味(?=[酸苦甘辛咸淡涩])|"
        r"性(?=[微大寒热温凉平])|归(?=[心肝脾肺肾胃胆大小膀三])|(?<=[心肝脾肺肾胃胆肠胱焦包])经|"
        r"[将把在的了为和与及或是有中还也其它]",
        " ",
        text,
    )
    for token in re.findall(r"[㐀-鿿]{2,}|[0-9]+(?:\.\d+)?", prose):
        if token in support:
            continue
        if token[0].isdigit() or any(
            token[i : i + 2] not in support for i in range(len(token) - 1)
        ):
            raise ValueError("Unsupported claim wording")
