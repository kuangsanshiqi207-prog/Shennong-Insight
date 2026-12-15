"""Read-only local vector lookup. Load once per process."""
import asyncio
import json
from threading import Lock

import numpy as np

from app.core.config import settings
from app.integration.embedding import BGE, DIM, PREFIX

from .index import INDEX, load_rows, signature
from .protocol import VectorService


class LocalVectorService(VectorService):
    def __init__(self):
        import torch

        torch.set_num_threads(settings.bge_threads)
        self.rows = load_rows()
        self.encoder = BGE()
        self.lock = Lock()
        key = json.loads((INDEX / "manifest.json").read_text(encoding="utf8"))
        if key != signature(self.encoder, self.rows):
            raise ValueError("Corpus/model changed. Run python -m ops.scripts.build_vectors")
        self.matrix = np.load(INDEX / (key["sha256"] + ".npy"), mmap_mode="r")
        if self.matrix.shape != (len(self.rows), DIM) or not np.allclose(
                np.linalg.norm(self.matrix, axis=1), 1, atol=1e-5):
            raise ValueError("Invalid vector matrix")

    def scores(self, query):
        if not query.strip():
            raise ValueError("Empty query")
        with self.lock:
            q = self.encoder.encode([PREFIX + query.strip()])[0]
        return self.matrix @ q

    async def search(self, query: str, top_k: int = 5) -> list[dict]:
        if top_k < 1:
            raise ValueError("top_k must be positive")
        scores = await asyncio.to_thread(self.scores, query)
        allowed = (i for i in np.argsort(-scores, kind="stable")
                   if self.rows[i]["license"] in ("公版", "授权"))
        from itertools import islice
        return [dict(self.rows[i], score=float(scores[i])) for i in islice(allowed, top_k)]
