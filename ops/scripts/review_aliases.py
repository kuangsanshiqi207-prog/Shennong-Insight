"""Export local candidate evidence for review; never promote automatically."""

import csv
from collections import defaultdict
from pathlib import Path

from app.services.rag.understanding.aliases import AliasIndex, candidates
from app.services.vector.index import load_rows


def main():
    rows = load_rows()
    index = AliasIndex(rows)
    hits = defaultdict(set)
    records = []
    for row in rows:
        entry = row["entry_name"]
        for name, quote in dict(candidates(row)).items():
            if name == entry:
                continue
            hits[name].add(entry)
            checked = any(
                r["chunk_id"] == row["chunk_id"] and name in names
                for r, names, _ in index.forward.get(entry, ())
            )
            records.append(
                (
                    entry,
                    name,
                    row["title"],
                    row["chunk_id"],
                    quote,
                    "已核对文本" if checked else "待核",
                )
            )
    path = Path("ops/data/cleaned/alias_review.csv")
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            ["篇名", "候选别名", "书名", "切片", "原文标记", "状态", "关联篇名数"]
        )
        for record in records:
            writer.writerow([*record, len(hits[record[1]])])
    print(
        path,
        len(records),
        len(hits),
        sum(len(entries) > 1 for entries in hits.values()),
    )


if __name__ == "__main__":
    main()
