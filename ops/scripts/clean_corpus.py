"""Keep lexical content, including image captions and uncertain internal spaces."""
import re

from parse_classics import ENTRIES, PARSED, read, write

IMAGE = re.compile(r"\\r([^\\]*?)\\p[\w-]+\.bmp\\r")
LABEL = re.compile(r"【[^】\r\n]{1,18}】|\\x([^\\\r\n]{1,16})\\x")


def normalize(text):
    text = IMAGE.sub(r"\1", text).replace("\\x", "")
    return re.sub(r"[ \t　]*[\r\n]+[ \t　]*", "", text).strip()


def clean(row):
    raw = row["text"]
    display = IMAGE.sub(r"\1", raw)
    # Map markup to exact character positions through both deletion passes.
    marks = [(m.start(), (m.group(1) or m.group()).strip()) for m in LABEL.finditer(display)]
    text = display.replace("\\x", "")
    spaces = re.compile(r"[ \t　]*[\r\n]+[ \t　]*")
    flat = spaces.sub("", text)
    trim = len(flat) - len(flat.lstrip())
    headings = []
    cursor = removed = 0
    spans = iter(spaces.finditer(text))
    gap = next(spans, None)
    for at, label in marks:
        removed += 2 * display[cursor:at].count("\\x")
        cursor = at
        if not label or len(label) > 20:
            continue
        pos = at - removed
        while gap and gap.end() <= pos:
            trim += gap.end() - gap.start()
            gap = next(spans, None)
        i = pos - trim
        if i >= 0 and flat.strip().startswith(label, i):
            headings.append([i, label])
    text = flat.strip()
    return dict(row, text=text, headings=headings, image_count=len(IMAGE.findall(raw)))


if __name__ == "__main__":
    write(ENTRIES, (clean(r) for r in read(PARSED)))
