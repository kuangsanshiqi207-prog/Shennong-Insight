"""Parse local classic texts. All offsets count decoded characters including CR/LF."""
import csv
import hashlib
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
RAW = DATA / "raw/classics"
CLEAN = DATA / "cleaned"
PARSED = CLEAN / "entries_raw.jsonl"
ENTRIES = CLEAN / "entries.jsonl"
CHUNKS = DATA / "chunks/corpus_chunk.jsonl"
SOURCES = DATA / "sources.csv"
ENTRY = re.compile(r"<目录>([^\r\n]*)\s*<篇名>([^\r\n]*)\s*内容：(.*?)(?=<目录>|\Z)", re.DOTALL)


def read(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line)


def write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    count = 0
    with tmp.open("w", encoding="utf8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    if not count:
        raise ValueError(f"Empty output: {path}")
    tmp.replace(path)
    print(path.name, count)


def sources():
    with SOURCES.open(encoding="utf-8-sig", newline="") as f:
        for item in csv.DictReader(f):
            raw = (RAW / item["source_file"]).read_bytes()
            if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                raise ValueError("Source changed: " + item["source_file"])
            yield item, raw.decode(item["encoding"])


def parse():
    for meta, text in sources():
        title = meta["title"]
        parts = list(ENTRY.finditer(text))
        if not (text.startswith("<篇名>" + title) and parts and
                len(parts) == text.count("<目录>") == text.count("<篇名>") - 1):
            raise ValueError(f"Unparsed headings in {title}")
        for num, m in enumerate(parts, 1):
            path, name, body = m.groups()
            volume, _, section = path.strip().partition("\\")
            yield {"doc_id": f"C{meta['book_id']}-{num:04d}", "title": title,
                       "source_file": meta["source_file"], "source_type": "classic",
                       "source": meta["source_file"], "license": meta["license"],
                       "volume": volume, "section": section, "entry_name": name.strip(),
                       "plant_id": None, "herb_id": None, "raw_start": m.start(3),
                       "raw_end": m.end(3), "text": body}


if __name__ == "__main__":
    write(PARSED, parse())
