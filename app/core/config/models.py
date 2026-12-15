"""外部模型标识与参数：BGE 向量模型、DeepSeek 大模型、联网检索模型。

只放「模型名 / 维度 / 查询前缀」这类标识，不放开销预算（那些在 rag.py / recognition.py）。
"""
from __future__ import annotations

# ---- BGE 本地向量模型 ----
BGE_MODEL_ID = "BAAI/bge-base-zh-v1.5"
BGE_DIM = 768
BGE_QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："
BGE_REQUIRED_FILES = (
    "config.json",
    "pytorch_model.bin",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
)

# ---- DeepSeek 大模型 ----
#: 联网补充依赖该模型的能力；SN_LLM_MODEL 的默认值（官方 Base 时）
DEEPSEEK_FLASH = "deepseek-flash"
