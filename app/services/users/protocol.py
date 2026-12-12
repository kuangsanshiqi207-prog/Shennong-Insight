"""账号与历史服务接口。

规则：游客可拍照，账号是可选升级（ADR-07）；历史对游客留本地、对登录用户走服务端。
"""
from __future__ import annotations

from abc import ABC, abstractmethod


class UserService(ABC):
    @abstractmethod
    def register(self, account: str, password: str, nickname: str | None = None) -> dict:
        """注册并直接签发 token。账号重复抛 AccountExists，密码不合规抛 InvalidParam。"""

    @abstractmethod
    def login(self, account: str, password: str) -> dict:
        """账号密码登录。失败累计 5 次锁定 10 分钟（抛 LoginLocked）。"""

    @abstractmethod
    def profile(self, user_id: str) -> dict | None:
        """当前用户信息（不含 password_hash）。"""

    @abstractmethod
    def add_history(self, user_id: str, item: dict) -> None:
        """登录用户的识别/问答记录入库（游客不调用）。"""

    @abstractmethod
    def history(self, user_id: str, limit: int = 20) -> list[dict]:
        """历史列表，按时间倒序，最多 50 条。"""
