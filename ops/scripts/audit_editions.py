"""Triage the seven local editions. No license changes or edits to the index."""
import csv
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data"
CLEAN = ROOT / "cleaned"
OUT = CLEAN / "edition_review"
# These IDs refer to the checked local editions, not to other editions of the books.
FRONT = {1: 3, 2: 2, 4: 2, 5: 3, 6: 3}


def classify(row):
    book, idx = row["doc_id"][1:].split("-")
    n = int(book)
    text = row["text"]
    if n == 7:
        if row["entry_name"] == "序言" or row["section"] == "附录":
            return "review", "重订者序言或附录", "序言及末篇署名"
        return "review", "重订本混入续作", "参见 C007-0001，暂无法逐段区分"
    if int(idx) <= FRONT.get(n, 0):
        return "context", "序跋、奏敕或总论", "另存供考证，不推定为现代作品"
    if n == 4 and "公元" in text:
        return "review", "疑似后加纪年", "公元424～452年"
    if n == 2 and ("页" in text or re.search("《(?:新修|政和)》[一二三四五六七八九〇十百]+$", text)):
        return "review", "页码或残缺引注", "需对照底本分离引注"
    if n == 3 and ("〔" in text or row["entry_name"] == "附余"):
        return "review", "辑录来源标记", "核对〔证〕等符号所指版本"
    if n == 6 and row["entry_name"].startswith("附录"):
        return "context", "原书附录候选", "非现代附录判定"
    return "candidate", "本轮未命中特定标记", "尚未逐段核实，非授权结论"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "sources.csv").open(encoding="utf-8-sig") as src:
        sources = list(csv.DictReader(src))
    entries = {}
    with (CLEAN / "entries.jsonl").open(encoding="utf8") as f:
        for line in f:
            row = json.loads(line)
            entries[row["doc_id"]] = row
    buckets = {"candidate": [], "review": [], "context": []}
    counts = Counter()
    seen = set()
    with (ROOT / "chunks/retrieval_candidates.jsonl").open(encoding="utf8") as f:
        for line in f:
            hit = json.loads(line)
            doc = hit["doc_id"]
            row = entries[doc]
            if (hit["chunk_id"] in seen or hit["license"] != row["license"]
                    or row["text"][hit["start"]:hit["end"]] != hit["text"]):
                raise ValueError(hit["chunk_id"])
            seen.add(hit["chunk_id"])
            counts[doc] += 1
            buckets[classify(row)[0]].append(line)
    for key, lines in buckets.items():
        (OUT / (key + ".jsonl")).write_text("".join(lines), encoding="utf8")
    names = {"candidate": "正文候选", "review": "优先复核", "context": "序跋附录等"}
    stats = Counter()
    with (OUT / "chapters.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["书名","篇章ID","卷","节","篇名","现有候选片数","分类","依据","核查说明","来源文件","授权"])
        for doc, r in entries.items():
            key, reason, detail = classify(r)
            stats[r["title"], key] += counts[doc]
            w.writerow([r["title"],doc,r["volume"],r["section"],r["entry_name"],counts[doc],
                        names[key],reason,detail,r["source_file"],r["license"]])
    with (OUT / "books.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["书名",*names.values(),"授权","下载地址","底本或电子版","SHA256"])
        for r in sources:
            values = [stats[r["title"], key] for key in names]
            print(r["title"], *values)
            w.writerow([r["title"],*values,r["license"],r["source_url"],r["edition"],r["sha256"]])
    print(len(entries), len(seen), {k: len(v) for k,v in buckets.items()})


if __name__ == "__main__":
    main()
