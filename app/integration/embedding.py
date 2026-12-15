"""Local BGE inference. Model lookup: SN_BGE_DIR > ./models/bge-base-zh-v1.5 > HF cache > optional download.
No hard-coded machine paths; when unavailable callers degrade to BM25.
"""
import hashlib
import os
from pathlib import Path

import numpy as np

from app.core.config import settings
from app.core.config.models import (
    BGE_DIM,
    BGE_MODEL_ID,
    BGE_QUERY_PREFIX,
    BGE_REQUIRED_FILES,
)
from app.core.config.paths import BGE_MODEL_DIR

MODEL = BGE_MODEL_ID
DIM = BGE_DIM
PREFIX = BGE_QUERY_PREFIX
_REQUIRED = BGE_REQUIRED_FILES


def _candidates() -> list[Path]:
    env_dir = settings.bge_dir.strip()
    if env_dir:
        # Explicit setting wins exclusively (no silent fallback to other machines' paths).
        return [Path(env_dir)]
    dirs: list[Path] = []
    dirs.append(BGE_MODEL_DIR)
    hf_home = Path(os.getenv("HF_HOME", "")).expanduser() if os.getenv("HF_HOME") else Path.home() / ".cache" / "huggingface"
    dirs.append(hf_home / "hub" / "models--BAAI--bge-base-zh-v1.5" / "snapshots")
    return dirs


def _complete(path: Path) -> bool:
    return path.is_dir() and (path / "pytorch_model.bin").is_file() and all((path / n).exists() for n in _REQUIRED)


def _resolve_snapshot(base: Path) -> Path | None:
    if _complete(base):
        return base
    if base.is_dir():
        for child in sorted(base.iterdir()):
            if _complete(child):
                return child
    return None


def model_available() -> bool:
    return any(_resolve_snapshot(d) is not None for d in _candidates())


def _download() -> Path | None:
    """Best-effort download into ./models/bge-base-zh-v1.5 (first run only)."""
    if not settings.bge_download:
        return None
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        return None
    target = BGE_MODEL_DIR
    try:
        downloaded = snapshot_download(MODEL, local_dir=str(target))
    except Exception:
        return None
    resolved = _resolve_snapshot(Path(downloaded))
    return resolved or (_resolve_snapshot(target) if _complete(target) else None)


def model_dir() -> Path:
    for cand in _candidates():
        resolved = _resolve_snapshot(cand)
        if resolved is not None:
            return resolved
    downloaded = _download()
    if downloaded is not None:
        return downloaded
    # Fall back to preferred location; BGE() will raise a clear error and caller degrades.
    env_dir = settings.bge_dir.strip()
    return Path(env_dir) if env_dir else BGE_MODEL_DIR


class BGE:
    def __init__(self):
        import torch
        from transformers import AutoModel, AutoTokenizer

        path = model_dir()
        if not _complete(path):
            raise FileNotFoundError(
                f"BGE model not found at {path}. Place BAAI/bge-base-zh-v1.5 there, "
                "set SN_BGE_DIR, or set SN_BGE_DOWNLOAD=1 to auto-download."
            )
        self.digest = hashlib.sha256()
        for name in _REQUIRED:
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
