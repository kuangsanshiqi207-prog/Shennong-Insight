"""Run python -m ops.scripts.build_vectors from the repository root."""
import json
import os
import time

import numpy as np
import torch

from app.integration.embedding import BGE, DIM
from app.services.vector.index import INDEX, load_rows, signature, document


def build():
    torch.set_num_threads(int(os.getenv("SN_BGE_THREADS", "5")))
    model = BGE()
    rows = load_rows()
    key = signature(model, rows)
    INDEX.mkdir(exist_ok=True, parents=True)
    checkpoint = INDEX / (key["sha256"] + ".partial.npy")
    if checkpoint.exists():
        matrix = np.load(checkpoint, mmap_mode="r+")
    else:
        matrix = np.lib.format.open_memmap(checkpoint, mode="w+", dtype="float32",
                                           shape=(len(rows), DIM))
        matrix[:] = 0
    texts = [document(r) for r in rows]
    pending = [i for i in range(len(rows)) if not np.isclose(np.linalg.norm(matrix[i]), 1)]
    pending.sort(key=lambda i: len(texts[i]))
    start = time.monotonic()
    for offset in range(0, len(pending), 16):
        batch = pending[offset:offset + 16]
        matrix[batch] = model.encode([texts[i] for i in batch])
        if offset % 320 == 0:
            matrix.flush()
            print(offset + len(batch), "/", len(pending), round(time.monotonic()-start,1), flush=True)
    if not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-5):
        raise ValueError("Unnormalized embeddings")
    matrix.flush()
    del matrix
    checkpoint.replace(INDEX / (key["sha256"] + ".npy"))
    temp = INDEX / "manifest.tmp"
    temp.write_text(json.dumps(key, indent=2), encoding="utf8")
    temp.replace(INDEX / "manifest.json")
    print("Built", len(rows), DIM)


if __name__ == "__main__":
    build()
