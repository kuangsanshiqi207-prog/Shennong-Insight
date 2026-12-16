"""全局配置：所有可变项集中在这里，全部可用环境变量覆盖（前缀 SN_）。

不要在这里放业务规则（阈值默认值可放，但判定逻辑属于 service）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from app.core.deepseek_key import resolve_key

from .models import DEEPSEEK_BASE_URL, DEEPSEEK_FLASH
from .paths import DEFAULT_LABELS_PATH, DEFAULT_MODEL_PATH, KG_DB_PATH


def _load_dotenv() -> None:
    """把仓库根目录的 .env 读入环境（已显式设置的环境变量优先）。"""
    path = Path(__file__).resolve().parents[3] / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv()


def _s(name: str, default: str) -> str:
    return os.getenv(name, default)


def _i(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _b(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


#: dev 占位密钥：≥32 字节以满足 RAG 强密钥闸门；生产环境必须用 SN_JWT_SECRET 覆盖
JWT_SECRET_PLACEHOLDER = "dev-only-change-me-dev-only-change-me"

#: 问题长度上限唯一口径：Schema / Router / Service 共同引用，禁止各处写死。
MAX_QUESTION_CHARS = 200


@dataclass(frozen=True)
class Settings:
    # 基础
    app_name: str = _s("SN_APP_NAME", "shennong")
    env: str = _s("SN_ENV", "dev")
    context_data_dir: str = _s("SN_CONTEXT_DATA_DIR", "ops/data/runtime")
    # 默认优先走大模型（course-llm）；local 保留为离线兜底（SN_RAG_MODE=local），
    # 无密钥/模型调用失败时服务层会自动降级到本地摘录，不整单失败。
    rag_mode: str = _s("SN_RAG_MODE", "course-llm")
    mock_mode: bool = _b("SN_MOCK_MODE", False)

    # 鉴权
    jwt_secret: str = _s("SN_JWT_SECRET", JWT_SECRET_PLACEHOLDER)
    jwt_ttl_guest: int = _i("SN_JWT_TTL_GUEST", 7 * 24 * 3600)
    jwt_ttl_user: int = _i("SN_JWT_TTL_USER", 7 * 24 * 3600)
    jwt_ttl_admin: int = _i("SN_JWT_TTL_ADMIN", 8 * 3600)
    login_fail_limit: int = _i("SN_LOGIN_FAIL_LIMIT", 5)
    login_lock_seconds: int = _i("SN_LOGIN_LOCK_SECONDS", 600)

    # 识别（并发模型见 服务端架构设计-FastAPI.md §3.1）
    model_path: str = _s("SN_MODEL_PATH", DEFAULT_MODEL_PATH)
    labels_path: str = _s("SN_LABELS_PATH", DEFAULT_LABELS_PATH)
    onnx_intra_threads: int = _i("SN_ONNX_INTRA_THREADS", 2)
    max_concurrency: int = _i("SN_MAX_CONCURRENCY", 2)
    queue_wait_ms: int = _i("SN_QUEUE_WAIT_MS", 150)
    infer_timeout_s: float = _f("SN_INFER_TIMEOUT_S", 5.0)
    confidence_threshold: float = _f("SN_CONFIDENCE_THRESHOLD", 0.55)
    top_k_default: int = _i("SN_TOP_K_DEFAULT", 3)

    # 上下文
    context_ttl_seconds: int = _i("SN_CONTEXT_TTL", 30 * 60)

    # 存储与外部系统
    redis_url: str = _s("SN_REDIS_URL", "")
    database_url: str = _s("SN_DATABASE_URL", "")
    neo4j_uri: str = _s("SN_NEO4J_URI", "")
    oss_endpoint: str = _s("SN_OSS_ENDPOINT", "")
    oss_bucket: str = _s("SN_OSS_BUCKET", "")

    # 外部模型
    llm_api_base: str = _s("SN_LLM_API_BASE", DEEPSEEK_BASE_URL)
    llm_api_key: str = field(default=resolve_key(llm_api_base), repr=False)
    llm_model: str = _s("SN_LLM_MODEL", DEEPSEEK_FLASH if llm_api_base == DEEPSEEK_BASE_URL else "")
    llm_timeout_s: float = _f("SN_LLM_TIMEOUT_S", 20.0)
    # RAG 超时/召回预算：服务层总超时默认 = 检索预算 + LLM 预算 + 5s 缓冲
    rag_retrieval_timeout_s: float = _f("SN_RAG_RETRIEVAL_TIMEOUT_S", 4.0)
    rag_top_k: int = _i("SN_RAG_TOP_K", 15)
    rag_timeout_s: float = _f("SN_RAG_TIMEOUT_S", 0.0)  # 0 = 按检索+生成自动推导

    # 识别兜底：ONNX 拒识时用视觉大模型看图（复用 llm_api_base / llm_api_key / llm_model）
    vlm_fallback_enabled: bool = _b("SN_VLM_FALLBACK", True)
    vlm_confidence: float = _f("SN_VLM_CONFIDENCE", 0.80)  # LLM 无真实概率，用名义值

    # 知识图谱（三元库 SQLite 接入）
    kg_db_path: str = _s("SN_KG_DB", str(KG_DB_PATH))
    kg_timeout_s: float = _f("SN_KG_TIMEOUT", 15.0)

    # 本地 BGE 向量模型
    bge_dir: str = _s("SN_BGE_DIR", "")
    bge_download: bool = _b("SN_BGE_DOWNLOAD", True)
    bge_threads: int = _i("SN_BGE_THREADS", 5)
    bge_strict: bool = _b("SN_BGE_STRICT", False)

    # 账号安全
    pbkdf2_iterations: int = _i("SN_PBKDF2_ITERATIONS", 120_000)

    # 联网补充 / 诊断
    web_daily_limit: int = _i("SN_WEB_DAILY_LIMIT", 0)
    qa_trace: bool = _b("SN_QA_TRACE", False)


settings = Settings()
