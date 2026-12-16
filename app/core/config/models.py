"""外部模型标识与参数：BGE 向量模型、DeepSeek 大模型、联网检索模型。

只放「模型名 / 端点 / 维度 / 查询前缀 / 模型专有 API 字段」这类标识，
不放开销预算（那些在 rag.py / recognition.py）。

换模型 / 换网关时改这个文件即可。DEEPSEEK_BASE_URL / DEEPSEEK_CRED_TARGET 的
字面量源在 app/core/deepseek_key.py（凭证模块需保持无 config 依赖，避免循环导入），
此处 re-export 以便统一从 config.models 引用。
"""
from __future__ import annotations

from app.core.deepseek_key import BASE as DEEPSEEK_BASE_URL
from app.core.deepseek_key import TARGET as DEEPSEEK_CRED_TARGET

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
#: 官方 API 端点（换模型 / 换网关时改这里）
DEEPSEEK_API_V1 = "/v1"
DEEPSEEK_CHAT_COMPLETIONS = "/chat/completions"
#: 联网补充依赖该模型的能力；SN_LLM_MODEL 的默认值（官方 Base 时）
DEEPSEEK_FLASH = "deepseek-flash"
#: 模型名中标识 DeepSeek 系列的子串（决定是否下发 thinking 开关）
DEEPSEEK_MODEL_MARKER = "deepseek"
#: 关闭推理模式的请求体（避免 reasoning tokens 耗尽 max_tokens）
DEEPSEEK_THINKING_DISABLED = {"type": "disabled"}
#: 联网检索工具类型与返回的引用标注类型
DEEPSEEK_WEB_SEARCH_TOOL = "deepseek_web_search"
DEEPSEEK_URL_CITATION = "url_citation"
