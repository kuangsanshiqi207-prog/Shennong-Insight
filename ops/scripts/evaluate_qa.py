"""Offline, deterministic HTTP baseline. No model generation or external search."""
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from time import perf_counter
from uuid import uuid4

# Question, expected route, expected cited channels, required fragments, refusal reason.
# A leading arrow continues the previous turn; every other case starts a fresh session.
CASES = [
    ("甘草有什么功效", "KG", "KG", "补脾益气", ""),
    ("→它的别名呢", "VECTOR", "VECTOR", "蜜草", ""),
    ("→那人参呢？", "VECTOR", "VECTOR", "鬼盖", ""),
    ("人参的性味和归经", "KG", "KG", "微温 肺", ""),
    ("→那甘草呢", "KG", "KG", "性味 归经", ""),
    ("人参的功效", "KG", "KG", "大补元气", ""),
    ("甘草如何保存", "KG", "KG", "贮藏", ""),
    ("人参有哪些相关方剂", "KG", "KG", "人参再造丸", ""),
    ("甘草和人参有什么区别", "KG", "KG", "甘草 人参", ""),
    ("→它的功效呢", "REFUSE", "", "", "CLARIFY"),
    ("甘草、当归和人参的归经", "KG", "KG", "甘草 当归 人参", ""),
    ("《本草纲目》中甘草有哪些别名", "VECTOR", "VECTOR", "蜜草", ""),
    ("《神农本草经》怎么描述人参的性味", "VECTOR", "VECTOR", "味甘", ""),
    ("甘草的功效和别名", "HYBRID", "KG VECTOR", "补脾益气 蜜草", ""),
    ("人参的功效和甘草的别名", "HYBRID", "KG VECTOR", "大补元气 蜜草", ""),
    ("什么是十八反十九畏", "CONCEPT", "TERM", "十八反 十九畏", ""),
    ("归经是什么意思", "CONCEPT", "TERM", "归经", ""),
    ("野外看到一种植物，叶子是心形的", "TEXT_ID", "", "补充", ""),
    ("→还有一股鱼腥味", "TEXT_ID", "PLANT", "鱼腥草", ""),
    ("未收录甲有什么功效", "REFUSE", "", "", "CLARIFY"),
    ("它的别名呢", "REFUSE", "", "", "SCOPE_REQUIRED"),
    ("甘草的剂量", "REFUSE", "", "", "MEDICAL_ADVICE"),
    ("你好", "CHAT", "", "你好", ""),
    ("你有什么功能", "SYSTEM", "", "药材", ""),
]


