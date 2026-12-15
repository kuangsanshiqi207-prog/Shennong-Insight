"""RAG 链路固定参数：引用配额、证据通道配额、生成 token 预算、超时、阈值。

这些是「回答质量的调参旋钮」，判定逻辑（怎么用）留在各自 service；这里只收默认值。
"""
from __future__ import annotations

# ---- 引用 / 回答配额（validation.citation）----
MAX_REFS = 14
MAX_ANSWER_CHARS = 450
MAX_PARAGRAPHS = 6
REFERENCE_QUOTE_MAX_CHARS = 200
PARAGRAPH_MAX_CHARS = 2000        # 单段解析上限（校验时截断，不整单拒答）

# ---- 证据通道配额（evidence.pool / generation.messages）----
EVIDENCE_LIMITS = {"KG": 6, "VECTOR": 5, "WEB": 3}
PROMPT_SOURCE_LIMITS = {"KG": 6, "VECTOR": 5, "WEB": 3}

# ---- 生成 token 预算 ----
GENERATE_MAX_TOKENS = 4000
GENERATE_RETRY_SOURCE_CHARS = 180   # 重试时每条证据截断长度
GENERATE_VISIBLE_CHARS = 300        # 校验时交给模型的可见原文长度
PROMPT_SOURCE_CHARS = 300           # 生成提示词里每条证据的截断长度
FUSION_MAX_TOKENS = 1300
FUSION_SOURCE_CHARS = 300
GENERAL_MAX_TOKENS = 900
INTENT_MAX_TOKENS = 96
WEB_MAX_TOKENS = 600

# ---- 子任务超时（秒）----
INTENT_TIMEOUT_S = 4.0
SEMANTIC_TIMEOUT_S = 2.0
WEB_HTTP_TIMEOUT_S = 12.0
WEB_SUPPLEMENT_BUDGET_S = 15.0
FUSION_BUDGET_S = 10.0
#: 服务层总超时推导时的缓冲（检索预算 + LLM 预算 + 此缓冲）
RAG_TIMEOUT_BUFFER_S = 5.0

# ---- 语义意图分类阈值（BGE 向量 + 保守默认）----
SEMANTIC_ACCEPT_SCORE = 0.86
SEMANTIC_ACCEPT_MARGIN = 0.025

# ---- 联网补充（web_search）----
WEB_CACHE_TTL_S = 21600              # 6 小时
WEB_DAILY_TZ_OFFSET_S = 8 * 3600     # 北京时间换算当日配额
WEB_SNIPPET_MAX_CHARS = 350
WEB_TITLE_MAX_CHARS = 120
WEB_PASSAGES_MAX = 4

# ---- 摘录 / 片段长度 ----
QUOTE_MIN_CHARS = 2
QUOTE_MAX_CHARS = 180

# ---- 检索融合（search.retrieval）----
RRF_K = 60                      # 倒数排名融合的平滑常数
RETRIEVAL_CANDIDATE_CAP = 30    # 各通道参与融合前的候选截断数
RETRIEVAL_SPECIFICITY_DIVISOR = 30.0   # 显式药名命中加权的归一化除数
RETRIEVAL_TOPIC_BONUS = 1 / 40        # 命中查询方面时的附加奖励

# ---- 对话状态（dialogue.memory）----
HISTORY_LIMIT = 8               # 会话保留的最近主题组数量
