# cachekit

[![PyPI Version][pypi-badge]][pypi-url] [![Python Versions][python-badge]][pypi-url] [![codecov][codecov-badge]][codecov-url] [![License: MIT][license-badge]][license-url]

> **Caching for Python, TypeScript and Rust, with opt-in zero-knowledge encryption, circuit breakers and stampede protection.**

Backend-agnostic caching with intent-based decorators — circuit breaker, distributed locking, Prometheus metrics, and optional zero-knowledge encryption on a Rust-powered core; zero config to start, any backend when you scale.

> [!NOTE]
> **Status: beta** — This SDK is open source and in beta ahead of 1.0. APIs are stabilising; minor breaking changes may still occur between 0.x releases. CacheKit Cloud, the hosted service, is in closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io).
>
> 🐛 **Found a bug or a rough edge?** Please [open an issue][issues-url] — your feedback directly shapes the path to 1.0.

---

## Requirements

| Component | Version |
|:----------|:--------|
| Python | 3.11+ |

---

## Installation

```bash
pip install cachekit
```

Or with [uv][uv-url] (recommended):

```bash
uv add cachekit
```

---

## Quick start

With nothing configured, `@cache` caches in L1, in process, like `lru_cache`: no backend,
no connection attempt, no warning.

```python
from cachekit import cache

@cache  # nothing configured: L1-only, per process
def expensive_api_call(user_id: int):
    return fetch_user_data(user_id)
```

An L1-only cache is not shared between processes, holds values by reference, and is chosen
at the function's first call, so configure a backend before then.

---

## Features

**Simple to use, works out of the box.**

```python
from cachekit import cache

@cache
def expensive_function():
    return fetch_data()
```

