"""Check the local web QA endpoint against the bundled knowledge graph."""

import httpx

from app.services.kg.service import SnapshotKGService
from app.services.rag.understanding.fields import FIELDS


def main():
    kg = SnapshotKGService()._repo
    herb = next(h for h in kg.kg["nodes"]["herb"] if h["name"] == "甘草")
    card = kg._herb_card(herb)
    checks = 0
    with httpx.Client(
        base_url="http://127.0.0.1:8091", timeout=15, trust_env=False
    ) as client:

        def ask(q, **scope):
            response = client.post("/api/qa", json={"question": q, **scope})
            response.raise_for_status()
            return response.json()["data"]

        cases = {
            "它的性味是什么": "nature",
            "归什么经": "meridian",
            "功效有哪些": "effects",
            "它的主治是什么": "indications",
            "有什么禁忌": "contraindications",
            "配伍禁忌": "contraindications",
            "药用部位": "part",
            "来自哪种植物": "origin",
            "拉丁名": "latin_name",
            "怎么保存": "storage",
            "什么时候采收": "harvest",
            "如何炮制": "processing",
            "如何鉴别": "identification",
            "它有毒吗": "toxicity",
        }
        for q, key in cases.items():
            result = ask(q, entry="甘草")
            raw = card[key]
            value = "、".join(raw) if isinstance(raw, list) else raw
            if result["route"] != "KG" or result["refused"] or not value:
                raise RuntimeError(q)
            ref = result["citations"][0]
            if ref["doc_id"] != herb["id"] or ref["snippet"] != FIELDS[key][
                0
            ] + " · " + value.strip().rstrip("。"):
                raise RuntimeError(f"Wrong field: {q}")
            checks += 1
        for q, labels in [
            ("功效和主治", ["功效", "主治"]),
            ("性味归经", ["性味", "归经"]),
        ]:
            # 新形状: 每字段一条 citation, label 在 section 末段, snippet 为该字段原文
            cites = ask(q, entry="甘草")["citations"]
            if not {c["section"].rsplit("·", 1)[-1] for c in cites} >= set(labels):
                raise RuntimeError(q)
            checks += 1
        for name, q in [
            ("丁公藤", "归经"),
            ("一枝黄花", "禁忌"),
            ("甘草", "每天吃几克"),
            ("甘草", "能一起吃吗"),
        ]:
            result = ask(q, entry=name)
            if not result["refused"] or result["citations"]:
                raise RuntimeError(q)
            checks += 1
        formula = next(f for f in kg.kg["nodes"]["formula"] if f["name"] == "八珍丸")
        for q, valid in [
            ("功能与主治", True),
            ("注意事项", False),
            ("有哪些成分", True),
        ]:
            result = ask(q, formula_id=formula["id"])
            if (
                result["refused"] == valid
                or valid
                and result["citations"][0]["doc_id"] != formula["id"]
            ):
                raise RuntimeError(q)
            checks += 1
        print(f"PASS {checks} KG checks")


if __name__ == "__main__":
    main()
