import hashlib
import json
from pathlib import Path

from app.integration.embedding import MODEL, DIM

DATA = Path(__file__).resolve().parents[3] / "ops/data"
INDEX = DATA / "embeddings"


def load_rows():
    path = DATA / "chunks/retrieval_candidates.jsonl"
    with path.open(encoding="utf8") as f:
        rows = [json.loads(line) for line in f]
    if not rows or len({r["chunk_id"] for r in rows}) != len(rows):
        raise ValueError("Empty corpus or duplicate chunk_id")
    return rows


def document(row):
    return row["entry_name"] + " " + row["text"]


def signature(model, rows):
    h = model.digest.copy()
    h.update(b"cls-int8-v1")
    for r in rows:
        h.update(json.dumps([r["chunk_id"], document(r)], ensure_ascii=False).encode())
    return dict(model=MODEL, dim=DIM, count=len(rows), sha256=h.hexdigest())
