"""Evidence-only matching for visual descriptions. Never set a guessed herb as the active scope."""

import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WARNING = "文字线索不能确认物种或药材身份，请勿据此采食或入药。"
DRY = re.compile(r"药材|饮片|切片|干品|干燥|晒干|断面|根段|药店|药铺|中药材|一味中药")
START = re.compile(
    r"野外|路边|山上|看到|发现|捡到|长着|有一[种株棵味]|这[是株棵种]|识别|辨认|猜猜|什么(?:草|树|花|植物|药材|中药|药)|哪[种味]|叫什么"
)
RISK = re.compile(
    r"能.{0,3}[吃喝用服]|可.{0,3}[吃喝服]|食用|泡水|入药|中毒|误食|能治|能采|可采"
)
FEATURES = {
    "方茎": r"方茎|四[方棱角]|方柱形|茎[干秆部]?(?:呈|是|为)?方[的形]",
    "圆茎": r"圆茎|茎(?:是|呈)?圆[形的]",
    "锯齿": r"锯齿|齿状边缘|边缘.{0,3}小齿",
    "全缘": r"全缘|叶[边缘]+(?:很)?光滑",
    "叶对生": r"对生|叶[^，。]{0,5}(?:成对|两两相对|一对一对)|^(?:是)?(?:成对|一对一对)",
    "叶互生": r"互生|交替(?:生长|排列|长)|左右交错",
    "叶基生": r"基生|贴地|从根部长|根生叶",
    "心形叶": r"心[形型]|像.{0,2}爱心",
    "卵形叶": r"卵[形型]|鸡蛋形",
    "扇形叶": r"扇[形型]|像.{0,3}扇子",
    "叶背紫色": r"(?:叶背|叶子?背面|叶片背面)[^，。]{0,7}紫",
    "羽状深裂": r"羽状深裂|羽毛状",
    "掌状三裂": r"掌状[三3]裂",
    "莲座状": r"莲座",
    "长叶柄": r"长叶柄|叶柄.{0,2}长",
    "叶脉分叉": r"叶脉.{0,3}分叉",
    "穗状花序": r"穗状|像麦穗",
    "花成对": r"花成对|两朵一组",
    "白花": r"白色?的?小?花|花[朵冠色]?(?:是|呈|为|由)?白",
    "黄花": r"黄色?的?小?花|花[朵冠色]?(?:是|呈|为)?黄|白色?变为?黄色?",
    "紫花": r"紫红?色?的?小?花|花[朵冠色]?(?:是|呈|为)?淡?紫",
    "白色苞片": r"白色苞片|四片白色",
    "藤本": r"藤本|藤蔓|爬藤|缠绕",
    "乔木": r"乔木|大树|一棵树",
    "白色乳汁": r"白色?乳汁|乳白色?汁",
    "鱼腥味": r"鱼腥|像鱼.{0,3}腥",
    "芳香": r"芳香|香味|香气|很香|清香",
    "清凉气味": r"清凉|薄荷味|凉凉的",
    "圆柱形": r"圆柱|圆棒",
    "纺锤形": r"纺锤",
    "圆片": r"圆形.{0,2}片|圆片",
    "纵皱纹": r"纵皱|纵向.{0,2}皱纹",
    "横纹": r"横纹|横向纹",
    "皮孔": r"皮孔",
    "须根": r"须根|根须",
    "粉性": r"粉性|粉质",
    "纤维性": r"纤维",
    "中空": r"中空|空心",
    "放射状": r"放射|菊花心",
    "质脆": r"质脆|易折断|很脆",
    "质硬": r"质[地较]?[坚硬]|坚硬|很硬",
    "星点": r"星点",
    "芦碗": r"芦碗",
    "红棕色": r"红棕|棕红",
    "灰棕色": r"灰棕|棕灰",
    "黄棕色": r"黄棕|棕黄",
    "黄白色": r"黄白|白黄色",
    "气微": r"气微|气味很淡",
}
PATTERNS = {k: re.compile(v) for k, v in FEATURES.items()}
OPPOSITES = [
    ("方茎", "圆茎"),
    ("锯齿", "全缘"),
    ("叶对生", "叶互生"),
    ("心形叶", "扇形叶"),
    ("乔木", "藤本"),
    ("芳香", "鱼腥味"),
]


def features(text):
    yes, no = set(), set()
    for key, rx in PATTERNS.items():
        for m in rx.finditer(text):
            negative = re.search(
                r"(?:没(?:有)?|不是|不呈|无|不带|不具|不|未见)(?:明显的?)?$",
                text[: m.start()],
            )
            if re.search(r"没有|不是|不带|不呈|无|未见", m.group()):
                negative = True
            (no if negative else yes).add(key)
    return yes - no, no


