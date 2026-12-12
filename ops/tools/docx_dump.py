# -*- coding: utf-8 -*-
"""把 docx 按文档顺序导出为可读文本（段落 + 表格）。"""
import sys
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def iter_block_items(doc):
    body = doc.element.body
    for child in body.iterchildren():
        if child.tag == NS + "p":
            yield Paragraph(child, doc)
        elif child.tag == NS + "tbl":
            yield Table(child, doc)


def main(src: str, dst: str) -> None:
    doc = Document(src)
    out = []
    ti = 0
    for block in iter_block_items(doc):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style = (block.style.name or "").lower()
            if style.startswith("heading"):
                lvl = "".join(ch for ch in style if ch.isdigit()) or "1"
                out.append(f"{'#' * min(int(lvl) + 1, 6)} {text}")
            elif "title" in style:
                out.append(f"# {text}")
            else:
                out.append(text)
        else:
            ti += 1
            out.append(f"\n[表格 {ti}]")
            for row in block.rows:
                cells = []
                seen = set()
                for c in row.cells:
                    if id(c._tc) in seen:
                        continue
                    seen.add(id(c._tc))
                    cells.append(" ".join(c.text.split()))
                out.append("| " + " | ".join(cells) + " |")
            out.append("")
    Path(dst).write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {dst}: {len(out)} blocks")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