With nothing configured, that plain `@cache` caches in process memory (L1) only: no backend,
no distributed lock, no encryption. Configure a backend and pick a [preset](#intent-presets),
and you get:

| Feature | Description |
|:--------|:------------|
| **Circuit breaker** | Prevents cascading failures |
| **Distributed locking** | Multi-pod safety (async functions, on a backend that supports it) |
| **Prometheus metrics** | Built-in observability |
| **MessagePack serialization** | Efficient with optional compression |
| **Zero-knowledge encryption** | Client-side AES-256-GCM, opt-in (`@cache.secure`) |

### Smart serialization

| Serializer | Speed | Use Case |
|:-----------|:-----:|:---------|
| **StandardSerializer** | ★★★★☆ | General Python types; not NumPy arrays or pandas objects |
| **OrjsonSerializer** | ★★★★★ | JSON APIs — requires `cachekit[json]` |
| **ArrowSerializer** | — | pandas DataFrames (columnar, exact round trip) |
| **+ Encryption** | ★★★★☆ | Any serializer above, AES-256-GCM encrypted: `@cache.secure(master_key=..., serializer=...)` |

<details>
<summary><strong>Serializer Examples</strong></summary>

```python
from cachekit.serializers import OrjsonSerializer, ArrowSerializer

# Fast JSON for API responses
@cache.production(serializer=OrjsonSerializer())
def get_api_response(endpoint: str):
    return {"status": "success", "data": fetch_api(endpoint)}

# Columnar DataFrames (Arrow IPC, zstd-compressed by default)
@cache(serializer=ArrowSerializer())
def get_large_dataset(date: str):
    return pd.read_csv(f"data/{date}.csv")
```

Encrypted DataFrames go through `@cache.secure`, which takes any serializer whose class declares `cross_sdk_compatible = True` ([details](docs/serializers/encryption.md#composability)). A file backend keeps this example self-contained; production uses Redis or CacheKit Cloud:

```python
import tempfile
from cachekit.backends.file import FileBackend, FileBackendConfig
from cachekit.serializers import ArrowSerializer

calls = 0

@cache.secure(
    master_key=secret_key,
    serializer=ArrowSerializer(),
    backend=FileBackend(FileBackendConfig(cache_dir=tempfile.mkdtemp())),
)
def get_patient_data(hospital_id: int):
    global calls
    calls += 1
    return pd.DataFrame({"hospital_id": [hospital_id], "patients": [42]})

get_patient_data(7)
get_patient_data(7)  # second call is served from the encrypted cache
assert calls == 1
```

</details>

### Integrity checking

> [!IMPORTANT]
> Serializers detect corrupted entries with an xxHash3-64 checksum. It is on by default. `@cache.minimal` and `@cache.test` turn it off where the serializer allows it (`ArrowSerializer` always checks); `@cache.secure` refuses to turn it off.

Each checksum is an 8-byte digest, plus one pass over the payload on each write and read. What `enable_integrity_checking=False` changes depends on the serializer, and for `AutoSerializer` on the value:

| Serializer | Checking on (default) | Checking off |
|:-----------|:----------------------|:-------------|
| `StandardSerializer`, and `AutoSerializer` for values other than the two below | MessagePack in an LZ4 envelope that carries the checksum | Plain MessagePack: no checksum, no LZ4 |
| `AutoSerializer`, NumPy arrays | The checksum, then the raw array bytes (never compressed) | The raw array bytes |
| `AutoSerializer`, pandas DataFrames with pyarrow installed, and `ArrowSerializer` | The checksum, then the Arrow IPC data | No change: Arrow always checks |
| `OrjsonSerializer` | The checksum, then the JSON | Plain JSON |

Where the switch drops the LZ4 envelope, an entry gets larger only when LZ4 saved more than the envelope's overhead of about 25 to 30 bytes; otherwise it stays the same size or gets smaller. Measure on your own payloads before you trade that.

---

## Intent presets

cachekit provides **preset configurations** for different use cases:

```python
# Speed-critical: trading, gaming, real-time
@cache.minimal
def get_price(symbol: str):
    return fetch_price(symbol)

# Reliability-critical: payments, APIs
@cache.production
def process_payment(amount):
    return payment_gateway.charge(amount)

# Security-critical: PII, medical, financial (needs a key: master_key= or CACHEKIT_MASTER_KEY)
@cache.secure(master_key=secret_key)
def get_user_profile(user_id: int):
    return db.fetch_user(user_id)
```

Setting `CACHEKIT_MASTER_KEY` instead of passing `master_key=` means every preset except
`@cache.secure` and `@cache.local` must state its intent (`encryption=False` for plaintext), or it raises
`ConfigurationError` at decoration: the key is a key source, never an on switch.

| Feature | `@cache.minimal` | `@cache.dev` | `@cache.test` | `@cache.production` | `@cache.secure` |
|:--------|:----------------:|:------------:|:-------------:|:-------------------:|:---------------:|
| Default TTL | 300 s | 300 s | 300 s | 600 s | 600 s |
| Circuit Breaker | - | ✅ | - | ✅ | ✅ |
| Backpressure | ✅ | ✅ | - | ✅ | ✅ |
| Integrity Checking | - | ✅ | - | ✅ | ✅ 🔒 |
| Encryption | - | - | - | - | ✅ Required |
| L1 SWR (L1-only mode) | - | ✅ | - | ✅ | - |
| Prometheus Metrics¹ | - | -¹ | - | ✅ | ✅ |
| Structured Logging | - | ✅ | - | ✅ | ✅ |
| Backend unreachable² | Function runs, no error | Function runs, no error | Function runs, no error | Function runs, no error | Function runs, no error |
| **Use Case** | High throughput | Local debugging | Deterministic tests | Production reliability | Compliance/security |

> ¹ A preset with a ✅ records `get` and `set` operations only when it has a backend: in L1-only mode it records none. `@cache.dev` records none of them: it sets `enable_prometheus_metrics=False`. Every preset still records the [series that ignore `MonitoringConfig`](docs/features/prometheus-metrics.md#series-that-ignore-monitoringconfig), such as `circuit_breaker_state`. See [Which Decorators Record](docs/features/prometheus-metrics.md#which-decorators-record).
>
> ² A backend that is down or unreachable never raises to the caller, on any preset (`@cache.io` included): the call logs the failure and runs your function. What gets cached meanwhile is in [Connection Errors](docs/error-codes.md#connection-errors).
>
> 🔒 `@cache.secure` forces `integrity_checking=True` — passing `integrity_checking=False` raises `ConfigurationError` at decoration, including as an override next to `config=DecoratorConfig.secure(...)`. Its encryption is fixed the same way: `encryption=` raises `ConfigurationError` on `@cache.secure` and next to `config=DecoratorConfig.secure(...)`, so pass `fail_closed=` and the other encryption options to the preset itself. `@cache.secure` also rejects `config=`; the RORO form is `@cache(config=DecoratorConfig.secure(...))`.
>
> **Default TTL** follows the cross-SDK [intent-preset spec](https://github.com/cachekit-io/protocol/blob/main/spec/intent-presets.md#default-ttl) (`@cache.io` 3600 s) — the same numbers as cachekit-rs and cachekit-ts. `ttl=` overrides it; `ttl=None` is the explicit no-TTL opt-in: never-expire on Redis, Memcached and File, while CachekitIO stores the entry for your plan's maximum TTL and keeps it forever only on a plan without a maximum, or where none applied when the entry was written ([details](docs/configuration.md#intent-presets), [plan maximums](docs/backends/cachekitio.md#ttl-range-and-plan-maximum)).
>
> **Cross-process L1 eviction** is not a preset feature: every preset's `invalidate_cache()` deletes from L1 and L2 alike, and evicting other processes' L1 copies is one process-wide opt-in, `CACHEKIT_INVALIDATION_LISTENER_ENABLED` ([L1 invalidation](docs/features/l1-invalidation.md#cross-process-l1-eviction)).
>
> **L1 SWR** (within-TTL background refresh) runs only in L1-only mode (`backend=None`) — with a backend configured it has no effect. `@cache.io` additionally ships past-TTL SWR via `stale_ttl` ([docs](docs/configuration.md#stale-while-revalidate-stale_ttl)).
>
> **`@cache.io()`** mirrors `@cache.production` (full reliability + observability) but routes to CacheKit Cloud instead of Redis. **`@cache.local()`** is a Python-only, SDK-local preset: a separate in-process path backed by `ObjectCache` (raw object references, entry-count LRU, no serialization) — the reliability and encryption features listed above do not apply to it.

<details>
<summary><strong>Additional Presets: <code>@cache.dev</code> and <code>@cache.test</code></strong></summary>

`@cache.dev` and `@cache.test` are Python-only, SDK-local presets. See the comparison table above for the exact feature set of each preset.

```python
# Development: verbose logging, integrity checks on, no cache-operation Prometheus series
@cache.dev
def debug_expensive_call():
    return complex_computation()

# Testing: deterministic, all protections off (no circuit breaker, no backpressure)
@cache.test
def test_cached_function():
    return fixed_test_value()
```

</details>

---

## Configuration

### Environment variables

```bash
# Backend selection: set exactly ONE of CACHEKIT_REDIS_URL, CACHEKIT_API_KEY,
# CACHEKIT_MEMCACHED_SERVERS, CACHEKIT_FILE_CACHE_DIR, CACHEKIT_GCS_BUCKET, CACHEKIT_S3_BUCKET. Two or more is a ConfigurationError at
# first call, and decorators relying on env auto-detection run uncached (docs/backends/README.md).
# REDIS_URL is only a fallback and never conflicts. With none of them set, decorators cache
# L1-only, in process (encrypted decorators still use localhost Redis; interop decorators refuse
# any Redis resolved here, which is tenant-prefixed, and need backend=RedisBackend()).

# Redis Connection (priority: CACHEKIT_REDIS_URL > REDIS_URL)
CACHEKIT_REDIS_URL="redis://localhost:6379"  # Primary (preferred)
REDIS_URL="redis://localhost:6379"           # Fallback

# CacheKit Cloud backend (closed beta: join the waitlist at https://dash.cachekit.io)
# For @cache.io() next to Redis, pass api_key= from your secret store instead.
# CACHEKIT_API_KEY="your-api-key"  # pragma: allowlist secret
CACHEKIT_API_URL="https://api.cachekit.io"  # Default CacheKit Cloud endpoint

# Memcached Backend (optional: pip install cachekit[memcached])
# CACHEKIT_MEMCACHED_SERVERS='["mc1:11211", "mc2:11211"]'  # Default: 127.0.0.1:11211
CACHEKIT_MEMCACHED_CONNECT_TIMEOUT=2.0                   # Default: 2.0 seconds
CACHEKIT_MEMCACHED_TIMEOUT=1.0                            # Default: 1.0 seconds
CACHEKIT_MEMCACHED_KEY_PREFIX="myapp:"                    # Default: "" (none)

# Google Cloud Storage Backend (optional: pip install cachekit[gcs]; Application Default Credentials)
# CACHEKIT_GCS_BUCKET="my-cache-bucket"                   # Required to select it
CACHEKIT_GCS_PREFIX="cachekit/"                           # Default: "" (bucket root)
CACHEKIT_GCS_TIMEOUT=10.0                                 # Default: 10.0 seconds

# S3 Backend (optional: pip install cachekit[s3]; boto3's default credential chain)
# CACHEKIT_S3_BUCKET="my-cache-bucket"                    # Required to select it
CACHEKIT_S3_PREFIX="cachekit/"                            # Default: "" (bucket root)
CACHEKIT_S3_REGION="eu-west-2"                            # Default: none (boto3's own lookup)
# CACHEKIT_S3_ENDPOINT_URL="https://s3.example.com"       # Default: none (AWS S3); set for an S3-compatible store
CACHEKIT_S3_TIMEOUT=10.0                                  # Default: 10.0 seconds

# Optional Configuration
CACHEKIT_MAX_VALUE_SIZE=104857600
CACHEKIT_ARROW_COMPRESSION=zstd
```

---

## Backends

cachekit exposes one decorator API over a pluggable backend abstraction. Pick the
backend that fits your infrastructure — they're peers behind the same `@cache` API:

| Backend | Best for | Select with |
|---------|----------|-------------|
| Redis | Self-hosted, full control | `REDIS_URL` / `CACHEKIT_REDIS_URL` |
| CacheKit Cloud | Managed, zero-ops (closed beta) | `CACHEKIT_API_KEY` |
| Memcached | High-throughput, existing infra | `CACHEKIT_MEMCACHED_SERVERS` |
| Google Cloud Storage | Durable results on Cloud Run and jobs, no server | `CACHEKIT_GCS_BUCKET` |
| S3 | Durable results on Lambda, ECS tasks and batch jobs, no server; or an S3-compatible store | `CACHEKIT_S3_BUCKET` |
| File / L1-only | Local dev, tests, no external deps | `CACHEKIT_FILE_CACHE_DIR` / nothing (or `backend=None`) |

```bash
# Run Redis locally or use your existing infrastructure
export REDIS_URL="redis://localhost:6379"
```

```python
from cachekit import cache

@cache  # REDIS_URL set: L1 + Redis, shared across processes
def expensive_api_call(user_id: int):
    return fetch_user_data(user_id)
```

> [!WARNING]
> With nothing configured, `@cache` never connects to `redis://localhost:6379`. To use that
> Redis, set `REDIS_URL=redis://localhost:6379` (or `CACHEKIT_REDIS_URL`); upgraders, see the
> [CHANGELOG](CHANGELOG.md). `@cache.secure`
> and `encryption=True` still need a backend and still fall back to localhost Redis; see
> [Backend Resolution Priority](docs/backends/README.md#backend-resolution-priority). `interop=`
> refuses that Redis, and any Redis resolved without `backend=`, because it prefixes keys with the
> tenant: pass `backend=RedisBackend()` ([Interop Mode](docs/features/interop-mode.md)).

### More backends

<details>
<summary><strong>CacheKit Cloud — Managed (Closed Beta)</strong></summary>

```python notest
import os
from cachekit import cache

# Set your CacheKit Cloud API key
# export CACHEKIT_API_KEY="your-api-key"  # pragma: allowlist secret

@cache.io()  # Uses the CacheKit Cloud backend — no Redis to manage
def expensive_api_call(user_id: int):
    return fetch_user_data(user_id)
```

*CacheKit Cloud is in closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io).*

During the beta the backend reports hit counts and L1 hit latency to CacheKit Cloud by default; `CACHEKIT_TELEMETRY=false` turns that off ([Telemetry](docs/backends/cachekitio.md#telemetry)).

How fresh a CacheKit Cloud read is, and how long a deleted project's data stays readable: [Consistency and Deletion](https://docs.cachekit.io/concepts/consistency/).

</details>

<details>
<summary><strong>Memcached — Optional</strong></summary>

```python notest
from cachekit import cache
from cachekit.backends.memcached import MemcachedBackend

# pip install cachekit[memcached]

backend = MemcachedBackend()  # Defaults to 127.0.0.1:11211

@cache(backend=backend)
def expensive_api_call(user_id: int):
    return fetch_user_data(user_id)
```

*Requires: `pip install cachekit[memcached]` or `uv add cachekit[memcached]`*

</details>

<details>
<summary><strong>Google Cloud Storage — Optional</strong></summary>

```python notest
from cachekit import cache
from cachekit.backends.gcs import GCSBackend, GCSBackendConfig

# pip install cachekit[gcs]

backend = GCSBackend(GCSBackendConfig(bucket="my-cache-bucket"))  # Application Default Credentials

@cache(backend=backend, ttl=3600)
def expensive_api_call(user_id: int):
    return fetch_user_data(user_id)
```

One object per entry, in the file backend's format. See [Google Cloud Storage Backend](docs/backends/gcs.md) for IAM and the bucket lifecycle rule.

*Requires: `pip install cachekit[gcs]` or `uv add cachekit[gcs]`*

</details>

<details>
<summary><strong>S3 — Optional</strong></summary>

```python notest
from cachekit import cache
from cachekit.backends.s3 import S3Backend, S3BackendConfig

# pip install cachekit[s3]

backend = S3Backend(S3BackendConfig(bucket="my-cache-bucket"))  # boto3's default credential chain

@cache(backend=backend, ttl=3600)
def expensive_api_call(user_id: int):
    return fetch_user_data(user_id)
```

One object per entry, in the file backend's format, in Amazon S3 or an S3-compatible store (`endpoint_url`). Cloudflare R2 is a tested one: see [Cloudflare R2](docs/backends/s3.md#cloudflare-r2). See [S3 Backend](docs/backends/s3.md) for IAM and the bucket lifecycle rule.

*Requires: `pip install cachekit[s3]` or `uv add cachekit[s3]`*

</details>

> **CacheKit Cloud (Closed Beta)**
> Managed caching with zero infrastructure. L1+L2 caching, circuit breaker, and automatic failover — no Redis to manage.
> *CacheKit Cloud is in closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io).*

---

## Encryption

> [!CAUTION]
> When handling PII, medical, or financial data, always use `@cache.secure` to enforce encryption.

**Key rotation**: keep a retiring key readable with
`CACHEKIT_PREVIOUS_MASTER_KEYS` (comma-separated hex, max 3 decrypt-only keys)
while new writes use `CACHEKIT_MASTER_KEY`. A one-deploy key swap is not
zero-miss; follow the [key rotation
runbook](https://docs.cachekit.io/concepts/key-rotation/), including its Before
You Rotate checks. CK-framed entries are selected by exact key fingerprint —
never trial decryption; Interop-mode entries carry no CK frame and attempt
keyring keys sequentially instead.

### Security tooling

cachekit employs comprehensive security tooling:

- **Dependency Security**: cargo-deny for license compliance + cargo-audit for RustSec scanning
- **Formal Verification**: Kani proves correctness of compression, checksums, encryption
- **Runtime Analysis**: Miri + sanitizers for memory safety
- **Fuzzing**: Coverage-guided testing with >80% code coverage
- **Zero CVEs**: Continuous vulnerability scanning

See [SECURITY.md][security-url] for vulnerability reporting and detailed documentation.

---

## Reliability

- Circuit breaker with graceful degradation
- Connection pooling with thread affinity
- The CacheKit Cloud backend keeps idle connections pooled until the server closes them, with TCP keepalive probes, so a request after a pause skips a new TLS handshake
- Distributed locking guards against cache stampedes across pods, best effort (async functions, on a backend that supports it)
- Pluggable backend abstraction (Redis, CacheKit Cloud, File, Memcached, Google Cloud Storage, S3, custom)
- Untrusted-decode bounds: nesting depth and header-declared allocation are capped on every cache read (a forged entry is a bounded cache miss), verified against the protocol's shared [`decode-bounds.json`](https://github.com/cachekit-io/protocol/blob/42ea601f3c1656df0a06904afa2406604f43f57d/test-vectors/decode-bounds.json) vectors

> [!NOTE]
> All reliability features are **enabled by default** with `@cache.production`. Use `@cache.minimal` to disable them for maximum throughput.

---

## Observability

- **Per-function statistics** - `cache_info()` on every decorated function, modelled on `functools.lru_cache`
- **Prometheus metrics** - Recorded by default by a decorator with a backend (your app owns exposition)
- **Structured logging** - Context-aware, per-operation fields
- **Health checks** - Comprehensive status endpoints

Every decorated function exposes `cache_info()`, returning a `CacheInfo` named tuple with
hit/miss counts, the L1/L2 split, and average backend latency:

```python
@cache()
def get_score(x):
    return x ** 2

get_score(2)
get_score(2)  # served from cache

info = get_score.cache_info()
# CacheInfo has 9 fields: hits, misses, l1_hits, l2_hits, maxsize,
# currsize, l2_avg_latency_ms, last_operation_at, session_id
assert (info.hits, info.misses) == (1, 1)  # the second call was a hit
assert info.l1_hits + info.l2_hits == info.hits  # every hit is L1 or L2
```

`maxsize` and `currsize` are always `None` (the cache lives in an external store, not a
bounded in-process dict); they exist only for `lru_cache` API parity. See the
[API Reference](docs/api-reference.md#per-function-statistics-via-cache_info) for the full
field reference and a sample stats endpoint, and the
[Prometheus Metrics guide](docs/features/prometheus-metrics.md) for metric names and
exposition setup.

<details>
<summary><strong>Thread Safety Details</strong></summary>

**Free-threaded CPython (3.15t, 3.14t):** the core suites run green on
free-threaded 3.14 and 3.15 with the GIL verified disabled (CI job
`test-freethreaded`), and the Rust extension declares free-threaded safety
(`gil_used = false`). **3.15t has a wheel**:
the 3.15+ wheel is `abi3t`, so it installs on 3.15t without a Rust toolchain
([with a recent pip or uv](docs/free-threading.md#cpython-315-one-abi3t-wheel)). **3.14t is tested
but has no wheel** (it builds from source). Free-threaded builds are not
officially supported yet — blocked upstream on
orjson (no free-threaded wheels) and hiredis (re-enables the GIL on import;
cachekit loads redis-py only for its Redis backend, and keeps hiredis out there,
so redis-py uses its pure-Python parser). See
[measured performance results](docs/free-threading.md#measured-performance) and the
full concurrency audit: [docs/free-threading.md](docs/free-threading.md).

**Per-Function Statistics:**
- Statistics tracked per function identity (`module.qualname`), shared across all calls and across re-decorations of the same function
- Thread-safe: every count is exact (L1 hits on an atomic counter, everything else under an RLock), and all methods are safe for concurrent access
- Fork-safe: a forked child starts with zeroed counters and its own session ID

```python
from concurrent.futures import ThreadPoolExecutor

@cache()
def expensive_func(x):
    return x ** 2

# All threads share same stats
with ThreadPoolExecutor(max_workers=10) as executor:
    results = list(executor.map(expensive_func, range(100)))

info = expensive_func.cache_info()
# CacheInfo(hits=..., misses=..., l1_hits=..., l2_hits=...,
#           maxsize=None, currsize=None, l2_avg_latency_ms=...,
#           last_operation_at=..., session_id=...)
```

</details>

---

## Performance

What a call costs inside your process, from the wall-clock guards in `tests/performance/` run on a GitHub-hosted `ubuntu-latest` runner (AMD EPYC 7763, 4 vCPUs) with CPython 3.14.7. Each figure is the mean of five run medians with its 95% band. The two L1-only rows come from [a later run](https://github.com/cachekit-io/cachekit-py/actions/runs/41210621694) on the same CPU model and Python as the other two.

| Path | Time per call |
|:-----|--------------:|
| `@cache(backend=None)` L1 hit, 100-user nested dict (23.5 KB as MessagePack) | 0.341 ± 0.001 µs |
| `@cache(backend=None)` L1 hit, 10K-row DataFrame | 0.34 ± 0.00 µs |
| L1 hit with an L2 backend configured, same dict | 284 ± 2 µs |
| Redis L2 hit with L1 disabled, same dict, Redis in a container on the same machine | 539 ± 3 µs |

- With no backend, L1 keeps the returned object itself, whatever the payload's size, and a repeat call with a few short scalar arguments is answered by one call into the Rust extension that takes no lock ([which calls](https://github.com/cachekit-io/cachekit-py/blob/main/docs/performance.md#decorator--l1-hit-hot-path)). Any other call builds its key every time, as does every call to a function with a backend.
- With an L2 backend, L1 holds the serialized bytes and every hit deserializes them: for this dict, about 830 times the L1-only hit. This run predates the Rust decode every such hit now runs, which bounds and decodes the MessagePack in one pass at about half the instructions. Encryption adds a decrypt to each such hit; this run measured the difference at 9.3 ± 1.0 µs.
- An L2 hit adds the backend's round trip. A Redis on another machine adds its network latency to the last row.

Hosted runners come with other CPU models too: in a run of an earlier commit, an EPYC 9V45 runner took about half as long on every row, and other machines give other figures. The [Performance Guide](https://github.com/cachekit-io/cachekit-py/blob/main/docs/performance.md#github-hosted-runner) names the guard behind each figure and how to run it, and the repository's `Bench` workflow repeats the run.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                        Application                          │
├─────────────────────────────────────────────────────────────┤
│                     @cache Decorator                        │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │   Circuit   │  │  Adaptive   │  │    Distributed      │  │
│  │   Breaker   │  │  Timeouts   │  │      Locking        │  │
│  └─────────────┘  └─────────────┘  └─────────────────────┘  │
├─────────────────────────────────────────────────────────────┤
│  L1 Cache (In-Memory)  │  L2 Cache (Pluggable Backend)      │
│       in-process       │  Redis / CacheKit Cloud / File /   │
│                        │  Memcached: one backend round trip │
├─────────────────────────────────────────────────────────────┤
│                    Rust Core (PyO3)                         │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────┐  │
│  │    LZ4      │  │  xxHash3    │  │    AES-256-GCM      │  │
│  │ Compression │  │  Checksums  │  │    Encryption       │  │
│  └─────────────┘  └─────────────┘  └─────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

> [!TIP]
> **Building in Rust?** The core compression, checksums, and encryption are available as a standalone crate: [`cachekit-core`](https://crates.io/crates/cachekit-core) [![Crates.io](https://img.shields.io/crates/v/cachekit-core.svg)](https://crates.io/crates/cachekit-core)

---

## Documentation

The canonical CacheKit Python docs are at [docs.cachekit.io](https://docs.cachekit.io/python/quickstart/):

> [!NOTE]
> docs.cachekit.io is not live yet, so the site links below do not resolve. Until it is, start with the guides [in this repository](#in-this-repository).

- [Python Quickstart](https://docs.cachekit.io/python/quickstart/)
- Guides: [Caching DataFrames and Arrays](https://docs.cachekit.io/python/guides/data-science/) · [Caching in a FastAPI App](https://docs.cachekit.io/python/guides/fastapi/)
- Reference: [Backends](https://docs.cachekit.io/python/reference/backends/) · [Configuration](https://docs.cachekit.io/python/reference/configuration/) · [Decorators](https://docs.cachekit.io/python/reference/decorators/) · [Deployment](https://docs.cachekit.io/python/reference/deployment/) · [Metrics](https://docs.cachekit.io/python/reference/metrics/) · [Reliability](https://docs.cachekit.io/python/reference/reliability/) · [Serializers](https://docs.cachekit.io/python/reference/serializers/)
- [Protocol spec](https://github.com/cachekit-io/protocol): the cross-SDK cache-key format, wire format, encryption and test vectors

### In this repository

#### Start here

| Guide | Description |
|:------|:------------|
| [Comparison Guide][comparison-url] | How cachekit compares to lru_cache, aiocache, cachetools |
| [Getting Started][getting-started-url] | Progressive tutorial from basics to advanced |
| [API Reference][api-reference-url] | Complete API documentation |
| [Skyline (live example)][skyline-url] | Canonical example project: this SDK ingests the Bluesky firehose and writes the analytics entries a TypeScript edge Worker serves live, on one shared interop namespace |

#### Feature deep dives

| Feature | Description |
|:--------|:------------|
| [Serializer Guide][serializer-guide-url] | ArrowSerializer vs StandardSerializer benchmarks |
| [Circuit Breaker][circuit-breaker-url] | Prevent cascading failures |
| [Distributed Locking][distributed-locking-url] | Cache stampede prevention |
| [Prometheus Metrics][prometheus-url] | Built-in observability |
| [Zero-Knowledge Encryption][encryption-url] | Client-side security |
| [Interop Mode][interop-url] | Cross-SDK cache sharing with cachekit-ts/rs |
| [L1 Invalidation & SWR][l1-invalidation-url] | Invalidation scope (incl. cross-process whole-function on tenant-scoped Redis from the environment or `RedisBackendProvider`), opt-in cross-process L1 eviction, stale-while-revalidate |
| [Reference Caching][reference-caching-url] | `@cache.local()` for non-serializable objects |
| [Rust Serialization][rust-serialization-url] | ByteStorage layer: LZ4, xxHash3, AES-256-GCM |
| [SSRF Protection][ssrf-url] | URL allowlisting for the CacheKit Cloud backend |
| [Write-Behind][write-behind-url] | Opt-in `write_behind=True`: a miss returns before its L2 write lands |

---

## Contributing

See [CONTRIBUTING.md][contributing-url] for full development guidelines.

---

## License

MIT License - see [LICENSE][license-file-url] for details.

<!-- Reference Links -->
[pypi-badge]: https://img.shields.io/pypi/v/cachekit.svg
[python-badge]: https://img.shields.io/pypi/pyversions/cachekit.svg
[license-badge]: https://img.shields.io/badge/License-MIT-yellow.svg
[pypi-url]: https://pypi.org/project/cachekit/
[license-url]: https://opensource.org/licenses/MIT
[uv-url]: https://github.com/astral-sh/uv
[security-url]: SECURITY.md
[comparison-url]: docs/comparison.md
[skyline-url]: https://github.com/cachekit-io/bluesky-thinking
[getting-started-url]: docs/getting-started.md
[api-reference-url]: docs/api-reference.md
[serializer-guide-url]: docs/serializers/README.md
[circuit-breaker-url]: docs/features/circuit-breaker.md
[distributed-locking-url]: docs/features/distributed-locking.md
[prometheus-url]: docs/features/prometheus-metrics.md
[encryption-url]: docs/features/zero-knowledge-encryption.md
[interop-url]: docs/features/interop-mode.md
[l1-invalidation-url]: docs/features/l1-invalidation.md
[reference-caching-url]: docs/features/reference-caching.md
[rust-serialization-url]: docs/features/rust-serialization.md
[ssrf-url]: docs/features/ssrf-protection.md
[write-behind-url]: docs/features/write-behind.md
[contributing-url]: CONTRIBUTING.md
[license-file-url]: LICENSE
[issues-url]: https://github.com/cachekit-io/cachekit-py/issues
[codecov-badge]: https://codecov.io/github/cachekit-io/cachekit-py/graph/badge.svg
[codecov-url]: https://codecov.io/github/cachekit-io/cachekit-py