@lru_cache(maxsize=1)
def plants():
    rows = json.loads((ROOT / "ops/data/plant_traits.json").read_text("utf-8"))
    profiles = []
    for row in rows:
        traits, sources = set(), []
        for part in (row, row.get("extra")):
            if not part:
                continue
            attrs = features(part["text"])[0]
            traits.update(attrs)
            sources.append(
                (
                    attrs,
                    {
                        "source_type": "PLANT",
                        "doc_id": "plant:" + row["name"] + ":" + str(len(sources)),
                        "title": part["source"],
                        "section": row["name"] + "·形态与气味",
                        "snippet": "资料概述：" + part["text"],
                        "url": part["url"],
                    },
                )
            )
        profiles.append((row["name"], traits, sources))
    return profiles


def graph_appearance(coordinator, name):
    repo = getattr(getattr(coordinator, "kg", None), "_repo", None)
    node = (getattr(repo, "herb_by_name", None) or {}).get(name, {})
    body = node.get("appearance") or node.get("性状")
    if isinstance(body, str) and body.strip():
        ref = {
            "source_type": "KG",
            "doc_id": node.get("id") or name,
            "title": node.get("source") or "中药知识图谱",
            "section": name + "·性状",
            "snippet": body[:350],
        }
        return {
            "answer": name + "的性状：" + body[:350] + "[1]",
            "citations": [ref],
            "evidence_count": 1,
            "route": "KG",
            "reason": "OK",
            "refused": False,
        }


def graph_materials(coordinator):
    """Only macroscopic descriptions qualify. 鉴别 often describes microscopy."""
    repo = getattr(getattr(coordinator, "kg", None), "_repo", None)
    rows = []
    for name, node in (getattr(repo, "herb_by_name", None) or {}).items():
        body = node.get("appearance") or node.get("性状")
        if not isinstance(body, str) or not body.strip():
            continue
        traits = features(body)[0]
        if traits:
            rows.append((name, traits, (node, body)))
    return rows


MORE = re.compile(
    r"看不清|不确定|不知道|没注意|没看见|没开花|还需要补充|还要描述|还能看什么|还有什么特征"
)
PLANT_QUESTIONS = [
    ("叶对生 叶互生 叶基生", "叶子是成对长在同一节、左右交替排列，还是从根部长出？"),
    ("叶背紫色", "叶背有没有明显的紫色？"),
    (
        "心形叶 卵形叶 扇形叶 羽状深裂 掌状三裂",
        "叶片是什么形状的？比如心形、扇形、卵形或羽状深裂。",
    ),
    ("锯齿 全缘", "叶片边缘有锯齿，还是光滑的？"),
    ("方茎 圆茎", "从外观看，茎是四棱的还是圆的？"),
    ("白花 黄花 紫花", "如果开花了，花是白色、黄色、紫色还是其他颜色？"),
    ("叶脉分叉", "叶脉有没有明显分叉？"),
    ("长叶柄", "叶柄长吗？"),
    ("穗状花序 花成对", "小花像麦穗一样排列，还是两朵一组？"),
    ("藤本 乔木", "它是缠绕生长的藤本、乔木，还是低矮的草本？"),
]
DRY_QUESTIONS = [
    ("圆柱形 纺锤形 圆片", "整体像圆柱、纺锤，还是已经切成圆片？"),
    ("纵皱纹 横纹", "表面有纵向皱纹、横纹，还是比较平滑？"),
    ("红棕色 灰棕色 黄棕色", "外皮偏红棕色、灰棕色还是黄棕色？"),
    ("黄白色 放射状 纤维性 粉性", "如果已有断面，能看到放射状纹理、纤维或粉性吗？"),
    ("须根", "外侧还带有细小的须根吗？"),
    ("皮孔", "表面能看到小点或短线状的皮孔吗？"),
    ("中空", "从现有切面能看出中心是否中空吗？"),
]


def guidance(state, profiles):
    """Prefer traits that distinguish candidates without treating missing data as absence."""
    known = set(state["yes"] + state["no"])
    options = []
    for group, prompt in DRY_QUESTIONS if state["dry"] else PLANT_QUESTIONS:
        keys = set(group.split())
        if keys & known or group in state["skipped"]:
            continue
        signatures = {frozenset(keys & traits) for traits in profiles}
        documented = len(signatures - {frozenset()})
        options.append(((documented, len(signatures)), group, prompt))
    options.sort(key=lambda item: item[0], reverse=True)
    state["asked"] = [group for _, group, _ in options[:2]]
    if not options:
        return "可用的文字特征已经比对完了，建议上传清晰照片。"
    tip = (
        "可上传药材整体和已有切面的照片。" if state["dry"] else "可上传整株和叶片近照。"
    )
    intro = "可以先补充下面任意一点：" if len(options) > 1 else "还可以补充一点："
    return intro + "\n" + "\n".join("• " + q for _, _, q in options[:2]) + "\n" + tip