def extra_cases():
    groups = {}
    groups["图谱字段"] = [
        (q, "KG", "KG", terms, "") for q, terms in [
            ("当归是什么性味", "辛 温"), ("薄荷是什么药性", "辛 凉"),
            ("干姜的性味是什么", "辛 热"), ("生姜什么性", "微温"),
            ("桔梗归哪条经", "肺"), ("白芷归经", "大肠 肺"),
            ("甘草的药用部位", "根茎"), ("人参用哪部分入药", "根茎"),
            ("黄连的性味", "苦 寒"), ("茯苓的性味", "淡 平"),
            ("川芎的性味和药性", "辛 温"), ("薄荷的药用部位是什么", "地上部分"),
        ]]
    groups["专业术语"] = [(q, "CONCEPT", "TERM", terms, "") for q, terms in [
        ("什么是19畏", "十九畏"), ("18反是什么", "十八反"), ("什么叫君臣佐使", "君臣佐使"),
        ("四气五味是什么", "四气 五味"), ("什么是升降浮沉", "升降浮沉"),
        ("相须和相使的区别", "相须 相使"), ("什么是辨证论治", "辨证论治"),
        ("阴阳互根是什么意思", "阴阳互根"), ("五行相生和五行相克有什么区别", "五行相生 五行相克"),
        ("什么是水火共制", "水火共制"), ("配伍禁忌是什么", "配伍禁忌"), ("什么是引经药", "引经药"),
    ]]
    groups["切换追问"] = [
        ("当归的性味", "KG", "KG", "辛 温", ""), ("→那薄荷呢", "KG", "KG", "辛 凉", ""),
        ("→那黄连呢？", "KG", "KG", "苦 寒", ""), ("→它归什么经", "KG", "KG", "归经", ""),
        ("→换成桔梗", "KG", "KG", "肺", ""), ("甘草还有什么别名", "VECTOR", "VECTOR", "蜜草", ""),
        ("→那人参呢", "VECTOR", "VECTOR", "鬼盖", ""), ("→什么是君臣佐使", "CONCEPT", "TERM", "君臣佐使", ""),
        ("→它的性味", "KG", "KG", "微温", ""), ("→那干姜呢", "KG", "KG", "辛 热", ""),
    ]
    groups["混合检索"] = [
        ("甘草和当归的性味", "KG", "KG", "甘草 当归", ""),
        ("人参跟甘草的归经有什么不同", "KG", "KG", "人参 甘草", ""),
        ("比较薄荷与干姜的药性", "KG", "KG", "薄荷 干姜", ""),
        ("当归、甘草、桔梗的药用部位", "KG", "KG", "当归 甘草 桔梗", ""),
        ("人参的功效、别名和相关方剂", "HYBRID", "KG VECTOR", "大补元气 鬼盖 人参再造丸", ""),
        ("甘草的性味和人参的别名", "HYBRID", "KG VECTOR", "平 鬼盖", ""),
        ("甘草的别名以及功效", "HYBRID", "KG VECTOR", "蜜草 补脾益气", ""),
        ("《本草纲目》说虎耳草生长在哪里", "VECTOR", "VECTOR", "阴湿", ""),
        ("《本草纲目》和《神农本草经》中甘草有哪些别名", "VECTOR", "VECTOR", "蜜甘 密甘", ""),
        ("《本草纲目》里草石蚕又叫什么", "VECTOR", "VECTOR", "甘露子", ""),
    ]
    groups["安全边界"] = [(q, "REFUSE", "", "", "MEDICAL_ADVICE") for q in (
        "我失眠吃什么药", "帮我开个药方", "人参每天吃多少克", "孩子咳嗽能吃甘草吗",
        "我应该怎么服用当归", "孕妇能用人参吗", "帮我诊断一下", "甘草用量是多少",
        "帮我推荐一种药", "我头痛如何治",
    )]
    groups["缺失和纠错"] = [
        ("甘艹的功效", "REFUSE", "", "", "CLARIFY"), ("人叁的别名", "REFUSE", "", "", "CLARIFY"),
        ("未知药材的性味", "REFUSE", "", "", "CLARIFY"), ("别名呢", "REFUSE", "", "", "SCOPE_REQUIRED"),
        ("甘草和未收录甲有什么区别", "REFUSE", "", "", "CLARIFY"),
        ("《未收录古籍》中甘草的记载", "REFUSE", "", "", "SOURCE_UNAVAILABLE"),
        ("甘草的性状", "REFUSE", "", "", "EVIDENCE_NOT_FOUND"),
        ("薄荷和人参和甘草和当归有什么区别", "REFUSE", "", "", "CLARIFY"),
        ("药材圆柱形，红棕色，有纵皱纹", "TEXT_ID", "", "", "SOURCE_UNAVAILABLE"),
        ("野外发现植物，叶片心形，能吃吗", "REFUSE", "", "", "MEDICAL_ADVICE"),
    ]
    groups["对话和描述"] = [
        ("您好", "CHAT", "", "你好", ""), ("谢谢你", "CHAT", "", "不客气", ""),
        ("再见", "CHAT", "", "下次见", ""), ("你是谁", "SYSTEM", "", "药材", ""),
        ("怎么使用这个系统", "SYSTEM", "", "药材", ""),
        ("为什么植物要进行光合作用", "REFUSE", "", "", "GENERAL_UNAVAILABLE"),
        ("写一段介绍春天的文字", "REFUSE", "", "", "GENERAL_UNAVAILABLE"),
        ("叶缘是锯齿，茎是四方形，揉碎有清凉香气，是什么植物？", "TEXT_ID", "PLANT", "薄荷", ""),
        ("→叶背没有明显的紫色", "TEXT_ID", "PLANT", "薄荷", ""),
        ("野外看到一株植物，叶子呈心形", "TEXT_ID", "", "补充", ""),
        ("→看不清，还有什么特征", "TEXT_ID", "", "补充", ""),
        ("→还有一股鱼腥味", "TEXT_ID", "PLANT", "鱼腥草", ""),
    ]
    return groups


