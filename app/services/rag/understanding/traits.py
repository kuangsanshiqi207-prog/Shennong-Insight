"""Keep specific appearance questions intact through planning and extraction."""

import re

COLOR = r"颜色|什么色|啥色|何色|色泽|哪种色"
SHAPE = r"形状|什么形|啥形|什么样子"
TRAIT = re.compile(f"{COLOR}|{SHAPE}")
PART = r"果实|果子|果皮|根茎|块根|花蕾|花瓣|花序|花蕊|叶片|种子|树皮|根皮|花|叶|茎|根|果|实|苗|蕊|蔓"
VALUE = r"(?:淡|浅|深|暗|鲜|微|略)?[红赤紫黄绿白黑青橙褐粉棕灰蓝]{1,2}色?"
FORM = r"(?:近|呈|略呈|长)?(?:椭圆|卵圆|卵|圆柱|圆锥|球|扁圆|披针|心|圆|条)形|(?:形微长|形)?[如似][㐀-鿿]{1,6}?(?=而|且|[，。；、]|$)"
COLORS = re.compile(
    rf"(?P<part>{PART})(?:、蕊都|为|呈|色为|色|是)?(?P<value>{VALUE})"
    rf"|(?:结|生|开|小|大|引)(?P<before>{VALUE})(?P<after>{PART})"
)
# A later “皮” can refer to a root or fruit described in the same short phrase.
SKIN = re.compile(
    rf"(?P<parent>根|果实|果)(?:长|粗|细|大|小|形)[^花叶果根茎皮。！？；\n]{{0,24}}，皮(?P<skin>{VALUE})(?=[，。；、]|$)"
)
SHAPES = re.compile(rf"(?P<part>{PART})(?:[，,](?=形)|为|呈|是)?(?P<value>{FORM})")
ALIASES = {"实": "果实", "果": "果实", "果子": "果实", "叶片": "叶", "蕊": "花蕊"}


def trait_key(question):
    color = bool(re.search(COLOR, question))
    shape = bool(re.search(SHAPE, question))
    if color != shape:
        return "color" if color else "shape"


def subject_name(request):
    # A plant name can resolve to a different medicinal material (e.g. its bark).
    entries = (request.scope.name, *getattr(request.scope, "entries", ()))
    return max((n for n in entries if n in request.question), key=len, default=request.scope.name)


def target_parts(request):
    name = subject_name(request)
    text = request.question.replace(name, "")
    explicit = re.findall(PART, re.sub("其实|实际|如果|效果|结果|实物|真实", "", text))
    source = (getattr(request, "card", None) or {}).get("part") or ""
    if name != request.scope.name:
        source = ""
    if "花序" in source:
        source = source.replace("花序", "花")
    # A suffix in the herb name is not a user-specified plant part.
    if trait_key(request.question) == "color" and not re.search("药用部位|药材|饮片|入药", text):
        source = ""
    parts = explicit or re.findall(PART, source)
    return {ALIASES.get(part, part) for part in parts}


def observations(text, key, targets):
    pattern = COLORS if key == "color" else SHAPES
    if key == "color":
        for match in SKIN.finditer(text):
            part = match["parent"][0] + "皮"
            if not targets or part in targets:
                yield part, color_label(match["skin"]), match[0]
    for clause in re.split(rf"，(?!形)|、(?!蕊都|{VALUE}(?:[，。；]|$))|[。；！？\n]", text):
        if re.search("不|未|无|非|或|初|后|时|变|转|渐|尚|若|一说|有的", clause):
            continue
        for match in pattern.finditer(clause):
            part = match["part"] or match["after"]
            part = ALIASES.get(part, part)
            if targets and part not in targets:
                continue
            value = match["value"] or match["before"]
            if match.end() < len(clause) and clause[match.end()] in "白红紫黄绿黑褐或转变":
                continue
            if key == "color":
                extra = re.fullmatch(rf"、({VALUE})", clause[match.end():])
                if extra:
                    yield part, color_label(value), clause[match.start():]
                    yield part, color_label(extra[1]), clause[match.start():]
                    continue
                value = color_label(value)
            yield part, value, match[0]


def color_label(value):
    value = value.rstrip("色")
    return ("红" if value == "赤" else value) + "色"
