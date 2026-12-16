"""Atomic Redis Lua fixed-window rate limiter."""
import os
import time

LUA_SCRIPT = """
local key = KEYS[1]
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local window_index = math.floor(now / window)
local window_start = window_index * window
local window_end = window_start + window
local current = tonumber(redis.call('GET', key) or '0')
local allowed = 0
if current < limit then
  current = current + 1
  allowed = 1
end
local ttl_ms = math.max(1, math.floor((window_end - now) * 1000))
redis.call('SET', key, current, 'PX', ttl_ms)
return {allowed, current, math.floor(window_end)}
"""

_DEFAULT_LIMIT = 100
_DEFAULT_WINDOW = 60


class RateLimiter:
    def __init__(self, client=None, limit=None, window_seconds=None):
        self._client = client
        self._limit_override = int(limit) if limit is not None else None
        self.window_seconds = int(window_seconds if window_seconds is not None else os.getenv("RATE_LIMIT_WINDOW_SECONDS", _DEFAULT_WINDOW))

    @property
    def limit(self):
        if self._limit_override is not None:
            return self._limit_override
        return int(os.getenv("RATE_LIMIT_LIMIT", _DEFAULT_LIMIT))

    @limit.setter
    def limit(self, value):
        self._limit_override = int(value)

    def _redis(self):
        if self._client is not None:
            return self._client
        from app.main import get_redis
        return get_redis()

    def key_for(self, tenant_id, bucket="global"):
        return f"ratelimit:{tenant_id}:{bucket}:{int(time.time() // self.window_seconds)}"

    def check(self, tenant_id, bucket="global"):
        now = time.time()
        key = self.key_for(tenant_id, bucket)
        r = self._redis().eval(LUA_SCRIPT, 1, key, self.window_seconds, self.limit, now)
        allowed, current, reset = int(r[0]), int(r[1]), int(r[2])
        return {
            "allowed": bool(allowed),
            "limit": self.limit,
            "remaining": max(0, self.limit - current),
            "reset": reset,
            "retry_after": max(1, reset - int(now)),
        }
