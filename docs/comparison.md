**[Home](README.md)** › **Architecture** › **Comparison**

# How cachekit Compares

> **cachekit vs Alternatives**

---

> [!TIP]
> **TL;DR**: Need caching? → cachekit. Multi-pod or single-process, with or without Redis. Built-in reliability features you didn't know you needed.

---

## Quick Decision Tree

```
Are you caching in Python?
│
├─ Single process, no Redis needed? → @cache(backend=None) [L1-only]
├─ Multiple pods, need distributed cache? → @cache with REDIS_URL set [L1+L2]
├─ Need to encrypt cached data? → @cache.secure [AES-256-GCM]
├─ Building libraries/packages? → cachekit batteries included
│
└─ Nothing else needed? [GOOD] Competitors can't match all features together
```

---

## Feature Comparison Matrix

| Feature | lru_cache | cachetools | aiocache | redis-cache | dogpile.cache | **cachekit** |
|:--------|:---------:|:----------:|:--------:|:-----------:|:-------------:|:------------:|
| **L1-only mode** | ✅ | ✅ | - | - | - | ✅ |
| **Unhashable args** (list/dict) | - | - | ✅ | - | - | ✅ |
| **Async support** | Broken¹ | - | ✅ | - | - | ✅ |
| **TTL support** | - | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Multi-pod** | - | - | ✅ | ✅ | ✅ | ✅ |
| **Circuit Breaker** | - | - | - | - | Partial | ✅ |
| **Distributed Locking** | - | - | - | - | ✅ | ✅ |
| **Zero-Knowledge Encryption** | - | - | - | - | - | ✅ |
| **Prometheus Metrics** | - | - | - | - | - | ✅ |
| **Pluggable Backends** | - | - | - | - | - | ✅ |
| **Managed Cloud Backend** | - | - | - | - | - | ✅ |
| **Upgrade Path** | None | None | Rewrite | Rewrite | Rewrite | ✅ Seamless |

