"""数据库会话装配：async engine + session 工厂 + get_session 依赖。

FastAPI 本身不管数据库，这几行就是把 SQLAlchemy 接进 FastAPI 的胶水：
- `engine` = 连接池（对应苍穹外卖里 application.yml 配的 datasource）
- `session` = 一次「跟数据库的对话」（对应 MyBatis 的 SqlSession）

engine 惰性创建：mock 模式（SN_DATABASE_URL 为空）不会真连库，
只有真实现真正要访问 PG 时才会 build。
"""
from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _build() -> async_sessionmaker[AsyncSession]:
    """惰性创建 engine 与 session 工厂（首次要访问数据库时才执行）。"""
    global _engine, _session_factory
    if _session_factory is None:
        if not settings.database_url:
            raise RuntimeError("SN_DATABASE_URL 未配置，无法访问 PostgreSQL")
        _engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _session_factory


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """每个请求一个 session：请求正常结束自动 commit，出错则 rollback 并关闭。

    用法：在路由或服务里 `session: AsyncSession = Depends(get_session)`。
    """
    factory = _build()
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except BaseException:
            await session.rollback()
            raise
