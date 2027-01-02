**[Home](../README.md)** › **Backends**

# Backend Guide

Pluggable L2 cache storage for cachekit. Six backends are included out of the box — Redis, File (local), Memcached, Google Cloud Storage, S3, and CacheKit Cloud (managed). With no backend configured, a plaintext decorator runs in [L1-only mode](none.md), as `backend=None` does; encrypted and interop decorators still need a backend ([Nothing Configured](#4-nothing-configured-l1-only)). You can also implement custom backends for any key-value store.

## Overview

cachekit uses a protocol-based backend abstraction (PEP 544) that allows pluggable storage backends for L2 cache. The `BaseBackend` protocol defines a minimal synchronous interface — five methods — that any backend must implement to be compatible with cachekit.

**Key insight**: Backends are optional. A decorator without `backend=` resolves one at its first call per [Backend Resolution Priority](#backend-resolution-priority): Redis when `CACHEKIT_REDIS_URL` or `REDIS_URL` is set, and L1-only for a plaintext, non-interop decorator when nothing is configured.

## BaseBackend Protocol

All backends must implement this protocol to be compatible with cachekit:

```python
from typing import Optional, Protocol

class BaseBackend(Protocol):
    """Protocol defining the L2 backend storage contract."""

    def get(self, key: str) -> Optional[bytes]:
        """Retrieve value from backend storage.

        Args:
            key: Cache key to retrieve

        Returns:
            Bytes value if found, None if key doesn't exist

        Raises:
            BackendError: If backend operation fails
        """
        ...

    def set(self, key: str, value: bytes, ttl: Optional[int] = None) -> None:
        """Store value in backend storage.

        Args:
            key: Cache key to store
            value: Bytes value (encrypted or plaintext msgpack)
            ttl: Time-to-live in seconds (None = no expiry)

        Raises:
            BackendError: If backend operation fails
        """
        ...

    def delete(self, key: str) -> bool:
        """Delete key from backend storage.

        Args:
            key: Cache key to delete

        Returns:
            True if key was deleted, False if key didn't exist. CacheKit Cloud returns
            True on every successful delete, whether or not the key existed: the
            server does not report existence on DELETE.

        Raises:
            BackendError: If backend operation fails
        """
        ...

    def exists(self, key: str) -> bool:
        """Check if key exists in backend storage.

        Args:
            key: Cache key to check

        Returns:
            True if key exists, False otherwise

        Raises:
            BackendError: If backend operation fails
        """
        ...

    def health_check(self) -> tuple[bool, dict]:
        """Check backend health status.

        Returns:
            Tuple of (is_healthy, details_dict)
            Details must include 'latency_ms' and 'backend_type'

        Raises:
            BackendError: If backend operation fails
        """
        ...
```

## Backend Comparison

| Backend | Latency | Persistence | Cross-Process | TTL | Locking |
|---------|---------|-------------|---------------|-----|---------|
| **L1 (In-Memory)** | 0.34μs per `backend=None` hit with a scalar argument the memo answers ([measured](../performance.md#github-hosted-runner)); with a backend, a hit also deserializes | No | No | No | No |
| **[File](file.md)** | set = fsync + a scan of every entry, so slow on a large cache; get waits on a concurrent set ([cost model](file.md#performance-characteristics)) | Yes (disk) | Format shared; one writer process | Yes | File locks |
| **[Redis](redis.md)** | One network round trip per operation ([not measured here](../performance.md#not-measured-here)) | Yes (RDB/AOF) | Yes | Yes | Yes |
| **[Memcached](memcached.md)** | One network round trip per operation ([not measured here](../performance.md#not-measured-here)) | No | Yes | Yes (max 30d) | No |
| **[Google Cloud Storage](gcs.md)** | One HTTPS request to GCS per ordinary operation ([request counts](gcs.md#requests-per-operation); [not measured here](../performance.md#not-measured-here)) | Yes | Yes | Yes (checked on read) | No |
| **[S3](s3.md)** | One HTTPS request to S3 per operation ([request counts](s3.md#requests-per-operation); [not measured here](../performance.md#not-measured-here)) | Yes | Yes | Yes (checked on read) | No |
| **[CacheKit Cloud](cachekitio.md)** | 42–45ms p50 hit, measured from MEL ([varies by vantage](cachekitio.md#characteristics)) | Yes | Yes | Yes | Yes |
| **[HTTP (custom)](custom.md)** | One HTTP request per operation ([not measured here](../performance.md#not-measured-here)) | Varies | Yes | Varies | Varies |
| **[DynamoDB (custom)](custom.md)** | One DynamoDB API request per operation ([not measured here](../performance.md#not-measured-here)) | Yes | Yes | Yes | No |

**TTL inspection/refresh** (`refresh_ttl_on_get` sliding expiration, via the
`TTLInspectableBackend` protocol): supported by **File**, **Redis**, and **CacheKit Cloud**.
**Memcached** supports `refresh_ttl` (via `touch`) directly but not `get_ttl`, so
`refresh_ttl_on_get` does not apply to it (see [Memcached](memcached.md#ttl-inspection--refresh)).
**Google Cloud Storage** supports neither: an object cannot be edited in place
(see [Google Cloud Storage](gcs.md#limitations)).
**S3** supports neither, for the same reason
(see [S3](s3.md#limitations)).

**Cross-process whole-function invalidation** (a server-side key registry, via the
`KeyTrackableBackend` protocol): supported only by the tenant-scoped **Redis** backend that env
auto-detection and `RedisBackendProvider` hand out. Every
other backend — including a `RedisBackend` passed as `backend=` — deletes only the keys the
calling process knows (see [Whole-Function Invalidation](../features/l1-invalidation.md#whole-function-invalidation)).

## When to Use Which Backend

**Use [FileBackend](file.md) when**:
- You're building single-process applications (scripts, CLI tools)
- You're in development and don't have Redis available
- You need local caching without network overhead
- You have modest cache sizes (< 10GB)
- Your application runs on a single machine

**Use [RedisBackend](redis.md) when**:
- Cache is shared across multiple processes
- You need persistence options
- You're building a typical web application
- You require multi-process or distributed caching

**Use [MemcachedBackend](memcached.md) when**:
- Hot in-memory caching with very high throughput
- Simple key-value caching without persistence needs
- Existing Memcached infrastructure you want to reuse
- Read-heavy workloads where a network round trip on each L1 miss is acceptable ([not measured here](../performance.md#not-measured-here))

**Use [GCSBackend](gcs.md) when**:
- The workload runs on Cloud Run, Cloud Functions or batch jobs, with no Redis and no disk that survives a run
- The cached call is expensive and its result is worth keeping for hours or days
- A round trip to GCS on each L1 miss is acceptable ([not measured here](../performance.md#not-measured-here))

**Use [S3Backend](s3.md) when**:
- The workload runs on Lambda, ECS tasks or batch jobs, with no Redis and no disk that survives a run
- Your bucket is in an S3-compatible store rather than AWS S3: point `endpoint_url` at it ([S3-Compatible Stores](s3.md#s3-compatible-stores); [Cloudflare R2](s3.md#cloudflare-r2) is tested)
- The cached call is expensive and its result is worth keeping for hours or days
- A round trip to S3 on each L1 miss is acceptable ([not measured here](../performance.md#not-measured-here))

**Use [CacheKit Cloud](cachekitio.md) (`CachekitIOBackend`) when** *(closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io))*:
- You want managed, zero-ops distributed caching
- Multi-region caching without operating Redis
- Building zero-knowledge architecture with `@cache.secure`
- Team velocity matters more than absolute lowest latency

**Use a [custom HTTPBackend](custom.md) when**:
- You're integrating a cloud cache service with a non-standard API
- Your cache needs to be globally distributed via a custom service
- You want to decouple cache from application with your own HTTP layer

**Use [DynamoDBBackend](custom.md) when**:
- You're fully on AWS and serverless
- You don't want to manage infrastructure
- Cache traffic is low/bursty
- You need automatic TTL management

**Use L1-only when**:
- You're in development with single-process code
- You have a single-process application
- You don't need cross-process cache sharing
- You need the lowest possible latency (no network round trip; see [Performance](../performance.md))

## Backend Resolution Priority

When `@cache` is used without an explicit `backend` parameter, resolution follows this priority:

### 1. Explicit Backend Parameter (Highest Priority)

```python notest
from cachekit.backends.cachekitio import CachekitIOBackend

custom_backend = CachekitIOBackend()

@cache(backend=custom_backend)  # Uses custom backend explicitly
def explicit_backend():
    return data()
```

`@cache.io()` uses this same mechanism — it calls `DecoratorConfig.io()` which constructs a `CachekitIOBackend` (from `api_key=` or `CACHEKIT_API_KEY`) and passes it as an explicit `backend` kwarg. No magic, just convenience. Because the preset owns its backend, `@cache.io(backend=...)` raises `ConfigurationError` rather than silently ignoring the argument.

A backend inside `config=` counts as explicit too: `@cache(config=DecoratorConfig.production(backend=b))` uses `b` even when `set_default_backend()` is set. Only a `backend=` kwarg beats it, except beside `config=DecoratorConfig.io(...)`, which raises `ConfigurationError` from 0.23.0, as `@cache.io(backend=...)` does. A config's `backend=None` is explicit too: from 0.23.0 it selects [L1-only mode](none.md#in-a-decoratorconfig), and no lower tier fills it. A config that omits `backend` holds `UNSET` and resolves through the tiers below.

### 2. Module-Level Default Backend (Middle Priority)

```python
import tempfile

from cachekit import cache
from cachekit.config.decorator import set_default_backend
from cachekit.backends.file import FileBackend, FileBackendConfig

# Set once at application startup
file_backend = FileBackend(FileBackendConfig(cache_dir=tempfile.mkdtemp()))
set_default_backend(file_backend)

# All decorators now use file backend — no backend= needed
@cache.minimal(ttl=300)
def fast_lookup(x: int) -> int:
    return x * 2

@cache.production(ttl=600)
def critical_function(x: int) -> int:
    return x * 3

assert fast_lookup(2) == 4 and critical_function(2) == 6

set_default_backend(None)  # clear the default
```

Call `set_default_backend(None)` to clear the default. Works with any backend (Redis, File, CacheKit Cloud, custom).

**Import order does not matter, but configuration must happen before a decorated
function's first call.** A decorator applied
without `backend=` pins the default when it is first seen — at decoration if
already set, otherwise at first call — so the usual layout (business modules
imported at the top of the file, `set_default_backend()` in `main()`) works.
Later `set_default_backend()` calls do not re-point already-pinned functions.
When first calls and `set_default_backend()` run at the same time on several threads,
one backend is pinned and every later call uses it.

**An invalidation does not pin.** `invalidate_cache()`, `ainvalidate_cache()` or `cache_clear()`
before the first call deletes from whatever backend is configured at that moment; the function
still uses the backend configured at its first call. So clearing a cache at
startup, before `set_default_backend()`, is safe, but it clears the backend the environment
names, not the one you set afterwards, and if that delete fails it is not retried there once
another backend is set. An invalidation that overlaps the first call also deletes from the
backend that call pins. Up to 0.26.0 it pinned the backend, or L1-only when
nothing was configured, and the later default was ignored:

```python
import tempfile
from pathlib import Path

from cachekit import cache
from cachekit.backends.file import FileBackend, FileBackendConfig
from cachekit.config.decorator import set_default_backend

@cache(ttl=300)
def report(x: int) -> int:
    return x * 2

report.invalidate_cache()  # before any configuration

cache_dir = tempfile.mkdtemp()
set_default_backend(FileBackend(FileBackendConfig(cache_dir=cache_dir)))

report(2)
assert any(Path(cache_dir).iterdir())  # the entry went to the backend set after it

set_default_backend(None)  # clear the default
```

Exception: an explicit `stale_ttl` validates SWR capability at decoration, so set a
`CachekitIOBackend` default *before* importing modules that use it. `@cache.io` is not affected:
it builds its own `CachekitIOBackend` and never consults `set_default_backend()`.

### 3. Environment Variable Auto-Detection

If no explicit backend and no module-level default, `DefaultBackendProvider`
picks a backend at the function's first call from the one environment selector that is
set. The six prefixed selectors are mutually exclusive, with no precedence between them:
set exactly one.

| Environment variable        | Backend            |
|-----------------------------|--------------------|
| `CACHEKIT_API_KEY`          | `CachekitIOBackend` (CacheKit Cloud) |
| `CACHEKIT_REDIS_URL`        | Redis (tenant-scoped, keys prefixed `t:{tenant}:`) |
| `CACHEKIT_MEMCACHED_SERVERS`| `MemcachedBackend` |
| `CACHEKIT_FILE_CACHE_DIR`   | `FileBackend`      |
| `CACHEKIT_GCS_BUCKET`       | `GCSBackend`       |
| `CACHEKIT_S3_BUCKET`        | `S3Backend`        |
| none of the above: `REDIS_URL` | Redis, as above |
| nothing set at all | plaintext, non-interop decorators: [L1-only](#4-nothing-configured-l1-only), no backend; secure and `encryption=True` decorators: Redis at `redis://localhost:6379`, tenant-scoped as above; `interop=` decorators: the same Redis, which interop refuses (see below) |

`interop=` cannot use any Redis row of this table: each one is the tenant-scoped wrapper, whose
`t:{tenant}:` prefix no other SDK writes, so the first call raises `ConfigurationError`. Pass
`backend=RedisBackend()` instead ([Interop Mode](../features/interop-mode.md)). A
`CachekitIOBackend` from `CACHEKIT_API_KEY` prefixes nothing and serves interop as resolved.

Setting more than one of the six `CACHEKIT_*` selectors is ambiguous and raises
`ConfigurationError` at first call. The decorator catches it, logs a WARNING on
the `cachekit.decorators.orchestrator` logger, and runs the function uncached:

```text
Cache operation 'client_creation' failed for key '<redacted:...>': ConfigurationError
```

The misconfiguration never heals on its own. After 5 failures within 60 s (the default) the
function's circuit breaker opens and logs one `transitioned to OPEN` WARNING on
`cachekit.reliability.circuit_breaker`. Calls keep running uncached, but no longer log each
failure at WARNING: the breaker re-probes every `recovery_timeout` (30 s by default), and each
probe logs one more `client_creation` failure and one more OPEN WARNING. The function's
`get_health_status()` reports the breaker as `open` and `check_health()` as unhealthy.

`REDIS_URL` is a 12-factor fallback and never counts as a conflict.

The Redis prefix scopes L2 only. L1 is shared by every tenant in the process; see
[Whole-Function Invalidation → Tenant scope](../features/l1-invalidation.md#whole-function-invalidation).

Set the tenant with `tenant_context` from `cachekit.backends.redis.provider`, to a `str`,
`bytes`, `int` or `UUID`. The prefix is the id's text, `str()` for an `int` or `UUID`: `1`,
`"1"` and `b"1"` are one tenant (`t:1:`), as are a `UUID` and `str(uuid)`, but `"01"` or an
upper-case UUID string is another. With env auto-detection, a call with no tenant set uses
`default`. If two kinds of tenant can share an id, namespace them before setting
`tenant_context`: `"org:1"`, `"team:1"`.

Any other type, such as a `float`, a `bool`, an `IntEnum` or an arbitrary object, is a bug in
the caller. The decorated call raises `TypeError` before the function runs, sync and async
alike. It raises on an L1 hit too, and while the circuit breaker is open. It is not treated as
a cache fault: the call does not fall back to running uncached, and it does not count against
the function's circuit breaker, which every tenant of that function shares.

The check needs the function's backend. A function whose backend is resolved at its first call
(see the resolution order below) skips the check until then. That covers a call made while the
circuit breaker is open before the backend was ever resolved, which runs the function uncached.
The check is on the id's type only. L1 is shared by every tenant (see
above), so do not rely on the `TypeError` to keep tenants apart.

#### Upgrading to 0.20.0

If your deployment used cachekit under more than one tenant, purge the Redis entries that
earlier releases wrote. A call with no tenant set counts as the tenant `default`. A deployment
that only ever used one tenant is unaffected.

In earlier releases, a decorated function that resolved Redis from the environment
(`CACHEKIT_REDIS_URL`, `REDIS_URL`, or the localhost default those releases used when neither was set), or a backend taken from
`RedisBackendProvider.get_backend()`, stayed bound to the tenant that was current when the
backend was first obtained. Every tenant's L2 writes through it then landed under that one
tenant's `t:<tenant>:` prefix. The binding was per function, so a process serving one tenant
can still have left residue: for example, if an `invalidate_cache()` under another tenant
bound the function first, or if the process called `tenant_context.set("default")` before
`get_backend()`, as the earlier distributed-locking example did.

After the upgrade, the bound tenant keeps reading those entries as its own, and some of them
hold another tenant's value. Entries written with `ttl=None`, or kept alive by
`refresh_ttl_on_get=True`, never expire. A no-argument `invalidate_cache()` reaches only the
entries the calling tenant has read in that process since it started, because no key
registry recorded them.

1. Stop every process that reads or writes the cache, whatever release it runs. Stopping only
   the earlier releases is not enough: `SCAN` does not block reads, so a 0.20.0 process serving
   requests during the purge can read an entry still under the wrong tenant's prefix and
   return another tenant's value.
2. Delete every `t:*` key in each database cachekit uses. Run `FLUSHDB` instead only if the
   database is dedicated to cachekit. Use the Python client that cachekit installs, not a
   `redis-cli --scan` pipeline: a key set through `key=` can contain a newline, which a
   line-based pipeline splits into names that match nothing, so the key survives and the
   pipeline still exits 0. `scan_iter` returns each key whole, as bytes.

   ```python notest
   # Needs a live Redis: set the URL, then run once per database cachekit uses.
   import redis

   r = redis.Redis.from_url("redis://localhost:6379/0")
   pattern = "t:*"

   batch = []
   for key in r.scan_iter(match=pattern, count=1000):
       batch.append(key)
       if len(batch) == 1000:
           r.unlink(*batch)
           batch.clear()
   if batch:
       r.unlink(*batch)

   left = sum(1 for _ in r.scan_iter(match=pattern, count=1000))
   print(f"{left} keys left matching {pattern}")  # expect 0
   ```

3. Start processes on 0.20.0 only after the script reports 0 keys left in every database.
   Expect a cold cache.

On a database other applications share, `t:*` also matches their keys that start with `t:`.
Run the same script once per tenant instead, with `pattern = "t:<tenant>:*"`, for `default`
and for each tenant you have set. Percent-encode the tenant with
`urllib.parse.quote(tenant, safe='')`, converting an `int` or `UUID` tenant with `str()` first:
tenant `org:123` is `pattern = "t:org%3A123:*"`. The encoding also escapes `*`, `?` and `[`,
so a tenant id cannot widen the pattern.

Other changes you may notice:

- `RedisBackendProvider.get_backend()` no longer binds its backend to one tenant. The backend
  follows `tenant_context` on every operation, and falls back to the tenant that was current at
  the `get_backend()` call only when the calling context has none. For a backend bound to one
  tenant, construct `cachekit.backends.redis.provider.PerRequestRedisBackend(client, tenant)`
  directly, with `client` a `redis.Redis`.
- A no-argument `invalidate_cache()` on the Redis backend now deletes only the calling tenant's
  L2 entries.
- `int` and `UUID` tenants now work, keyed by their `str()` form (`42` and `"42"` share
  `t:42:`). No earlier release supported them. Any type other than `str`, `bytes`, `int` and
  `uuid.UUID` raises `TypeError`, as above; this includes a `bool`, an `IntEnum` member and a
  `bytearray`. Convert an `IntEnum` member with `int()` and a `bytearray` with `bytes()` first.

### 4. Nothing Configured: L1-only

With no explicit backend, no module-level default, no backend provider of your own
registered, no `CACHEKIT_*` selector and no `REDIS_URL`, a decorator caches in L1 only,
exactly as if it had been written with [`backend=None`](none.md). It makes no connection
attempt and logs no warning:

```python
from cachekit import cache

@cache
def square(x: int) -> int:
    return x * x

for _ in range(20):
    square(4)

info = square.cache_info()
assert (info.misses, info.l1_hits) == (1, 19)  # ran once, then served from L1
```

That cache is per process: nothing is shared with other processes, and an
`invalidate_cache()` in one process does not reach another. Values are held by reference,
so mutating a returned object mutates the cached one. With `l1_enabled=False` nothing is
cached at all. The choice is made at the function's first call and kept: set a backend (any
tier above) before it. An earlier `invalidate_cache()`, `ainvalidate_cache()` or
`cache_clear()` does not make it.

This tier does not apply to `@cache.secure`, `encryption=True` or `interop=`. L1-only
holds raw Python objects, which cannot be ciphertext or the shared interop format, so
these still resolve a backend with nothing configured, and get Redis at
`RedisBackendConfig`'s default URL, `redis://localhost:6379`. That Redis is the
tenant-scoped wrapper, so an `interop=` decorator raises `ConfigurationError` on it at the
first call (and runs uncached if nothing listens there): give it `backend=RedisBackend()`.

> [!WARNING]
> Earlier releases connected to `redis://localhost:6379` when nothing was configured. If
> you relied on that, set `REDIS_URL=redis://localhost:6379` (or `CACHEKIT_REDIS_URL`) to
> keep using that Redis.

### Resolution Order

1. Explicit `backend` parameter in `@cache(backend=...)`, then a backend inside `config=`
2. Module-level default via `set_default_backend()` (checked at decoration, and
   again at first call if still unset; an invalidation before that call pins nothing)
3. A backend provider of your own registered with the DI container, else environment
   auto-detection per the table above
4. Nothing configured: L1-only for a plaintext, non-interop decorator; secure, `encryption=True` and
   `interop=` decorators still resolve Redis at `redis://localhost:6379`, which `interop=` then
   refuses for its tenant prefix (pass `backend=RedisBackend()`)

## Performance Considerations

### Backend Latency Comparison

| Backend | Latency | Use Case | Notes |
|---------|---------|----------|-------|
| **L1 (In-Memory)** | 0.34μs per `backend=None` hit with a scalar argument the memo answers ([measured](../performance.md#github-hosted-runner)) | Repeated calls in same process | Process-local only |
| **File** | set = fsync, flat in cache size, except eviction, rejection and the 30 s rescan, which scan the directory; get waits on a concurrent set | Single-process local caching | Development, scripts, CLI tools |
| **Redis** | One network round trip per operation ([not measured here](../performance.md#not-measured-here)) | Shared cache across pods | Recommended production backend |
| **CacheKit Cloud** | 42–45ms p50 hit, measured from MEL | Managed, zero-ops | HTTPS (HTTP/1.1, async calls on a worker thread); depends on vantage, store region and edge hits ([measured](cachekitio.md#characteristics)); closed beta |
| **HTTP API** | One HTTP request per operation ([not measured here](../performance.md#not-measured-here)) | Custom cloud services | Network dependent |
| **DynamoDB** | One DynamoDB API request per operation ([not measured here](../performance.md#not-measured-here)) | Serverless, low-traffic | High availability |
| **Memcached** | One network round trip per operation ([not measured here](../performance.md#not-measured-here)) | Alternative to Redis | No persistence |
| **Google Cloud Storage** | One HTTPS request to GCS per ordinary operation ([request counts](gcs.md#requests-per-operation); [not measured here](../performance.md#not-measured-here)) | Expensive results kept across runs, no server | No locking; expiry checked on read |
| **S3** | One HTTPS request to S3 per operation ([request counts](s3.md#requests-per-operation); [not measured here](../performance.md#not-measured-here)) | Expensive results kept across runs, no server; S3-compatible stores | No locking; expiry checked on read; only the lifecycle rule removes expired entries |

---

## Backend Pages

- [Redis Backend](redis.md) — Production-grade, shared cache
- [File Backend](file.md) — Local disk, single-process, no infrastructure
- [Memcached Backend](memcached.md) — High-throughput, volatile, multi-process
- [Google Cloud Storage Backend](gcs.md) — Durable, one object per entry, no server
- [S3 Backend](s3.md) — Durable, one object per entry, no server; Amazon S3 and S3-compatible stores
- [CacheKit Cloud Backend](cachekitio.md) — Managed, zero-ops, zero-knowledge
- [Custom Backends](custom.md) — HTTP, DynamoDB, and your own implementations

## See Also

- [API Reference](../api-reference.md) - Decorator parameters
- [Configuration Guide](../configuration.md) - Environment setup
- [Zero-Knowledge Encryption](../features/zero-knowledge-encryption.md) - Client-side encryption
- [Data Flow Architecture](../data-flow-architecture.md) - How backends fit in the system

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](../README.md)**

</div>