def identify(question, previous, coordinator):
    yes, no = features(question)
    if not (
        yes
        or no
        or previous
        and MORE.search(question)
        or re.search(
            r"(?:野外|看到|发现|捡到|这是什么|识别|辨认|有一[棵株种味]).{0,12}(?:植物|野草|药材|野花|树叶|叶子|中药)|(?<!为)什么(?:植物|药材)[？?。]?$",
            question,
        )
    ):
        return None
    if question.startswith(("为什么", "为何")) and not previous:
        return None
    # “我问了什么药材” style meta questions are conversation recall, not a
    # new identification request — pipeline resolves them via resolver.
    if re.search(r"(?:我|咱们).{0,6}(?:问了|问的|在问).{0,6}(?:什么|哪味|哪个)", question):
        return None
    if re.search(r"功效|主治|配伍|归经|古籍|药典|别名|炮制|花语|写诗|造句", question):
        return None
    if (
        not previous
        and not START.search(question)
        and len(yes | no) < 2
        and not re.search(r"叶子|叶片|叶缘|茎是|药材呈", question)
    ):
        return None
    if not previous and not re.search(
        r"叶|茎|花|树|植物|草|药|根|果|藤|野外|饮片", question
    ):
        return None
    skipped = []
    if previous and not re.search(
        r"另[一有]|换一|新[的株]|又看到|还有一[棵株种味]", question
    ):
        skipped = list(previous.get("skipped", []))
        if MORE.search(question) and not (yes or no):
            skipped.extend(previous.get("asked", []))
        for a, b in OPPOSITES:
            if a in yes:
                no.add(b)
            if b in yes:
                no.add(a)
        yes |= set(previous["yes"]) - no
        no |= set(previous["no"]) - yes
        dry = previous["dry"]
    else:
        dry = bool(DRY.search(question))
    state = {"yes": sorted(yes), "no": sorted(no), "dry": dry, "skipped": skipped}
    result = {
        "route": "TEXT_ID",
        "reason": "OK",
        "refused": False,
        "evidence_count": 0,
        "citations": [],
        "entry": None,
        "observations": state,
        "matches": [],
    }
    if RISK.search(question):
        result.update(refused=True, reason="MEDICAL_ADVICE", answer=WARNING)
        return result
    rows = graph_materials(coordinator) if dry else plants()
    if not rows:
        result.update(
            reason="SOURCE_UNAVAILABLE",
            refused=True,
            answer="知识图谱暂缺可用于外观比对的药材性状资料。可以上传清晰照片，或提供药材名查询相关记载。"
            + WARNING,
        )
        return result
    excluded = set(no)
    for a, b in OPPOSITES:
        if a in yes:
            excluded.add(b)
        if b in yes:
            excluded.add(a)
    ranked = []
    for name, traits, source in rows:
        overlap = yes & traits
        if traits & excluded or len(overlap) < (3 if dry else 2):
            continue
        if len(overlap) * 3 < len(yes) * 2:
            continue
        score = sum(
            2 if k in {"鱼腥味", "扇形叶", "芦碗", "羽状深裂", "白色乳汁"} else 1
            for k in overlap
        )
        ranked.append((score, name, overlap, source))
    ranked.sort(key=lambda x: -x[0])
    lines = []
    if ranked and sum(r[0] == ranked[0][0] for r in ranked) <= 3:
        for score, name, overlap, source in ranked[:3]:
            if score < ranked[0][0] - (0 if dry else 1):
                break
            matched = sorted(overlap)
            if dry:
                node, body = source
                parts = re.split(r"[，。；;]", body)
                evidence = list(
                    dict.fromkeys(
                        next(p for p in parts if PATTERNS[k].search(p))
                        for k in matched
                        if any(PATTERNS[k].search(p) for p in parts)
                    )
                )
                source = {
                    "source_type": "KG",
                    "doc_id": "kg:herb:" + (node.get("id") or name),
                    "title": node.get("source") or "中药知识图谱",
                    "section": name + "·性状",
                    "snippet": "……".join(evidence),
                }
            refs = (
                [source] if dry else [ref for attrs, ref in source if overlap & attrs]
            )
            start = len(result["citations"]) + 1
            result["citations"].extend(refs)
            result["matches"].append(name)
            missing = sorted(yes - overlap)
            detail = "匹配" + "、".join(matched)
            if missing:
                detail += "；未核实" + "、".join(missing)
            labels = "".join(f"[{i}]" for i in range(start, start + len(refs)))
            lines.append(f"{name}（{detail}）{labels}")
    result["evidence_count"] = len(result["citations"])
    if lines:
        lead = "根据当前资料，可能的候选有：\n" + "\n".join(lines)
    else:
        lead = (
            "目前能用于比对的线索是" + "、".join(sorted(yes)) + "。"
            if yes
            else "目前还缺少能区分种类的外观特征。"
        )
        if ranked:
            lead += "符合这些特征的条目较多，暂时无法缩小范围。"
        elif len(yes) < (3 if dry else 2):
            lead += "信息还不够，暂时不能给出可靠候选。"
        else:
            lead += "已收录的资料里暂时没有足够吻合的候选。"
        result["reason"] = "NEED_MORE_TRAITS"
    profiles = [
        traits
        for name, traits, _ in rows
        if not traits & excluded
        and (name in result["matches"] if lines else yes <= traits)
    ]
    result["answer"] = lead + "\n\n" + guidance(state, profiles) + "\n" + WARNING
    return result
