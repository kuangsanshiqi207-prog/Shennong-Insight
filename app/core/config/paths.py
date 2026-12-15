"""仓库内固定路径：模型、语料、图谱数据、提示词等文件位置集中在这里。

只放「从仓库根推导出的静态路径」，运行时可变目录（如上下文数据目录）走
settings.context_data_dir。相对路径以字符串表示（如 ONNX 模型路径），供启动时拼接。
"""
from __future__ import annotations

from pathlib import Path

#: 仓库根（app/core/config/paths.py → 上溯三级到根）
REPO_ROOT = Path(__file__).resolve().parents[3]

MODELS_DIR = REPO_ROOT / "models"
OPS_DATA_DIR = REPO_ROOT / "ops" / "data"
EMBEDDINGS_DIR = OPS_DATA_DIR / "embeddings"

KG_DATA_DIR = REPO_ROOT / "app" / "services" / "kg" / "data"
KG_DB_PATH = KG_DATA_DIR / "kg.db"

BGE_MODEL_DIR = MODELS_DIR / "bge-base-zh-v1.5"

#: 识别 ONNX 模型与类名映射（相对仓库根；可用 SN_MODEL_PATH / SN_LABELS_PATH 覆盖）
DEFAULT_MODEL_PATH = "models/resnet50_fp32.onnx"
DEFAULT_LABELS_PATH = "app/services/recognition/labels.json"

#: 药材图片对外 URL 前缀（前端 static 目录）
HERB_IMAGE_PREFIX = "/images/herbs/"
