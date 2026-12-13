"""Per-user DeepSeek credentials. Never use the saved key with a custom endpoint."""

import os
from getpass import getpass

TARGET = "Shennong-Insight/DeepSeek"
BASE = "https://api.deepseek.com"


def stored_key():
    if os.name != "nt":
        return ""
    try:
        import pywintypes
        import win32cred
    except ImportError:
        return ""
    try:
        blob = win32cred.CredRead(TARGET, win32cred.CRED_TYPE_GENERIC)["CredentialBlob"]
    except pywintypes.error as exc:
        if exc.winerror in (1168, 1312):
            return ""
        raise
    return blob.decode("utf-16-le") if isinstance(blob, bytes) else blob


def resolve_key(base=BASE):
    override = os.getenv("SN_LLM_API_KEY", "").strip()
    if override or base.rstrip("/") not in (BASE, BASE + "/v1"):
        return override
    return os.getenv("DEEPSEEK_API_KEY", "").strip() or stored_key()


def require_key():
    key = resolve_key()
    if not key and os.isatty(0):
        key = getpass("DeepSeek API Key: ").strip()
    if not key:
        raise SystemExit("请先运行 python -m ops.scripts.deepseek_key set")
    return key
