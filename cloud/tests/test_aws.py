"""cloud/aws: the Redis cache and S3 storage adapters, tested against small in-memory fakes."""
import io
import sys
import time
import types
from datetime import datetime, timezone

import pytest

from cloud.aws import RedisCache, S3Storage, redis_cache


# ---------------------------------------------------------------- Redis
class FakeRedis:
    """The few redis-py calls RedisCache makes, in memory (values are bytes/str, like Redis)."""

    def __init__(self):
        self.data, self.ttls, self.unlinks = {}, {}, []

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value, ex=None, nx=False):
        if nx and key in self.data:
            return None
        self.data[key], self.ttls[key] = value, ex
        return True

    def scan_iter(self, match, count):
        prefix = match.rstrip("*")
        return [k for k in list(self.data) if k.startswith(prefix)]

    def delete(self, key):
        self.data.pop(key, None)

    def unlink(self, *keys):
        self.unlinks.append(len(keys))
        for k in keys:
            self.data.pop(k, None)


def test_redis_cache_round_trip_ttl_and_clear(monkeypatch):
    r = FakeRedis()
    c = RedisCache("redis://x", client=r)
    assert c.get("a") == (False, None)
    c.set("a:1", {"price": 1.5}, ttl=0.2)
    c.set("b:1", [1, 2], ttl=90.7)
    assert c.get("a:1") == (True, {"price": 1.5})
    assert r.data["a:1"] == '{"price": 1.5}'                       # JSON, never pickle
    assert r.ttls == {"a:1": 1, "b:1": 90}                         # whole seconds, at least 1
    c.clear("a:")
    assert c.get("a:1") == (False, None) and c.get("b:1") == (True, [1, 2])
    monkeypatch.setattr(redis_cache, "CLEAR_BATCH", 2)             # big clears go in batches
    for i in range(5):
        c.set(f"z:{i}", i, ttl=60)
    c.clear("z:")
    assert r.unlinks[-3:] == [2, 2, 1] and not any(k.startswith("z:") for k in r.data)


def test_redis_cache_claims_and_deletes():
    c = RedisCache("redis://x", client=FakeRedis())
    assert c.add("job", 1, ttl=30) is True and c.add("job", 2, ttl=30) is False   # first one wins
    c.delete("job")
    assert c.get("job") == (False, None) and c.add("job", 3, ttl=30) is True


def test_redis_cache_connects_from_the_url_with_timeouts(monkeypatch):
    seen = []
    fake_module = types.SimpleNamespace(Redis=types.SimpleNamespace(
        from_url=lambda url, **kw: seen.append((url, kw)) or FakeRedis()))
    monkeypatch.setitem(sys.modules, "redis", fake_module)
    RedisCache("redis://cache:6379/0")
    assert seen == [("redis://cache:6379/0", {"socket_timeout": redis_cache.SOCKET_TIMEOUT,
                                              "socket_connect_timeout": redis_cache.CONNECT_TIMEOUT})]


def test_redis_cache_reserves_shared_budget_slots_with_one_script():
    """reserve() hands the lanes, window, wait cap and limits to the Lua script (registered once)."""
    calls, registered = [], []

    class ScriptRedis(FakeRedis):
        def register_script(self, source):
            registered.append(source)
            return lambda keys, args: calls.append((keys, args)) or b"1.5"

    c = RedisCache("redis://x", client=ScriptRedis())
    assert c.reserve([("rate:{a}:all", 190), ("rate:{a}:bulk", 142)], 60) == 1.5
    assert c.reserve([("v:{b}:hits", 20)], 60.0, max_wait=0) == 1.5
    assert registered == [redis_cache.RESERVE_SCRIPT]
    assert calls == [(["rate:{a}:all", "rate:{a}:bulk", "rate:{a}:all:seq"], ["60.0", "inf", 190, 142]),
                     (["v:{b}:hits", "v:{b}:hits:seq"], ["60.0", "0.0", 20])]


def test_redis_reserve_script_on_a_real_lua_engine():
    """The Lua itself, when fakeredis[lua] is installed (pip install "fakeredis[lua]")."""
    fakeredis = pytest.importorskip("fakeredis")
    pytest.importorskip("lupa")
    c = RedisCache("redis://x", client=fakeredis.FakeRedis())
    lane = [("rate:{a}:all", 3)]
    waits = [c.reserve(lane, 1.0) for _ in range(5)]
    assert waits[:3] == [0, 0, 0] and all(0.9 < w <= 1.0 for w in waits[3:])
    both = [("rate:{b}:all", 4), ("rate:{b}:bulk", 2)]
    assert [c.reserve(both, 60) for _ in range(2)] == [0, 0]
    assert c.reserve(both, 60) > 59 and c.reserve(both[:1], 60) == 0        # bulk is full, quick isn't
    hits = [("v:{c}:hits", 2)]
    assert [c.reserve(hits, 60, max_wait=0) > 0 for _ in range(4)] == [False, False, True, True]
    assert c._r.zcard("v:{c}:hits") == 2                                    # refusals aren't counted


# ---------------------------------------------------------------- S3
class FakeS3:
    class exceptions:
        class NoSuchKey(Exception):
            pass

    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body):
        self.objects[(Bucket, Key)] = (Body, datetime.now(timezone.utc))

    def get_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            raise self.exceptions.NoSuchKey(Key)
        body, modified = self.objects[(Bucket, Key)]
        return {"Body": io.BytesIO(body), "LastModified": modified}


def test_s3_storage_round_trip_with_prefix():
    s3 = FakeS3()
    st = S3Storage.from_url("s3://my-bucket/cache/funds/", client=s3)
    assert (st.bucket, st.prefix) == ("my-bucket", "cache/funds")
    assert st.read_text("SPY.json") is None
    st.write_text("SPY.json", "{}")
    assert ("my-bucket", "cache/funds/SPY.json") in s3.objects
    assert st.read_text("SPY.json") == "{}" and st.read_text("SPY.json", max_age=60) == "{}"


def test_s3_storage_without_prefix_and_max_age(monkeypatch):
    s3 = FakeS3()
    st = S3Storage("bucket", client=s3)
    st.write_text("a.txt", "hi")
    assert ("bucket", "a.txt") in s3.objects
    now = time.time()
    monkeypatch.setattr("cloud.aws.s3_storage.time.time", lambda: now + 3600)
    assert st.read_text("a.txt", max_age=60) is None                # too old
    assert st.read_text("a.txt") == "hi"                            # no age limit


def test_s3_storage_builds_a_boto3_client(monkeypatch):
    made = []
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(
        client=lambda name: made.append(name) or FakeS3()))
    S3Storage("bucket")
    assert made == ["s3"]
