"""Redis 客户端：上下文 / 登录失败 / JWT 黑名单 / 限流 / 幂等。

与 session.py 同理：Redis 也是外部系统，FastAPI 不管，这里是自己的胶水。
连接惰性建立：未配置（SN_REDIS_URL 为空）不会真连。

两个客户端：
- ``RedisClient``（async，redis.asyncio）：供事件循环里的异步路径（上下文/限流/幂等）使用；
- ``get_sync_redis``（sync，redis.Redis）：供同步路径（JWT 黑名单、登录失败计数）使用，
  这两条路径运行在线程池 / 同步依赖里，无法 await。

本文件只做「存取」，不写业务规则——阈值、窗口、锁定时长等由各 service 决定。
「未配置或连接失败时回退本地存储」的降级逻辑也在 service / security 层，不在这里。
key 模板统一在 core/constants.py 的 RedisKey 里。
"""
from __future__ import annotations

from redis import Redis as SyncRedis
from redis import asyncio as aioredis

from app.core.config import settings
from app.core.constants import RedisKey

_client: aioredis.Redis | None = None
_sync_client: SyncRedis | None = None


def _get_client() -> aioredis.Redis:
    """惰性创建异步连接（首次用到 Redis 时才执行）。"""
    global _client
    if _client is None:
        if not settings.redis_url:
            raise RuntimeError("SN_REDIS_URL 未配置，无法访问 Redis")
        _client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _client


def redis_enabled() -> bool:
    """是否配置了 Redis（SN_REDIS_URL 非空）。"""
    return bool(settings.redis_url)


def get_sync_redis() -> SyncRedis | None:
    """惰性创建同步连接，供线程池/同步依赖里的路径（黑名单、登录失败）使用。

    未配置 Redis 返回 None，调用方据此回退内存/SQLite；连接失败时由调用方捕获降级。
    """
    global _sync_client
    if not settings.redis_url:
        return None
    if _sync_client is None:
        _sync_client = SyncRedis.from_url(settings.redis_url, decode_responses=True)
    return _sync_client


class RedisClient:
    """redis-py 的薄包装，只暴露项目用到的几类 key 操作。"""

    # ---- 会话上下文（识别结果挂载，默认 TTL = settings.context_ttl_seconds）----
    async def set_context(self, context_id: str, value: str, ttl: int | None = None) -> None:
        r = _get_client()
        await r.set(RedisKey.context(context_id), value, ex=ttl or settings.context_ttl_seconds)

    async def get_context(self, context_id: str) -> str | None:
        r = _get_client()
        return await r.get(RedisKey.context(context_id))

    async def delete_context(self, context_id: str) -> None:
        r = _get_client()
        await r.delete(RedisKey.context(context_id))

    # ---- 登录失败计数（防爆破锁定）----
    async def incr_login_fail(self, account: str, window: int) -> int:
        r = _get_client()
        key = RedisKey.login_fail(account)
        count = await r.incr(key)
        if count == 1:
            await r.expire(key, window)
        return count

    async def clear_login_fail(self, account: str) -> None:
        r = _get_client()
        await r.delete(RedisKey.login_fail(account))

    # ---- JWT 黑名单（登出后吊销，ttl = 令牌剩余有效期）----
    async def blacklist_jwt(self, jti: str, ttl: int) -> None:
        r = _get_client()
        await r.set(RedisKey.jwt_blacklist(jti), "1", ex=ttl)

    async def is_jwt_blacklisted(self, jti: str) -> bool:
        r = _get_client()
        return bool(await r.exists(RedisKey.jwt_blacklist(jti)))

    # ---- 限流（固定窗口计数，是否超限由 service 用 limit 判断）----
    async def incr_rate_limit(self, scope: str, key: str, window: int) -> int:
        r = _get_client()
        k = RedisKey.rate_limit(scope, key)
        count = await r.incr(k)
        if count == 1:
            await r.expire(k, window)
        return count

    # ---- 识别幂等（同一张图重复请求只算一次）----
    async def set_recognize_idempotent(self, image_hash: str, ttl: int) -> bool:
        """SET NX：key 已存在返回 False（说明是重复请求），新写入返回 True。"""
        r = _get_client()
        key = RedisKey.RECOGNIZE_IDEMPOTENT.format(image_hash=image_hash)
        return bool(await r.set(key, "1", ex=ttl, nx=True))
