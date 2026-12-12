"""账号仓库。"""
from __future__ import annotations

from sqlalchemy import select

from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def get_by_account(self, account: str) -> User | None:
        """按账号查（登录 / 注册查重用）。"""
        stmt = select(User).where(User.account == account)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
