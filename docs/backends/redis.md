**[Home](../README.md)** › **[Backends](README.md)** › **Redis Backend**

# Redis Backend

The recommended production L2 backend. Connects to Redis via environment variable or explicit configuration. Production-grade shared caching across multiple processes and pods.

## Basic Usage

```python notest
# notest: calling the cached function requires a running Redis
from cachekit.backends import RedisBackend
from cachekit import cache

# Explicit backend configuration
backend = RedisBackend()

@cache(backend=backend)
def cached_function():
    return expensive_computation()
```

RedisBackend reads `REDIS_URL` or `CACHEKIT_REDIS_URL` from the environment automatically. No configuration needed for the common case.

## Configuration via Environment Variables

```bash
CACHEKIT_REDIS_URL=redis://prod.example.com:6379  # Primary
REDIS_URL=redis://localhost:6379                  # Fallback
```

`CACHEKIT_REDIS_URL` takes precedence over `REDIS_URL`. If neither is set and nothing else is configured, a plaintext decorator does not use Redis: it caches L1-only, in process ([Nothing Configured](README.md#4-nothing-configured-l1-only)). An explicit `RedisBackend()` with no URL, and an encrypted decorator with nothing configured, still connect to `redis://localhost:6379`. An interop decorator needs an explicit `backend=RedisBackend()`: the Redis it would resolve on its own, from these variables or that default URL, is tenant-scoped (keys prefixed `t:{tenant}:`), and interop refuses it with `ConfigurationError` at the first call ([Interop Mode](../features/interop-mode.md)).

## Configuration via Python

```python notest
from cachekit.backends.redis import RedisBackend
from cachekit.backends.redis.config import RedisBackendConfig

config = RedisBackendConfig(
    redis_url="redis://prod.example.com:6379",
    connection_pool_size=25,
    socket_timeout=5.0,
    socket_connect_timeout=5.0,
)

backend = RedisBackend(config)
```

An explicit `redis_url` (or config) gets its own per-instance connection pool bound to that URL — it is never overridden by `CACHEKIT_REDIS_URL`/`REDIS_URL` from the environment.

| Field | Default | Description |
|-------|---------|-------------|
| `redis_url` | `redis://localhost:6379` | Redis connection URL |
| `connection_pool_size` | `50` | Maximum connections in the pool (env: `CACHEKIT_CONNECTION_POOL_SIZE`). When all are in use, an operation waits up to `socket_timeout` for one |
| `socket_timeout` | `5.0` | Socket read/write timeout in seconds (env: `CACHEKIT_SOCKET_TIMEOUT`) |
| `socket_connect_timeout` | `5.0` | Socket connect timeout in seconds (env: `CACHEKIT_SOCKET_CONNECT_TIMEOUT`) |
| `socket_keepalive` | `True` | Set `SO_KEEPALIVE` on TCP connections (env: `CACHEKIT_SOCKET_KEEPALIVE`). redis-py 8 sets its own timers (first probe after 30 s idle, then every 5 s, 3 probes); earlier releases use the OS timers. Not applied to `unix://` URLs |
| `disable_hiredis` | `False` | Reports `CACHEKIT_DISABLE_HIREDIS`. The parser is chosen from that environment variable at `import cachekit`, before redis loads, so setting this field in code has no effect. See below |

Query options in `redis_url` override the pool fields above, because redis-py's `from_url` lets querystring arguments win. For example, `redis://host:6379/0?socket_timeout=1&socket_keepalive=0` sets a 1 s timeout and turns keepalive off, whatever the config says.

### hiredis and the reply parser

redis-py uses the hiredis C parser when hiredis is installed, which `redis[hiredis]` always does. cachekit loads redis-py only for a program that uses its Redis backend, so with the variable unset, the default below never touches a program that uses L1 only, CacheKit Cloud, File or Memcached. `true` is the exception: it blocks hiredis at `import cachekit` for every program, whichever backend it uses.

`CACHEKIT_DISABLE_HIREDIS=true` keeps hiredis out and gives every connection redis-py's pure-Python parser. cachekit applies it at `import cachekit`, so import cachekit before redis; if hiredis is already loaded it logs a warning and the setting cannot take effect. `CACHEKIT_DISABLE_HIREDIS=false` keeps hiredis on every build.

Unset, a GIL build keeps hiredis, and so does a free-threaded build whose GIL is already on (for example `-X gil=1`). A free-threaded build with the GIL still off drops it when cachekit's Redis backend loads, before redis-py does, because importing hiredis there re-enables the GIL. An application that imports redis-py itself before that point keeps hiredis, and the GIL turns on. To avoid that, set `true` and import cachekit before redis-py; `true` cannot undo a hiredis that redis-py has already loaded. Either block is process-wide: once it is in place, any later `import hiredis` in the process raises `ImportError`. See [Free-threaded CPython](../free-threading.md#the-ci-safety-net).

## When to Use

**Use RedisBackend when**:
- Cache is shared across multiple processes or pods
- You need persistence options (RDB/AOF)
- You're building a typical web application
- You require distributed caching

**When NOT to use**:
- Latency budgets that cannot absorb a network round trip per read — use L1 cache only
- Offline or air-gapped environments without a Redis instance
- Single-process scripts where [FileBackend](file.md) is simpler

## Characteristics

- Network latency: one round trip per operation, which depends on your network and region ([not measured here](../performance.md#not-measured-here)). On a backend that keeps a [key registry](../features/l1-invalidation.md#whole-function-invalidation) (resolved from the URL or `RedisBackendProvider`), a decorated write's registry entry rides in the same pipeline as its `SET`, so the write is still one round trip
- Automatic TTL support (Redis `SET … EX`)
- Connection pooling built-in
- Supports large values (up to Redis limits)
- Cross-process: Yes (shared across pods)
- Persistence: Yes (RDB/AOF, server-configured)
- Distributed locking: Yes

## ACL Permissions

Every cache write, with or without a TTL, is a Redis `SET`: a write with a TTL sends `SET key value EX ttl`. A restricted ACL user needs `+set`; `+setex` alone is not enough. Releases up to 0.24.1 sent `SETEX` for TTL writes, so an ACL user granted `+setex` but not `+set` got TTL writes through on those releases and, after upgrading, has every Redis write refused with `NOPERM`: cachekit logs a backend error and nothing reaches Redis. The calling process still caches the result in its own L1 (when enabled), but other processes, and this one once its L1 entry is gone, miss and run the function. Grant `+set` (it is part of `+@write` and `+@string`) before upgrading.

## Whole-Function Invalidation Across Processes

When the decorator resolves Redis from `CACHEKIT_REDIS_URL` / `REDIS_URL` (no `backend=` argument), or is passed a backend from `RedisBackendProvider`, `invalidate_cache()` with no arguments deletes the L2 entries **every** process wrote for the function under the calling tenant ([tenant ids](README.md#3-environment-variable-auto-detection)), through a server-side key registry. A `RedisBackend` passed explicitly as `backend=` does not keep a registry: its no-args invalidation deletes only the keys the calling process knows, with one `UNLINK` per 10 000 keys. The registry needs Redis **5.0+**, single-instance or primary/replica (not Cluster, and not a sharding proxy in front of several shards), and `@scripting` for restricted ACL users. Each successful invalidation on this backend is also announced with one `PUBLISH` on `cachekit:py:invalidate:v1`, so a restricted ACL user needs `publish` on that channel too ([Invalidation announcements](../features/l1-invalidation.md#whole-function-invalidation)). A process that sets `CACHEKIT_INVALIDATION_LISTENER_ENABLED` evicts its own L1 copies on those announcements, through one extra connection that also needs `subscribe` and `ping` (`+@connection` includes `ping`) on that channel ([Cross-Process L1 Eviction](../features/l1-invalidation.md#cross-process-l1-eviction)). The registry's sets live in the same keyspace as cache entries and match `*:ck:reg:*`; they are SET-typed, so a scan that `GET`s every key sees `WRONGTYPE` on them — skip that pattern. See [Whole-Function Invalidation](../features/l1-invalidation.md#whole-function-invalidation).

## Limitations

1. **Network dependency**: Every L2 operation requires a network round-trip. Use L1 cache to mitigate (enabled by default).
2. **Redis instance required**: Unlike FileBackend, RedisBackend requires a running Redis server.
3. **No TTL inspection**: The base RedisBackend does not expose remaining TTL on cached keys.
4. **Connection pool exhaustion**: When all `connection_pool_size` connections (default 50) are in use, an operation waits up to `socket_timeout` for one to be released. If none is released in time, the operation fails with a `LocalCapacityError` (a `BackendError`): the decorated function runs, its result goes to L1, and the failure does not count toward the circuit breaker. Async decorated calls run their L2 operations on the default executor's threads (at most 32), which share one pool. Raise the size via config or `CACHEKIT_CONNECTION_POOL_SIZE` if more threads than that share one backend.

## See Also

- [Backend Guide](README.md) — Backend comparison and resolution priority
- [Memcached Backend](memcached.md) — Alternative in-memory shared backend
- [CacheKit Cloud Backend](cachekitio.md) — Managed alternative to self-hosted Redis
- [Configuration Guide](../configuration.md) — Full environment variable reference

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](../README.md)**

</div>
