import time
import uuid

from redis.asyncio import Redis

# Atomic sliding-window log: trim expired entries, count, then admit.
_SLIDING_WINDOW_SCRIPT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    return 0
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, math.floor(window * 1000))
return 1
"""


async def check_rate_limit(
    redis: Redis, key: str, limit: int, window_seconds: int
) -> bool:
    now = time.time()
    member = f"{now}:{uuid.uuid4().hex}"
    result = await redis.eval(
        _SLIDING_WINDOW_SCRIPT, 1, key, now, window_seconds, limit, member
    )
    return bool(int(result))
