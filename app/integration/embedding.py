"""Local BGE inference, no downloads or external requests."""
import hashlib
import os
from pathlib import Path

import numpy as np

MODEL = "BAAI/bge-base-zh-v1.5"
DIM = 768
PREFIX = "为这个句子生成表示以用于检索相关文章："


def model_dir():
    return Path(os.environ.get("SN_BGE_DIR", "D:/CodexData/models/bge-base-zh-v1.5"))


class BGE:
    def __init__(self):
        import torch
        from transformers import AutoModel, AutoTokenizer

        path = model_dir()
        self.digest = hashlib.sha256()
        for name in ("config.json", "pytorch_model.bin", "tokenizer.json", "tokenizer_config.json", "vocab.txt"):
            with (path / name).open("rb") as f:
                for block in iter(lambda: f.read(1048576), b""):
                    self.digest.update(block)
        self.tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
        model = AutoModel.from_pretrained(path, local_files_only=True, weights_only=True).eval()
        self.model = torch.ao.quantization.quantize_dynamic(
            model, {torch.nn.Linear}, dtype=torch.qint8, inplace=True
        )

    def encode(self, texts):
        import torch

        with torch.inference_mode():
            tokens = self.tokenizer(texts, return_tensors="pt", padding=True,
                                    truncation=True, max_length=512)
            cls = self.model(**tokens).last_hidden_state[:, 0]
            result = torch.nn.functional.normalize(cls, dim=1).numpy()
        if result.shape != (len(texts), DIM) or not np.isfinite(result).all():
            raise ValueError("Invalid BGE output")
        return result