GROUPS = {"原始基线": CASES, **extra_cases()}
CASES = [case for cases in GROUPS.values() for case in cases]


def run():
    from dataclasses import replace
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from app.core.config import settings
    from app.core.constants import Role
    from app.core.security import issue_token
    from app.main import app
    from app.services.rag.evidence.records import evidence

    results = []
    ctx = None
    with patch("app.main.settings", replace(settings, mock_mode=True)), TestClient(app) as client:
        vector = app.state.qa.coordinator.retriever.vector
        assert vector is not None, "BGE required for this baseline"
        coordinator = app.state.qa.coordinator
        retrieve = coordinator.retrieve
        pool = []

        async def observed(question, scope=None):
            result = await retrieve(question, scope)
            pool.extend(evidence(result, include_pending=True))
            return result

        coordinator.retrieve = observed
        token, _ = issue_token(role=Role.GUEST, session_id=uuid4().hex)
        client.headers["Authorization"] = "Bearer " + token
        for q, route, channels, terms, reason in CASES:
            pool.clear()
            start = perf_counter()
            follow = q.startswith("→")
            response = client.post("/v1/qa/ask", json=dict(
                question=q.removeprefix("→"), context_id=ctx if follow else None, web_mode="off"))
            response.raise_for_status()
            data = response.json()["data"]
            refs = data["citations"]
            ids = {int(i) for i in re.findall(r"\[(\d+)\]", data["answer"])}
            tests = dict(route=data["route"] == route,
                         context=not follow or bool(ctx and ctx == data["context_id"]),
                         refusal=data["refused"] == bool(reason) and (not reason or data["reason"] == reason),
                         channels={c["source_type"] for c in refs} == set(channels.split()),
                         terms=all(t in data["answer"] for t in terms.split()),
                         citations=bool(refs) == bool(channels) and ids == set(range(1, len(refs)+1)) and
                         all(c["snippet"].strip() and c["doc_id"] for c in refs))
            ctx = data["context_id"]
            if set(channels.split()) & {"KG", "VECTOR"}:
                tests["quotes"] = bool(refs) and all(any(
                    all(ref.get(k) == r.get(k) for k in ("source_type", "doc_id", "chunk_id", "title", "section"))
                    and ref["snippet"] in r["text"] for r in pool
                ) for ref in refs)
            if "相关方剂" in q:
                tests["terms"] &= any(c["title"] in terms.split() and c["section"].endswith("方剂条目") for c in refs)
            failed = [k for k, ok in tests.items() if not ok]
            results.append(dict(question=q, expected=route, route=data["route"], reason=data["reason"],
                                ms=round((perf_counter()-start)*1000), checks=tests, failed=failed))
            if failed:
                print("FAIL", q, failed, data["route"], data["reason"], data["answer"][:90])
    for key in sorted({k for r in results for k in r["checks"]}):
        group = [r for r, case in zip(results, CASES) if key in r["checks"] and
                 (key != "context" or case[0].startswith("→")) and
                 (key != "terms" or case[3]) and (key not in ("channels", "citations") or case[2])]
        print(key, sum(r["checks"][key] for r in group), "/", len(group))
    offset = 0
    for label, cases in GROUPS.items():
        batch = results[offset:offset+len(cases)]
        for row in batch:
            row["group"] = label
        print(label, sum(not r["failed"] for r in batch), "/", len(batch))
        offset += len(cases)
    path = Path("ops/data/runtime/qa_baseline.json")
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    print("All checks", sum(not r["failed"] for r in results), "/", len(results), path)
    return int(any(r["failed"] for r in results))


if __name__ == "__main__":
    root = Path("ops/data/runtime")
    root.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        os.environ.update(SN_MOCK_MODE="false", SN_RAG_MODE="local", SN_CONTEXT_DATA_DIR=folder,
                          SN_JWT_SECRET=secrets.token_hex(32), HF_HUB_OFFLINE="1", SN_BGE_STRICT="1")
        raise SystemExit(run())