> [!NOTE]
> **Type preservation**: In L1-only mode (`backend=None`), Python types are preserved exactly — tuples, sets, frozensets all survive cache hits (raw object storage, no serialization). When using a distributed backend (Redis, Memcached, CacheKit Cloud), the default `StandardSerializer` converts tuples to lists and cannot encode sets or frozensets (the result is returned uncached; see [Serialization unsupported type](error-codes.md#serialization-unsupported-type)), for cross-language SDK compatibility.
>
> **If you need type preservation with a distributed backend**, use `serializer='auto'`:
> ```python
> @cache(serializer='auto', ttl=300)
> def fn(): return (1, 2, 3)  # tuple preserved on cache hit
> ```
> `AutoSerializer` preserves tuples, sets, frozensets, datetime and UUID through serialization via type markers. It cannot encode `Decimal`. The tradeoff: Python-only (other language SDKs won't understand the type markers). See [Serializer Guide](serializers/README.md) for details.
>
> ¹ `lru_cache` on async functions caches the coroutine object, not the result. The second `await` raises `RuntimeError`. See [#77](https://github.com/cachekit-io/cachekit-py/issues/77).

---

## Feature Breakdown by Use Case

### 1. Single-Process Apps: `@cache(backend=None)` Beats lru_cache

**Scenario**: Building a CLI tool, batch processor, or single-instance service.

> [!TIP]
> **Why cachekit wins:**
> - TTL support (lru_cache only has maxsize)
> - **Unhashable arguments**: Cache functions that take lists, dicts, nested structures — lru_cache and cachetools raise `TypeError`
> - **Async support**: Same `@cache` decorator works on async functions (lru_cache breaks on async)
> - Hit/miss counters built in: `cache_info()` on every decorated function, no setup
> - **Zero code changes to upgrade**: Remove `backend=None` → distributed at any time
>
> **Type safe**: L1-only mode stores raw Python objects — tuples, sets, frozensets are preserved exactly like `lru_cache`. No serialization overhead.

```python notest
# Single-process, local development
@cache(backend=None, ttl=300)
def expensive_computation(x: int) -> dict:
    return {"result": x * 2, "computed_at": datetime.now()}

result = expensive_computation(42)  # Cached, no Redis required
```

**Upgrade path when you scale**:
```python
# Just remove backend=None. That's it.
@cache(ttl=300)  # Now uses Redis automatically if REDIS_URL set
def expensive_computation(x: int) -> dict:
    return {"result": x * 2, "computed_at": datetime.now()}
```

**Limitations of alternatives**:
- `functools.lru_cache`: No TTL, no metrics, no upgrade path. Crashes on unhashable args (lists, dicts). Breaks on async functions (caches coroutine, not result).
- `cachetools`: More complex (choose TTLCache/LRUCache/etc), less ergonomic, no upgrade path. Crashes on unhashable args.

---

### 2. Multi-Pod Apps: `@cache` Beats aiocache/redis-cache

**Scenario**: Kubernetes deployment, multiple services, need distributed cache.

> [!IMPORTANT]
> **Why cachekit wins:**
> - **L1+L2 caching**: L1 hits from process memory with no network round trip, an L1 miss that hits L2 costs one Redis round trip (see [Performance](performance.md))
> - **Graceful degradation**: Redis down? Errors are logged, the function runs, nothing raises
> - **Distributed locking**: Best-effort guard against cache stampedes across pods, for async functions on a lock-capable backend (sync functions dedup within one process only)
> - **Encryption**: with `@cache.secure`, client-side AES-256-GCM means Redis sees only ciphertext values (plain `@cache` does not encrypt)
> - **Metrics**: Prometheus operation counts and latency and payload-size histograms, plus `cache_info()` hit/miss counters per function

```python
from cachekit import cache

@cache(ttl=3600)  # All features enabled by default
def get_user_data(user_id: int) -> dict:
    # Same process again: L1 hit, no network round trip
    # Different pod: L2 hit from Redis (one network round trip)
    # Redis down: errors are logged and the function runs, doesn't crash
    # Circuit breaker open: L1 hits still served; a miss runs the function and returns its result
    # Multiple pods calling simultaneously: each pod computes once (sync functions take no
    # distributed lock; use an async function on a lock-capable backend for cross-pod protection)
    return fetch_user_from_db(user_id)
```

**Architecture advantage** (cache lookup flow):
```mermaid
sequenceDiagram
    actor Client
    participant L1 as L1 Cache<br/>(in-memory)
    participant L2 as Redis L2<br/>(shared)
    participant Lock as Distributed<br/>Lock
    participant Fn as Function<br/>(expensive)

    Client->>L1: get(key)
    alt L1 Hit ✅
        L1-->>Client: return (in process)
    else L1 Miss
        L1->>L2: get(key)
        alt L2 Hit ✅
            L2-->>L1: value (network round trip)
            L1->>L1: populate L1
            L1-->>Client: return value
        else L2 Miss (Cache Stampede Risk)
            L2->>Lock: acquire_lock()
            Lock-->>L2: locked (1 pod wins)
            L2->>L2: double-check cache
            L2->>Fn: execute()
            Fn-->>L2: result
            L2->>L2: store in Redis
            L2->>L1: populate L1
            L2->>Lock: release_lock()
            L2-->>Client: return result
        end
    end
    Note over L2,Lock: Lock ONLY on L2 miss<br/>Prevents 1000 pods → 1 pod<br/>executing expensive function
```

**Limitations of alternatives**:
- `aiocache`: L2-only (every hit is a network round trip), no circuit breaker, no locking
- `redis-cache`: Minimal features, no encryption, no metrics
- `dogpile.cache`: More complex API, heavier dependencies

---

### 3. Infrastructure-Agnostic: Works Everywhere

**Scenario**: Need offline-first app, then add Redis, then add encryption.

**Why cachekit wins**:
- **Same code**: `@cache` decorator works with or without Redis
- **Pluggable backends**: Redis, CacheKit Cloud, File, Memcached, Google Cloud Storage, S3 built-in, plus custom protocol
- **Graceful degradation**: Redis down? L1 cache serves, app continues
- **No vendor lock-in**: Backend protocol is documented, implement your own

```python notest
# Development: No Redis needed
@cache(backend=None, ttl=300)
def compute(x):
    return x * 2

# Staging: Add Redis (one env var, zero code change)
# REDIS_URL=redis://localhost:6379
# @cache uses Redis once REDIS_URL is set; with nothing set it is L1-only

# Production: Add encryption (one parameter)
@cache.secure(ttl=300)  # Enables AES-256-GCM
# CACHEKIT_MASTER_KEY=hex_encoded_key — with it set, plaintext caches state it:
# @cache(backend=None, ttl=300, encryption=False)
```

**Limitations of alternatives**:
- `lru_cache`: Locked to in-memory, no scaling path
- `aiocache`: Locked to Redis/Memcached, async-only
- `dogpile.cache`: Locked to configured backend, heavier setup

---

### 4. Production Reliability: Built-In Batteries

**Scenario**: Service scales and Redis starts failing. Need reliability without rewriting.

**Why cachekit wins**:

**Circuit Breaker**: Prevents cascading failures
```python
@cache(ttl=300)  # Circuit breaker enabled by default
def fetch_data(key):
    # Redis is down → errors are logged and the function runs
    # Down from the start → after N failed connects the circuit opens: calls stop trying Redis
    # Circuit open → L2 is skipped: L1 hits still served, a miss runs the function
    # Caller gets the function's result either way, app stays up
    return db.query(key)
```

**Distributed Locking**: Prevents cache stampedes
```python
@cache(ttl=300)  # Distributed locking on by default for async functions
async def expensive_compute(key):
    # Needs a lock-capable backend: env-configured Redis or CacheKit Cloud
    # 1000 pods call simultaneously on cache miss
    # The pod that wins the lock calls expensive_compute; the others wait up to
    # blocking_timeout (5 s) for L2 to be populated, then re-check it and, if it
    # is still empty, compute anyway. Best effort: a fill slower than 5 s, or one
    # that lands between another pod's read and its lock request, means a second
    # pod computes too (see features/distributed-locking.md)
    # A sync function takes no distributed lock: misses dedup within one process only
    return await compute_expensive_value(key)
```

**Limitations of alternatives**:
- `lru_cache`/`cachetools`: No failure handling
- `aiocache`: No circuit breaker, manual locking complex
- `dogpile.cache`: Lock implementation is complex, heavy API

---

### 5. Observability: Metrics Without Custom Code

**Scenario**: Service goes slow. Need to understand cache behavior.

**Why cachekit wins**:

Prometheus metrics, recorded by default by a decorator with a backend:
```prometheus
cache_operations_total{operation="get",namespace="users",success="True",serializer="l1_memory"} 31022
cache_operations_total{operation="get",namespace="users",success="True",serializer="rust"} 9847
cache_operation_duration_ms_bucket{operation="get",namespace="users",serializer="rust",le="1.0"} 9512
cache_operation_size_bytes_bucket{operation="get",namespace="users",serializer="rust",le="4096.0"} 9847
circuit_breaker_state{namespace="users",state="OPEN"} 0
```

No instrumentation code needed:
```python
@cache(ttl=300)  # With a backend, records the series above
def get_user(id):
    return db.query(User).get(id)

info = get_user.cache_info()  # Hits, misses and the L1/L2 split, no scrape needed
```

The series carry no hit/miss label; `cache_info()` has those counts. cachekit starts no HTTP server: your app exposes the default `prometheus_client` registry ([how](features/prometheus-metrics.md#quick-start)). An L1-only decorator (`backend=None`) records `cache_info()` counts but no `get` or `set` operations in these series.

**Limitations of alternatives**:
- `lru_cache`: No metrics at all
- `cachetools`: No metrics integration
- `aiocache`: Requires custom instrumentation
- `dogpile.cache`: Manual metric collection needed

---

### 6. Managed Cloud Backend: No Redis Required

**Scenario**: You want distributed caching without standing up or operating Redis infrastructure.

**Why cachekit wins**:
- **CacheKit Cloud** (`CachekitIOBackend`): Drop-in L2 backend backed by `api.cachekit.io` — no Redis cluster to provision, patch, or scale
- **Zero-knowledge compatible**: Pair with `@cache.secure` and the managed backend stores only ciphertext values, never plaintext values; the cache key stays cleartext ([details](features/zero-knowledge-encryption.md#cleartext-cache-key-accepted-exposure))
- **Same decorator API**: Swap backend by setting `CACHEKIT_API_KEY` — zero code changes

```python notest
from cachekit import cache

# Uses CacheKit Cloud as the L2 backend (CACHEKIT_API_KEY in environment)
@cache.io(ttl=3600)
def get_user_data(user_id: int) -> dict:
    return fetch_from_db(user_id)
```

No other caching library offers a managed cloud backend with first-class decorator support.

---

### Claim: "I need async caching → use aiocache"

**Reality**: cachekit has **native async support** with zero configuration — and unlike `lru_cache`, it actually works.

> [!WARNING]
> **`lru_cache` on async functions is broken.** It caches the coroutine object, not the result. The second `await` raises `RuntimeError: cannot reuse already awaited coroutine`. This is a well-known Python footgun.

```python notest
# lru_cache on async — BROKEN
@lru_cache(maxsize=128)
async def fn(x): return x * 2

await fn(1)  # Works
await fn(1)  # RuntimeError: cannot reuse already awaited coroutine

# cachekit on async — works correctly
@cache(backend=None, ttl=300)
async def fn(x): return x * 2

await fn(1)  # Works — returns 2
await fn(1)  # Works — returns 2 (from cache)
```

cachekit auto-detects async functions and wraps them correctly. Same `@cache` decorator for both sync and async.

> [!NOTE]
> Async cache management uses `await fn.ainvalidate_cache()` instead of `fn.cache_clear()`. See [#76](https://github.com/cachekit-io/cachekit-py/issues/76).

**Evidence**: `tests/competitive/test_head_to_head.py::TestAsyncSupport` — verified against real lru_cache behavior

---

### Claim: "lru_cache is simpler"

**Reality**: Simplicity without features is expensive
```python notest
# lru_cache: Simple but limited
@lru_cache(maxsize=128)
def compute(x): return x * 2
# What about TTL? What about metrics? What about scaling?

# cachekit: Simple AND powerful
@cache(ttl=300)  # TTL, metrics, scaling, circuit breaker, all included
def compute(x): return x * 2
```

**Your choice**: Simple but limited, or simple AND complete?

---

### Claim: "dogpile.cache is battle-tested"

**Reality**: Maturity ≠ fitness for modern architectures
- dogpile.cache designed for older patterns (thread-local cache, manual regions)
- cachekit designed for cloud-native (pods, stateless, multi-tenant)
- Dogpile's region pattern adds complexity for modern use cases

---

## Migration Examples

### From lru_cache → cachekit (No Rewrite)

```python
# OLD (lru_cache)
from functools import lru_cache

@lru_cache(maxsize=128)
def compute_score(user_id):
    return db.get_user_score(user_id)

# NEW (cachekit) - just swap decorator and add TTL
from cachekit import cache

@cache(ttl=3600)
def compute_score(user_id):
    return db.get_user_score(user_id)

# That's it. No other changes.
```

---

### From aiocache → cachekit (Direct Equivalent)

```python notest
# OLD (aiocache)
from aiocache import cached
import asyncio

@cached(cache=RedisCache)
async def get_user(user_id):
    return await db.get_user(user_id)

# NEW (cachekit) - sync-first approach
from cachekit import cache

@cache(ttl=3600)
def get_user(user_id):
    return db.get_user(user_id)  # Works in sync/async contexts
```

---

### From Single-Process → Multi-Pod (Zero Code Changes)

```python
# Development (single process, no Redis)
@cache(backend=None, ttl=300)
def expensive_operation(x):
    return compute(x)

# Staging → Production (Redis added, just remove backend=None)
# Same decorator, same function, automatically distributed
@cache(ttl=300)  # REDIS_URL env var makes this distributed
def expensive_operation(x):
    return compute(x)
```

---

## Validation Evidence

All competitive claims validated by automated tests against real libraries (not mocks):

**Head-to-Head Suite**: `pytest tests/competitive/test_head_to_head.py -v`
- 50 tests across 10 data type categories and 7 behavioral dimensions
- Tests against `functools.lru_cache`, `cachetools`, `aiocache`
- Covers: primitives, collections, special floats, binary data, rich types, unhashable arguments, TTL, cache management, concurrency (10 threads), async support, edge cases

**Key verified findings**:
- `lru_cache` and `cachetools` crash on unhashable args (`TypeError`) — cachekit handles them
- `lru_cache` on async functions caches the coroutine, not the result (`RuntimeError` on second await) — no stdlib fix as of Python 3.12+
- cachekit L1-only mode (`backend=None`) preserves all Python types (raw object storage, like `lru_cache`); distributed backends serialize via MessagePack (tuples→lists unless `serializer='auto'`)
- All libraries handle primitives, bytes, datetime, Decimal, UUID, Enum identically in-memory

**Legacy Suite**: `pytest tests/competitive/ -v` (includes older assertion-based tests)

---

## Performance Benchmarks

cachekit's own figures, measured on a GitHub-hosted runner (AMD EPYC 7763, CPython 3.14.7), are in the [Performance Guide](performance.md#github-hosted-runner):

| Operation | cachekit |
|-----------|----------|
| Cache hit, `@cache(backend=None)`, 100-user nested dict, one `int` argument (a memoised hit) | 0.341μs |
| Cache hit, L1 with an L2 backend configured, same dict (deserializes) | 284μs, measured before hits skipped re-checking bytes already checked (about 20% less since) |
| Cache hit, Redis L2 in a container on the same machine, L1 disabled | 539μs |

`functools.lru_cache` is a dictionary lookup in C and costs a small fraction of a cachekit L1 hit, which also checks the entry's TTL, keeps its LRU order and counts the hit across threads. A distributed hit costs the round trip to the backend in any library. No guard here times the other libraries, so this page quotes no figure for them.

---

## Getting Started

### Installation

```bash
pip install cachekit
```

### Basic Usage (Local Development)

```python notest
from cachekit import cache

@cache(backend=None, ttl=300)  # L1-only, no Redis needed
def get_user_profile(user_id: int) -> dict:
    # Expensive operation
    return fetch_from_db(user_id)

profile = get_user_profile(123)  # Cached!
```

### Multi-Pod Production

```bash
# Set environment variable
export REDIS_URL="redis://redis.default:6379"
```

```python
from cachekit import cache

@cache(ttl=3600)  # Automatically uses Redis, L1+L2
def get_user_profile(user_id: int) -> dict:
    return fetch_from_db(user_id)
```

### With Encryption

```bash
export CACHEKIT_MASTER_KEY="your_hex_encoded_key"
```

```python notest
from cachekit import cache

@cache.secure(ttl=3600)  # AES-256-GCM encryption
def get_sensitive_data(user_id: int) -> dict:
    return fetch_sensitive_data(user_id)
```

---

## FAQ

**Q: Which should I use, cachekit or lru_cache?**
A: lru_cache for simple in-process caching (5% of use cases). cachekit for everything else because the upgrade path is trivial and features are free.

**Q: Why not just use Redis directly?**
A: cachekit is the right level of abstraction - adds L1 cache, reliability, metrics, encryption. Raw Redis requires building all this yourself.

**Q: Is cachekit production-ready?**
A: cachekit is in beta ahead of 1.0. It's used in production by early adopters, with full test coverage, fuzzing validation, and a completed security audit — but minor breaking changes may still occur between 0.x releases.

**Q: Can I use cachekit with FastAPI?**
A: Yes. Works with any framework (FastAPI, Django, Flask, etc). Metrics integrate with Prometheus/Grafana.

**Q: What if Redis goes down?**
A: The app keeps working. Redis errors are logged, and your function runs and returns its result. If Redis was down when the backend was first built, nothing is cached and repeated failures open the circuit breaker, so calls stop waiting on Redis. If Redis goes away later, L1 still caches results in-process. While the breaker is open, L1 hits are still served and a miss runs the function.

**Q: Can I use my own backend?**
A: Yes. Six built-in backends (Redis, CacheKit Cloud, File, Memcached, Google Cloud Storage, S3) or implement the BaseBackend protocol (~100 LOC) for custom storage.

---

## Next Steps

**Previous**: [Performance Guide](performance.md) - Real benchmarks and optimization
**Previous Alternative**: [Data Flow Architecture](data-flow-architecture.md) - System design details

1. **Single-process?** Start with [Getting Started](getting-started.md)
2. **Multi-pod?** Read [Circuit Breaker](features/circuit-breaker.md) + [Distributed Locking](features/distributed-locking.md)
3. **Need encryption?** See [Zero-Knowledge Encryption](features/zero-knowledge-encryption.md)
4. **Want metrics?** Check out [Prometheus Metrics](features/prometheus-metrics.md)
5. **Performance critical?** Review [Serializer Guide](serializers/README.md)

## See Also

- [Performance Guide](performance.md) - Benchmark data and latency characteristics
- [Data Flow Architecture](data-flow-architecture.md) - System design and component breakdown
- [Getting Started Guide](getting-started.md) - Progressive feature disclosure
- [API Reference](api-reference.md) - Complete decorator documentation

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](README.md)**

</div>
