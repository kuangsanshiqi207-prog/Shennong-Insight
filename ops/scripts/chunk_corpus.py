"""Split inside a single entry. Offsets refer to the cleaned entry, end exclusive."""
import re

from parse_classics import CHUNKS, ENTRIES, read, write

LIMIT = 500
OVERLAP = 50


def spans(text, headings):
    start = 0
    while len(text) - start > LIMIT:
        bound = min(start + LIMIT, len(text) - 100)
        # Avoid slicing a heading or leaving only a tiny final fragment.
        for i, label in headings:
            if i < bound < i + len(label):
                bound = i
        points = [i for i, _ in headings if start + 300 <= i <= bound]
        if points:
            end = max(points)
            yield start, end
            start = end
        else:
            points = [m.end() for m in re.compile(r"[。！？；]").finditer(
                text, start + 299, bound)]
            end = points[-1] if points else bound
            yield start, end
            start = end - OVERLAP
    yield start, len(text)


def chunks(row):
    text, labels = row["text"], row["headings"]
    section = "·".join(filter(None, (row["volume"], row["section"], row["entry_name"])))
    meta = {k: v for k, v in row.items() if k not in ("headings", "text", "image_count")}
    for i, (start, end) in enumerate(spans(text, labels), 1):
        active = [name for at, name in labels if at <= start][-1:]
        active.extend(name for at, name in labels if start < at < end)
        yield dict(meta, chunk_id=f"{row['doc_id']}-{i:04d}", section=section,
                   start=start, end=end, text=text[start:end], topics=active, vector=None)


if __name__ == "__main__":
    write(CHUNKS, (c for row in read(ENTRIES) for c in chunks(row)))
