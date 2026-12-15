"""识别链路固定参数：预处理、桩推理、接口限制、视觉大模型兜底。

判定逻辑（阈值怎么用）留在 service，这里只放默认值。
"""
from __future__ import annotations

# ---- 预处理（对齐 TCMP-300 官方 eval：Resize(短边256) → CenterCrop(224) → Normalize）----
INPUT_SIZE = 224
RESIZE_SHORT = 256
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)

# ---- ONNX 会话 ----
ONNX_INTER_OP_THREADS = 1

# ---- 桩推理（无模型时确定性伪推理）----
STUB_CLASSES = 300
STUB_DELAY_S = 0.3
STUB_LOGIT = 12.0

# ---- 识别接口输入限制（FR-IMG-01/02/06）----
MAX_IMAGES = 4
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 单图 10MB
MAX_TOTAL_BYTES = 30 * 1024 * 1024  # 单次总大小 30MB
MAX_TOP_K = 5
MAX_TEXT_LEN = 50
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MIN_SIDE = 224
MAX_LONG_EDGE = 4096

# ---- 视觉大模型兜底（ONNX 拒识时看图）----
VLM_MAX_TOKENS = 64
VLM_NAME_MAX_CHARS = 30
