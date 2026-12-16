"""外部模型标识与参数：BGE 向量模型、大模型、联网检索模型。

只放「模型名 / 端点 / 维度 / 查询前缀 / 模型专有 API 字段」这类标识，
不放开销预算（那些在 rag.py / recognition.py）。

大模型走 OpenAI 兼容协议（DeepSeek / 通义 / GLM / Moonshot 通用），换供应商时
只改「当前供应商」一组的 value 即可，代码与命名不出现供应商字样。LLM_BASE_URL /
LLM_CRED_TARGET 的字面量源在 app/core/deepseek_key.py（凭证模块需保持无 config
依赖，避免循环导入），此处 re-export 以便统一从 config.models 引用。
"""
from __future__ import annotations

from app.core.deepseek_key import BASE as LLM_BASE_URL
from app.core.deepseek_key import TARGET as LLM_CRED_TARGET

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

# ---- 大模型：OpenAI 兼容协议（跨供应商不变） ----
LLM_API_V1 = "/v1"
LLM_CHAT_COMPLETIONS = "/chat/completions"

# ---- 大模型：当前供应商（换模型 / 换网关时改这里的 value） ----
#: 模型名；联网补充依赖该模型的能力，也是 SN_LLM_MODEL 的默认值（官方 Base 时）
LLM_MODEL_FLASH = "deepseek-flash"
#: 模型名中标识当前供应商系列的子串（决定是否下发 thinking 开关）
LLM_MODEL_MARKER = "deepseek"
#: 关闭推理模式的请求体（避免 reasoning tokens 耗尽 max_tokens）
LLM_THINKING_DISABLED = {"type": "disabled"}
#: 联网检索工具类型与返回的引用标注类型
WEB_SEARCH_TOOL = "deepseek_web_search"
WEB_CITATION_TYPE = "url_citation"
