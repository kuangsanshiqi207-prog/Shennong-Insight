"""Run directly to verify existing outputs, or pass --build to regenerate all."""
import argparse
import re
from collections import Counter
from itertools import groupby

from chunk_corpus import LIMIT, OVERLAP, chunks
from clean_corpus import clean, normalize
from parse_classics import CHUNKS, CLEAN, ENTRIES, PARSED, parse, read, sources, write


def check(ok, where):
    if not ok:
        raise ValueError(f"Validation failed: {where}")


CANDIDATES = CHUNKS.with_name("retrieval_candidates.jsonl")


def screen():
    seen = {}
    for row in read(ENTRIES):
        text = row["text"]
        key = (row["title"], row["volume"], row["section"], row["entry_name"], text)
        first = seen.setdefault(key, row["doc_id"])
        if first != row["doc_id"]:
            yield row["doc_id"], "重复篇章", first
        elif len(text) <= 40 and re.fullmatch(
                r"[（(]?见[^。]{1,32}[）)]?。?|.{0,10}文[具附见].{1,15}条下。?", text):
            yield row["doc_id"], "疑似纯转引", ""


def validate():
    originals = {m["source_file"]: s for m, s in sources()}
    groups = groupby(read(CHUNKS), key=lambda c: c["doc_id"])
    counts = {name: Counter() for name in originals}
    ids = set()
    repeated = Counter()
    limits = {"chunk_id": 20, "doc_id": 12, "title": 50, "section": 50, "source": 100, "license": 16}
    for raw, expected, row, (doc, group) in zip(
            read(PARSED), parse(), read(ENTRIES), groups, strict=True):
        name = raw["source_file"]
        stats = counts[name]
        text = row["text"]
        check(raw == expected and row == clean(raw) and doc == row["doc_id"], doc)
        check(doc not in ids and row["entry_name"] and text.strip(), doc)
        ids.add(doc)
        check(normalize(originals[name][row["raw_start"]:row["raw_end"]]) == text, doc)
        check(not re.search(r"\\[rx]|\.bmp|\ufffd|\x00", text), doc)
        check(all(text.startswith(t, i) for i, t in row["headings"]), doc)
        stats["entries"] += 1
        stats["han"] += len(re.findall(r"[㐀-䶿一-鿿]", text))
        stats["images"] += row["image_count"]
        stats["pending"] += row["license"] not in ("公版", "授权")
        repeated[text] += 1
        last = 0
        for c, target in zip(group, chunks(row), strict=True):
            uid = c["chunk_id"]
            a, b = c["start"], c["end"]
            check(c == target and uid not in ids, uid)
            ids.add(uid)
            check(all(len(c[k]) <= v for k, v in limits.items()), uid)
            check(0 <= a <= last < b <= len(text) and last - a <= OVERLAP, uid)
            check(0 < b-a <= LIMIT and text[a:b] == c["text"], uid)
            last = b
            stats["chunks"] += 1
            stats["short"] += b-a < 100
        check(last == len(text), doc)
    excluded = list(screen())
    blocked = {r[0] for r in excluded}
    accepted = (c for c in read(CHUNKS) if c["doc_id"] not in blocked)
    kept = 0
    for left, right in zip(accepted, read(CANDIDATES), strict=True):
        check(left == right, left["chunk_id"])
        kept += 1
    import csv
    with (CLEAN / "excluded.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["doc_id", "reason", "first_doc_id"])
        writer.writerows(excluded)
    lines = ["# 古籍离线语料校验", "", "| 文件 | 篇 | 正文汉字 | 切片 | 不足100字符 | 图片标记 | 授权待核篇 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    counts["合计"] = sum(counts.values(), Counter())
    for name, s in counts.items():
        lines.append(f"| {name} | {s['entries']} | {s['han']} | {s['chunks']} | "
                     f"{s['short']} | {s['images']} | {s['pending']} |")
    lines.extend(["", f"完全相同的正文重复篇次（首篇外） {sum(repeated.values())-len(repeated)}。保留各自出处。",
                  "已检查源文件哈希、篇章解析、正文回溯、切片覆盖及字段长度。正文汉字按篇计，不含重叠。",
                  "这是七书离线候选全集，尚未审核版本、授权、基原、缺字或有效收录范围，不能直接作为上线语料。"])
    lines.append(f"候选集 {kept} 片。按同书同卷同篇名同正文去重，另隔离疑似纯转引。排除详情见 excluded.csv。")
    lines.append(str(dict(Counter(x[1] for x in excluded))))
    for doc, n in Counter(x[2] for x in excluded if x[2]).most_common(5):
        lines.append(f"- {doc} 另有 {n} 个重复篇次，请核查底本。")
    report = "\n".join(lines)
    (CLEAN / "validation.md").write_text(report, encoding="utf8")
    print(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", action="store_true")
    if parser.parse_args().build:
        write(PARSED, parse())
        write(ENTRIES, (clean(r) for r in read(PARSED)))
        write(CHUNKS, (c for row in read(ENTRIES) for c in chunks(row)))
        blocked = {r[0] for r in screen()}
        write(CANDIDATES, (c for c in read(CHUNKS) if c["doc_id"] not in blocked))
    validate()
