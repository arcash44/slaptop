"""
Shared cache on AWS ElastiCache for Redis (CACHE_URL=redis://host:6379/0).

Same interface as backend/core/cache.py's MemoryBackend: get / set / add / delete / clear.
Every server copy shares it, so the Alpaca rate limit isn't spent twice, and add() lets one
copy claim a slow computation while the others wait for its result.

It also keeps the shared call budgets (reserve(), used by backend/core/budget.py): one
rolling window per budget for every copy together, so the Alpaca limit, the SEC limit and
each visitor's scan limit are counted account-wide instead of per process. One Lua script
does the whole check-and-take atomically, on Redis's clock (copies' clocks may differ).

Values are stored as JSON (the cache only holds JSON-ready values), never pickle: a pickle
read from a shared server can run code. Short socket timeouts keep a slow or unreachable
Redis from stalling requests; the backend's cache treats any error as a miss.
Needs `pip install redis` (listed in cloud/requirements.txt).
"""
from __future__ import annotations

import json
import math
from typing import Any, Sequence, Tuple

SOCKET_TIMEOUT = 0.5            # seconds per Redis command
CONNECT_TIMEOUT = 1.0           # seconds to connect
CLEAR_BATCH = 500               # keys removed per round trip in clear()

# KEYS: one sorted set per lane (members: call ids, scores: the moment reserved), then a counter
# for ids. ARGV: window seconds, longest acceptable wait, then each lane's limit.
# Finds the earliest moment at which every lane has fewer than its limit in the window before it
# (the same rule as data_stream/_ratelimit.py), records it in every lane and returns the wait.
# If the wait is longer than ARGV[2], nothing is recorded (used to refuse instead of wait).
RESERVE_SCRIPT = """
if redis.replicate_commands then redis.replicate_commands() end
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local window = tonumber(ARGV[1])
local max_wait = tonumber(ARGV[2])
local lanes = #KEYS - 1
local slot = now
for i = 1, lanes do
  redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', now - window)
  local limit = tonumber(ARGV[i + 2])
  local n = redis.call('ZCARD', KEYS[i])
  if n >= limit then
    local s = tonumber(redis.call('ZRANGE', KEYS[i], n - limit, n - limit, 'WITHSCORES')[2]) + window
    if s > slot then slot = s end
  end
end
local wait = slot - now
if wait > max_wait then return tostring(wait) end
local id = redis.call('INCR', KEYS[#KEYS])
local keep = math.ceil((wait + window) * 1000) + 1000
for i = 1, lanes do
  redis.call('ZADD', KEYS[i], slot, id)
  redis.call('PEXPIRE', KEYS[i], keep)
end
redis.call('PEXPIRE', KEYS[#KEYS], keep)
return tostring(wait)
"""


class RedisCache:
    def __init__(self, url: str, client=None):
        if client is None:
            import redis  # only needed when CACHE_URL is redis://
            client = redis.Redis.from_url(url, socket_timeout=SOCKET_TIMEOUT,
                                          socket_connect_timeout=CONNECT_TIMEOUT)
        self._r = client
        self._reserve = None            # the Lua script, registered on first use

    def get(self, key: str) -> Tuple[bool, Any]:
        raw = self._r.get(key)
        return (True, json.loads(raw)) if raw is not None else (False, None)

    def set(self, key: str, value: Any, ttl: float) -> None:
        self._r.set(key, json.dumps(value), ex=max(1, int(ttl)))

    def add(self, key: str, value: Any, ttl: float) -> bool:
        """Set only if the key is absent (one server claims a computation). True if set."""
        return bool(self._r.set(key, json.dumps(value), ex=max(1, int(ttl)), nx=True))

    def delete(self, key: str) -> None:
        self._r.delete(key)

    def clear(self, prefix: str = "") -> None:
        batch = []
        for k in self._r.scan_iter(match=f"{prefix}*", count=CLEAR_BATCH):
            batch.append(k)
            if len(batch) >= CLEAR_BATCH:
                self._r.unlink(*batch)
                batch = []
        if batch:
            self._r.unlink(*batch)

    def reserve(self, lanes: Sequence[Tuple[str, int]], window: float, max_wait: float = math.inf) -> float:
        """Take the next moment free in every (key, limit) lane, shared by all copies; returns
        the seconds to wait for it. If that's over max_wait, nothing is taken."""
        keys = [key for key, _ in lanes] + [lanes[0][0] + ":seq"]
        limits = [int(limit) for _, limit in lanes]
        wait_cap = "inf" if math.isinf(max_wait) else repr(float(max_wait))
        if self._reserve is None:
            self._reserve = self._r.register_script(RESERVE_SCRIPT)
        return float(self._reserve(keys=keys, args=[repr(float(window)), wait_cap, *limits]))
