**[Home](README.md)** › **Configuration Guide**

# Configuration Guide

> **Configure cachekit through environment variables and decorator parameters**

> [!NOTE]
> This is the canonical reference for all cachekit environment variables.

---

## Backend Options

cachekit supports six backends. Pick the one that fits your infrastructure:

| Backend | Best For | Required Config |
|---------|----------|----------------|
| Redis | Self-hosted, full control | `CACHEKIT_REDIS_URL` |
| CacheKit Cloud | Managed, zero-ops | `CACHEKIT_API_KEY` |
| File | Local dev, testing | None |
| Memcached | High-throughput, existing infra | `CACHEKIT_MEMCACHED_SERVERS` |
| Google Cloud Storage | Durable results on Cloud Run and jobs, no server | `CACHEKIT_GCS_BUCKET` |
| S3 | Durable results on Lambda, ECS tasks and batch jobs, no server; or an S3-compatible store | `CACHEKIT_S3_BUCKET` |

`@cache` picks its backend from env vars at a function's first call; with nothing configured it caches L1-only, in process, and connects to nothing ([details](backends/README.md#4-nothing-configured-l1-only)). CacheKit Cloud is a managed alternative (currently in closed beta). File backend is intended for local development and testing only. Memcached is an optional backend (`pip install cachekit[memcached]`), and so are Google Cloud Storage (`pip install cachekit[gcs]`) and S3 (`pip install cachekit[s3]`).

### Redis Backend

For self-hosted Redis infrastructure:

**Usage:**
```python
from cachekit import cache

@cache  # Redis when CACHEKIT_REDIS_URL or REDIS_URL is set
def fetch_data():
    return expensive_computation()
```

**Configuration:** See [Redis Environment Variables](#redis-connection-for-redisbackendconfig) below.

### CacheKit Cloud Backend

> *CacheKit Cloud is in closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io)*

Zero-ops managed caching via the CacheKit Cloud API. No Redis to provision or maintain.

**Configuration:** See [CacheKit Cloud Configuration](#cachekit-cloud-configuration) below.

### File Backend

File-based cache for local development and testing. No external services required.

**Configuration:** See the [File Backend](#file-backend-environment-variables) section below.

### Memcached Backend

> Requires: `pip install cachekit[memcached]`

High-throughput in-memory caching with consistent hashing across multiple servers.

**Configuration:** See the [Memcached Backend](#memcached-backend-environment-variables) section below.

### Google Cloud Storage Backend

> Requires: `pip install cachekit[gcs]`

One object per cache entry in a GCS bucket, authenticated with Application Default Credentials. See [Google Cloud Storage Backend](backends/gcs.md) for IAM and the bucket lifecycle rule.

**Configuration:** See the [Google Cloud Storage Backend](#google-cloud-storage-backend-environment-variables) section below.

### S3 Backend

> Requires: `pip install cachekit[s3]`

One object per cache entry in an Amazon S3 bucket, or in an S3-compatible store named with `endpoint_url`, authenticated through boto3's default credential chain. See [S3 Backend](backends/s3.md) for IAM and the bucket lifecycle rule.

**Configuration:** See the [S3 Backend](#s3-backend-environment-variables) section below.

---

## Environment Variables

### Redis Connection (for RedisBackendConfig)

Configure the Redis backend (`RedisBackendConfig`) through environment variables:

```bash
# Redis Connection
CACHEKIT_REDIS_URL=redis://localhost:6379/0
CACHEKIT_CONNECTION_POOL_SIZE=50  # default 50; a full pool waits CACHEKIT_SOCKET_TIMEOUT for a connection
CACHEKIT_SOCKET_TIMEOUT=1.0
CACHEKIT_SOCKET_CONNECT_TIMEOUT=1.0

# Cache Behavior (TTL is per preset / per decorator, never process-wide — see Intent Presets)
CACHEKIT_MAX_VALUE_SIZE=104857600
CACHEKIT_ARROW_COMPRESSION=zstd

# Master key for @cache.secure / encryption=True — a key source, not a switch.
# With it set, every preset except @cache.secure and @cache.local must state its intent:
# one with no encryption intent raises ConfigurationError at decoration (use encryption=False
# for plaintext).
CACHEKIT_MASTER_KEY=<64-hex-char-key; use exactly 32 bytes>
# Key rotation: decrypt-only previous master keys (comma-separated hex, max 3,
# same per-key requirements as CACHEKIT_MASTER_KEY). Entries written under a
# listed key stay readable through the rotation window; writes always use
# CACHEKIT_MASTER_KEY. More than 3 keys, or the current master key re-appearing
# in this list, is rejected at load (a master_key= on an encrypting cache: when it is built).
CACHEKIT_PREVIOUS_MASTER_KEYS=<old-key-hex>,<older-key-hex>
# Fail closed on decrypt authentication failures (default: false = fail open/recompute).
# When true, AES-GCM auth failures and key-fingerprint mismatches raise
# DecryptionAuthenticationError to the caller instead of silently recomputing.
# Per-decorator fail_closed=True/False overrides this fleet-wide default.
CACHEKIT_ENCRYPTION_FAIL_CLOSED=false
# Single-tenant encryption tenant (default: unset = the protocol literal "default").
# Must parse as a UUID, or `import cachekit` fails, as for any malformed CACHEKIT_ variable,
# even in a process that never encrypts. The error names the setting
# (`deployment_uuid must be a valid UUID`), never the value.
CACHEKIT_DEPLOYMENT_UUID=<uuid>

# Fallback: REDIS_URL also supported (lower priority)
REDIS_URL=redis://localhost:6379/0

# Evict this process's L1 copies when another process invalidates them (default: false).
# Tenant-scoped Redis backend only; see the link below this block.
CACHEKIT_INVALIDATION_LISTENER_ENABLED=false

# Logging
LOG_LEVEL=INFO

# Performance Testing
REQUESTS_CA_BUNDLE=  # Unset to avoid SSL issues
```

`CACHEKIT_INVALIDATION_LISTENER_ENABLED` runs one invalidation listener per process; see [Cross-Process L1 Eviction](features/l1-invalidation.md#cross-process-l1-eviction) for what it does and what it needs from Redis.

---

## CacheKit Cloud Configuration

> *CacheKit Cloud is in closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io)*

Configure the CacheKit Cloud backend through environment variables. All fields use the `CACHEKIT_` prefix.

### CacheKit Cloud Environment Variables

```bash
# Required: API key for authentication (ck_live_... format)
CACHEKIT_API_KEY=ck_live_your_key_here

# Optional: API endpoint (default: https://api.cachekit.io)
CACHEKIT_API_URL=https://api.cachekit.io

# Optional: Request timeout in seconds (default: 5.0, must be > 0)
CACHEKIT_TIMEOUT=5.0

# Optional: HTTP connection pool size (default: 32, must be > 0)
# The same variable sizes the Redis pool, whose default is 50
CACHEKIT_CONNECTION_POOL_SIZE=32

# Optional: Turn telemetry off: false, 0, off or no (default: unset, which is on during the closed beta)
# Off here wins over CachekitIOBackend(telemetry=True). Read once, when the backend is constructed
CACHEKIT_TELEMETRY=false

# Optional: Allow custom API hostname - disables SSRF hostname allowlist (default: false)
# Only set to true when pointing at a private test server
CACHEKIT_ALLOW_CUSTOM_HOST=false
```

### `CachekitIOBackendConfig` Field Reference

| Variable | Type | Default | Required | Description |
|----------|------|---------|----------|-------------|
| `CACHEKIT_API_KEY` | `SecretStr` | — | Unless `api_key=` is passed | API key (`ck_live_...`) for authentication. Required from one source: this variable or the `api_key=` argument to `CachekitIOBackend` / `@cache.io` |
| `CACHEKIT_API_URL` | `str` | `https://api.cachekit.io` | No | API endpoint URL (must use HTTPS) |
| `CACHEKIT_TIMEOUT` | `float` | `5.0` | No | Per-request timeout in seconds |
| `CACHEKIT_CONNECTION_POOL_SIZE` | `int` | `32` | No | HTTP connections the backend's one pool keeps, shared by every thread and by async calls. Each concurrent request uses one (HTTP/1.1); a request that finds all in use opens a short-lived extra connection, and urllib3 logs a pool-full warning. The same variable sizes the Redis pool, whose default is 50 |
| `CACHEKIT_ALLOW_CUSTOM_HOST` | `bool` | `false` | No | Disable hostname allowlist (testing only) |
| `CACHEKIT_TELEMETRY` | on/off | unset (on) | No | `false`, `0`, `off` or `no` turns off the usage telemetry headers; `true`, `1`, `on` or `yes` leaves them on; an empty or blank value counts as unset (on); any other value is off. Off from this or from `CachekitIOBackend(telemetry=False)` wins. `CACHEKIT_TELEMETRY` is not bound to the `telemetry` field; the backend combines the two when it is constructed. The name matches in any case, like the other `CACHEKIT_*` variables. See [Telemetry](backends/cachekitio.md#telemetry) |

**Security notes:**
- `CACHEKIT_API_URL` must use HTTPS. HTTP is rejected at startup.
- Credentials in the URL (`user:password@`) are rejected: the API key is the only credential.
- Private/internal IP addresses are blocked (SSRF protection). This includes `10.x`, `172.16-31.x`, `192.168.x`, `127.x`, and link-local ranges.
- `CACHEKIT_ALLOW_CUSTOM_HOST=true` disables the hostname allowlist. Only use with trusted configuration (e.g., a local test server running over HTTPS with a self-signed cert).

### Using `@cache.io()`

```python notest
import os
from cachekit import cache

os.environ["CACHEKIT_API_KEY"] = "ck_live_your_key_here"

# All production-grade features enabled: L1, circuit breaker, monitoring
@cache.io(ttl=300)
def fetch_data(user_id: int):
    return expensive_api_call(user_id)
```

`@cache.io()` automatically creates a `CachekitIOBackend` from environment variables. It applies production-grade defaults (see the [intent preset table](#intent-presets) below).

### Stale-While-Revalidate (`stale_ttl`)

`@cache.io` supports past-TTL stale-while-revalidate ([protocol spec](https://github.com/cachekit-io/protocol/blob/main/spec/saas-api.md#stale-while-revalidate)): for a `stale_ttl`-second window after the fresh TTL lapses, the backend keeps serving the old value (flagged stale) and the SDK re-runs your function **in the background** — no request ever blocks on the recompute at a TTL boundary.

```python notest
from cachekit import cache

# Default: @cache.io enables SWR with stale_ttl = ttl.
@cache.io(ttl=300)
def build_index():
    return expensive_scan()

# Size the window explicitly, or pass stale_ttl=0 to opt out.
@cache.io(ttl=300, stale_ttl=900)
def report():
    return expensive_report()
```

Rules and behavior:

- Requires a positive `ttl`; `ttl + stale_ttl` is capped at 7,776,000 s (90 days, the protocol's TTL range). Violations raise `ConfigurationError` at decoration time. A plan whose [maximum TTL](backends/cachekitio.md#ttl-range-and-plan-maximum) is lower clamps the write server-side instead of rejecting it: the fresh TTL is kept first and the stale window gets what is left.
- **CacheKit Cloud only, known at decoration time** — `@cache.io` or an explicit `backend=CachekitIOBackend()`. Other backends have no read-side freshness signal and raise `ConfigurationError` if `stale_ttl` is set; so does a CacheKit Cloud backend resolved lazily from `CACHEKIT_API_KEY` under another preset (the remaining-freshness bound below still applies to its reads).
- Concurrent stale hits trigger at most one revalidation: per-process dedup plus (async functions) a non-blocking distributed lease on the backend's lock. Contested = serve stale, don't wait.
- At most 32 revalidations per decorated function run at once. A stale hit that finds the limit reached serves stale without revalidating, and a later hit retries. An async revalidation stranded on a stopped event loop (sync code that calls `loop.run_until_complete` and leaves the loop stopped, or closes it without cancelling its tasks) gives up its turn 30 seconds after it was scheduled and is cancelled, so a stale hit on another loop can revalidate that key again. If its loop resumes, it stores nothing, even when your function swallows the cancellation and returns. A write it had already sent before its loop stopped is not recalled, and can land after a newer revalidation's.
- A failed background recompute never reaches the caller: the entry keeps serving stale until its hard eviction bound, after which the next call takes the ordinary synchronous miss path. It logs a WARNING `SWR revalidation failed`, as does a revalidation skipped because the call's arguments cannot be deep-copied (`SWR revalidation skipped`) or one that could not be scheduled. It names the function by the same digest as the L1-only refresh WARNING. Each fires at most once a minute per function and carries the count since the last one; the occurrences in between log at DEBUG.
- The background recompute runs with a **snapshot of the caller's `contextvars`** (contextvar-based tenant extraction works), but outside the request otherwise — don't rely on other request-scoped resources (open sessions, connections) inside functions that enable SWR.
- Stale values are never written to the L1 in-memory cache, and stale reads still count as cache **hits** for metered-misses billing.
- On the CacheKit Cloud backend, every read (SWR-configured or not) also carries the server's remaining freshness (`X-CacheKit-Fresh-For`, [protocol spec](https://github.com/cachekit-io/protocol/blob/main/spec/saas-api.md#remaining-freshness)): an L2 hit backfilled into L1 lives at most `min(ttl, remaining)` locally (with `ttl=None`, L1's own 300-second default lifetime, capped by `remaining`), so a value read near the end of its server-side freshness window is never served fresh from L1 past the server's bound. Pre-signal servers omit the header and behavior is unchanged. The same bound applies to the copy a call keeps of a value it just wrote: the `PUT` response carries `X-CacheKit-Fresh-For` too, so that copy lives at most `min(ttl, fresh_for)` from the response (shorter when the server clamped the TTL to the plan maximum), a malformed or `0` value keeps no L1 copy, and an absent header leaves it at `ttl`.

### File Backend Environment Variables

```bash
# Directory for cache files (default: system temp dir + /cachekit)
CACHEKIT_FILE_CACHE_DIR=/tmp/cachekit

# Maximum total cache size in MB (default: 1024, range: 1-1,000,000)
CACHEKIT_FILE_MAX_SIZE_MB=1024

# Maximum single value size in MB (default: 100, max: 50% of MAX_SIZE_MB)
CACHEKIT_FILE_MAX_VALUE_MB=100

# Maximum number of cache entries (default: 10000, range: 100-1,000,000)
CACHEKIT_FILE_MAX_ENTRY_COUNT=10000
```

### Memcached Backend Environment Variables

> Requires: `pip install cachekit[memcached]` or `uv add cachekit[memcached]`

```bash
# Server list (JSON array format, default: ["127.0.0.1:11211"])
CACHEKIT_MEMCACHED_SERVERS='["mc1:11211", "mc2:11211"]'

# Timeouts
CACHEKIT_MEMCACHED_CONNECT_TIMEOUT=2.0    # Default: 2.0 seconds (range: 0.1-30.0)
CACHEKIT_MEMCACHED_TIMEOUT=1.0             # Default: 1.0 seconds (range: 0.1-30.0)

# Connection pool
CACHEKIT_MEMCACHED_MAX_POOL_SIZE=10        # Default: 10 connections per server (range: 1-100);
                                           # an op beyond the limit raises, it does not wait
CACHEKIT_MEMCACHED_RETRY_ATTEMPTS=2        # Default: 2 (range: 0-10)

# Optional key prefix for namespace isolation
CACHEKIT_MEMCACHED_KEY_PREFIX="myapp:"     # Default: "" (none)
```

### Google Cloud Storage Backend Environment Variables

> Requires: `pip install cachekit[gcs]` or `uv add cachekit[gcs]`

```bash
# Bucket that holds the entries (required; a bucket name, not a gs:// URL). Setting it selects the backend
CACHEKIT_GCS_BUCKET=my-cache-bucket

# Object-name prefix, used verbatim (default: "", the bucket root). A storage location only
CACHEKIT_GCS_PREFIX=cachekit/

# Google Cloud project passed to the storage client (default: none; object reads and writes need no project)
CACHEKIT_GCS_PROJECT=my-project

# Seconds to wait for a connection, and between bytes of a response (default: 10.0, range: 0.1-600.0)
CACHEKIT_GCS_TIMEOUT=10.0
```

There is no credential variable: the backend uses [Application Default Credentials](backends/gcs.md#authentication).

### S3 Backend Environment Variables

> Requires: `pip install cachekit[s3]` or `uv add cachekit[s3]`

```bash
# Bucket that holds the entries (required; a bucket name, not an s3:// URL). Setting it selects the backend
CACHEKIT_S3_BUCKET=my-cache-bucket

# Object-key prefix, used verbatim (default: "", the bucket root). A storage location only
CACHEKIT_S3_PREFIX=cachekit/

# Region of the bucket (default: none; boto3 looks for AWS_DEFAULT_REGION, then the shared config file)
CACHEKIT_S3_REGION=eu-west-2

# Endpoint of an S3-compatible store (default: none, AWS S3)
CACHEKIT_S3_ENDPOINT_URL=https://s3.example.com

# Seconds to wait for a connection, and between bytes of a response (default: 10.0, range: 0.1-600.0)
CACHEKIT_S3_TIMEOUT=10.0
```

There is no credential variable: the backend uses [boto3's default credential chain](backends/s3.md#authentication).

---

## L1 Cache Configuration

Configure L1 (in-memory) cache behavior through `L1CacheConfig`:

```python notest
from cachekit import cache
from cachekit.config import L1CacheConfig

# Enable SWR (stale-while-revalidate) with custom threshold.
# SWR requires a ttl — with ttl=None entries never go stale, so no refresh fires.
@cache(
    ttl=3600,
    l1=L1CacheConfig(  # Correct parameter name is 'l1', not 'l1_config'
        enabled=True,
        max_size_mb=100,
        swr_enabled=True,
        swr_threshold_ratio=0.5,  # Refresh at 50% of TTL
    ),
    backend=None
)
def my_function():
    return expensive_computation()  # illustrative - not defined
```

### L1CacheConfig Fields

| Field | Type | Default | Purpose |
|-------|------|---------|---------|
| `enabled` | bool | `True` | Enable L1 in-memory cache |
| `max_size_mb` | int | `100` | Maximum L1 cache size in MB. With a backend, a single value larger than an eighth of it is not kept in L1: it is served from L2, or recomputed if L2 did not store it |
| `swr_enabled` | bool | `True` | Enable stale-while-revalidate (SWR) — [L1-only mode](#l1-only-mode-backendnone) only |
| `swr_threshold_ratio` | float | `0.5` | Refresh at X% of TTL, in `(0.0, 1.0]` — L1-only mode only |
| `swr_retry_interval` | float | `10.0` | Seconds after a failed background refresh before that key is refreshed again, `>= 0`; `0` retries on the next stale read — L1-only mode only |

**L1 Cache Concepts:**
- **Freshness**: When to serve stale data + trigger background refresh (SWR, [L1-only mode](#l1-only-mode-backendnone) only — with a backend configured these fields have no effect)
- **Expiry**: Hard deadline when entry is deleted from cache

### L1-Only Mode (`backend=None`)

With `backend=None` the decorator caches raw Python objects in process memory (no
serialization — tuples, sets, and frozensets keep their types). The keyword and a
config's `backend=None` (`DecoratorConfig.minimal(backend=None)`, from 0.23.0) both select
it; see [In a `DecoratorConfig`](backends/none.md#in-a-decoratorconfig). `L1CacheConfig` is
honored as follows:

- **`max_size_mb`** bounds the cache by *estimated bytes*, not entry count. Sizes of
  raw objects are estimated best-effort (builtin containers are walked recursively;
  other objects are counted via `sys.getsizeof`). A single value larger than the whole
  budget is returned to the caller but never cached. This is looser than with a backend,
  where a value larger than an eighth of the budget is not kept in L1: in L1-only mode
  there is no L2 to serve it from, so refusing it would recompute it on every call.
- **SWR requires a `ttl`.** With `swr_enabled=True` and a `ttl` set, a cache hit past
  `ttl * swr_threshold_ratio` (±10% jitter) serves the cached value immediately and
  refreshes it in the background — via `asyncio.create_task` for `async def` functions,
  or a daemon thread for sync functions. A successful refresh restarts both the
  freshness clock and the TTL. With `ttl=None` entries never go stale, so no refresh
  is ever scheduled — they are stored with a one-year (31,536,000&nbsp;s) sentinel
  expiry rather than truly indefinitely, and can still be evicted earlier under
  byte pressure.
- **Refresh failures are non-fatal and back off**: the stale value keeps being served
  until hard expiry. After a refresh raises, no background refresh for that key starts
  again until `swr_retry_interval` seconds (default 10) have passed, so a failing
  upstream gets at most one background call per key per interval rather than one per
  read. A successful refresh, or the entry leaving the cache, ends the back-off; past
  the `ttl` the next call runs the function in the foreground as usual and sees its
  exception. Set `swr_retry_interval=0` to retry on every stale hit. The refresh runs on a deep copy
  of the call's arguments; when they cannot be copied (a lock, an open connection), it is
  skipped, so that call is only ever recomputed in the foreground after expiry.
- **At most 32 background refreshes run at once per function.** A stale hit that finds the
  limit reached serves the cached value without refreshing, and a later stale hit retries.
  An `async def` refresh stranded on a stopped event loop (sync code that calls
  `loop.run_until_complete` and leaves the loop stopped, or closes it without cancelling its
  tasks) gives up its turn 30 seconds after it was scheduled and is cancelled. The next
  refresh attempt on another key of that function releases it; from then on stale hits on
  other loops refresh that key again. Until then the key keeps serving its cached value,
  and past its `ttl` the next call recomputes it in the foreground.
- **Failed and skipped refreshes log a WARNING** (`L1-only SWR refresh failed`, `… skipped`,
  `… could not be started`) with the redacted function, the redacted key and the exception
  type. The function appears as the `<redacted:…>` digest of its `module.qualname`;
  `cachekit.hash_utils.redact_cache_key("app.sources.fetch")` gives the digest to match.
  Each fires at most once a minute per function and carries the count since the last one;
  the occurrences in between log at DEBUG.

```python notest
import asyncio
from cachekit import cache
from cachekit.config import L1CacheConfig

@cache(ttl=60, backend=None, l1=L1CacheConfig(swr_enabled=True, swr_threshold_ratio=0.5))
async def load_dashboard():
    return await fetch_expensive_data()  # illustrative - not defined

# After ~30s (50% of TTL, ±10% jitter), the next call returns the cached value
# instantly and schedules a background refresh — callers never block on revalidation.
```

### Intent Presets

Use intent presets to configure L1 and other features for different use cases:

```python notest
from cachekit import cache

# Zero overhead - all features disabled
@cache.minimal(backend=None)
def minimal_function():
    pass

# Development - L1-only SWR, verbose logs
@cache.dev(backend=None)
def dev_function():
    pass

# Production - all features enabled
@cache.production(backend=None)
def prod_function():
    pass

# Testing - deterministic behavior
@cache.test(backend=None)
def test_function():
    pass

# Secure - encryption + all features
@cache.secure(master_key=secret_key)
def secure_function():
    pass

# CacheKit Cloud - production-grade via managed API (closed beta)
# Requires: CACHEKIT_API_KEY env var
# @cache.io(ttl=300)
# def io_function():
#     pass
```

**Feature Matrix by Intent:**

| Intent | Default TTL | SWR | Max Size | Backend unreachable² | Notes |
|--------|-------------|-----|----------|----------------------|-------|
| `minimal()` | 300 s | ❌ | 100 MB | Function runs, no error | Speed-first, no integrity check |
| `test()` | 300 s | ❌ | 100 MB | Function runs, no error | Deterministic, no monitoring |
| `dev()` | 300 s | L1-only¹ | 100 MB | Function runs, no error | Verbose logs, no cache-operation Prometheus series ([which still record](features/prometheus-metrics.md#series-that-ignore-monitoringconfig)) |
| `production()` | 600 s | L1-only¹ | 100 MB | Function runs, no error | Full observability |
| `secure()` | 600 s | ❌ | 100 MB | Function runs, no error | AES-256-GCM encryption required; refuses `backend=None`, so no L1-only SWR |
| `io()` | 3600 s | ✓ | 100 MB | Function runs, no error | CacheKit Cloud backend (closed beta: sign-up is by waitlist at [dash.cachekit.io](https://dash.cachekit.io)); past-TTL [SWR](#stale-while-revalidate-stale_ttl) default-on (`stale_ttl = ttl`) |

**Default TTL** is fixed by the cross-SDK [intent-preset spec](https://github.com/cachekit-io/protocol/blob/main/spec/intent-presets.md#default-ttl) so a `production` entry expires at the same moment in Python, Rust and TypeScript; `dev()` / `test()` are SDK-local, Python-only presets and take `minimal`'s 300 s. Pass `ttl=<seconds>` to override, or `ttl=None` to opt in to no TTL explicitly: never-expire, except on CachekitIO, where the server applies your plan's [maximum TTL](backends/cachekitio.md#ttl-range-and-plan-maximum). The spec forbids a process-wide TTL override, so there is no `CACHEKIT_DEFAULT_TTL` (the name is reserved and ignored). Two consequences of a finite default: an entry this process writes also lives in its L1 for the same TTL (previously L1's own 300 s when no `ttl` was set), and the presets' `swr_enabled` / `stale_ttl` features — which need a positive `ttl` — are now active without an explicit `ttl=`.

**Invalidation is not a preset feature.** Every preset's `invalidate_cache()` deletes from L1 and L2 alike. Evicting other processes' L1 copies is the process-wide `CACHEKIT_INVALIDATION_LISTENER_ENABLED` ([Environment Variables](#environment-variables)), off by default and set by no preset ([Cross-Process L1 Eviction](features/l1-invalidation.md#cross-process-l1-eviction)). On the tenant-scoped Redis backend, an entry with `ttl=None` or a TTL above 7 days outlives the key registry's tracking set, so call `invalidate_cache()` before you retire such a function (**Set lifetime** under [Whole-Function Invalidation](features/l1-invalidation.md#whole-function-invalidation)).

¹ Within-TTL refresh-ahead SWR runs **only in L1-only mode** (`backend=None`), where the SDK re-runs your function in the background past `ttl * swr_threshold_ratio`. With a backend configured, these presets have no SWR — `swr_enabled` has no effect outside L1-only mode (Redis exposes no read-side freshness signal). The only backed SWR is `@cache.io`'s past-TTL [`stale_ttl`](#stale-while-revalidate-stale_ttl) mode.

² No preset raises when its backend is down or unreachable: the call logs the failure and runs your function. What gets cached meanwhile is in [Connection Errors](error-codes.md#connection-errors).

---

## Environment Variable Precedence

> [!IMPORTANT]
> When multiple environment variables could apply, cachekit follows this priority order.
> The six backend selectors are the exception: they have no order, so set exactly one
> ([details](backends/README.md#3-environment-variable-auto-detection)).

### Redis URL Priority

| Priority | Variable | Description |
|:--------:|:---------|:------------|
| 1 | `CACHEKIT_REDIS_URL` | Explicit cachekit-specific connection |
| 2 | `REDIS_URL` | Fallback (only if CACHEKIT_REDIS_URL not set) |

**Example**:
```bash
# This configuration uses CACHEKIT_REDIS_URL (REDIS_URL is ignored)
export CACHEKIT_REDIS_URL=redis://prod.example.com:6379/0
export REDIS_URL=redis://localhost:6379/0  # Ignored - won't be used
```

### CacheKit Cloud Config is Separate

`@cache.io()` reads from `CachekitIOBackendConfig` — a completely separate config class from `RedisBackendConfig`. Redis URL precedence does not apply.

| Decorator | Config Class | Key Variable |
|-----------|-------------|--------------|
| `@cache`, `@cache.production()`, etc. | `RedisBackendConfig` | `CACHEKIT_REDIS_URL` / `REDIS_URL` |
| `@cache.io()` | `CachekitIOBackendConfig` | `CACHEKIT_API_KEY` |

Setting `REDIS_URL` has no effect on `@cache.io()`. `CACHEKIT_API_KEY` is different: it is also
one of the backend selectors, so a decorator without `backend=` resolves to CacheKit Cloud from it,
and with `CACHEKIT_REDIS_URL` also set it hits a selector conflict and runs uncached. To keep
Redis-backed decorators beside `@cache.io()`, pass `backend=` to them, or pass `@cache.io()` its
key as `api_key=`, read from your secret store (never a literal in source), instead of setting
`CACHEKIT_API_KEY`.

## Common Configuration Patterns

### Development (In-Memory L1 Cache Only)

For local development without Redis:

```bash
# Disable Redis backend, use L1 only
# Set decorator with backend=None
```

```python
@cache(backend=None, l1_enabled=True)
def local_only_cache():
    """Cached in process memory only, no Redis required."""
    return computation()
```

**Note**: L1-only mode is process-local and not shared across pods/workers. Use for development or single-process applications only.

### Production (Redis + L1 Cache)

For production with Redis:

```bash
export CACHEKIT_REDIS_URL=redis://redis-primary:6379/0
export CACHEKIT_CONNECTION_POOL_SIZE=50
export CACHEKIT_ARROW_COMPRESSION=zstd
```

### Secure Production (Encryption Enabled)

For production with sensitive data:

```bash
export CACHEKIT_REDIS_URL=redis://redis-primary:6379/0
export CACHEKIT_MASTER_KEY=$(openssl rand -hex 32)
export CACHEKIT_ARROW_COMPRESSION=zstd
export LOG_LEVEL=WARNING
```

The key does not switch encryption on: every preset except `@cache.secure` and `@cache.local` must
state its intent (`encryption=False` for plaintext) or it raises `ConfigurationError` at decoration
([activation table](features/zero-knowledge-encryption.md#activation-the-master-key-is-a-source-not-a-switch)).

---

## Troubleshooting Configuration

<details>
<summary><strong>Issue: "Redis connection error"</strong></summary>

**Causes**:
1. Redis service not running
2. Wrong Redis URL format
3. Firewall blocking connection
4. Authentication failed

**Solutions**:
```bash
# Check Redis is running
redis-cli ping
# Output: PONG

# Verify connection string format
export CACHEKIT_REDIS_URL=redis://localhost:6379/0
# NOT: redis:localhost:6379 (wrong)
# NOT: redis/localhost:6379 (wrong)

# Test connection from Python
python -c "
import redis
r = redis.from_url('redis://localhost:6379/0')
print(r.ping())  # Should print True
"
```

</details>

<details>
<summary><strong>Issue: Both CACHEKIT_REDIS_URL and REDIS_URL set - which is used?</strong></summary>

Priority order: `CACHEKIT_REDIS_URL` > `REDIS_URL`

If you have both set and want to verify which is being used:

```python
import os
from cachekit import cache

# Check which URL was loaded
print(f"CACHEKIT_REDIS_URL: {os.getenv('CACHEKIT_REDIS_URL')}")
print(f"REDIS_URL: {os.getenv('REDIS_URL')}")

# CACHEKIT_REDIS_URL takes precedence if both are set
@cache()
def test_function():
    return "cached"
```

</details>

<details>
<summary><strong>Issue: Wrong prefix used (CACHE_ instead of CACHEKIT_)</strong></summary>

> [!CAUTION]
> All cachekit environment variables start with **CACHEKIT_** (not CACHE_).

```bash
# WRONG - won't be read:
export CACHE_REDIS_URL=redis://localhost:6379

# CORRECT - will be read:
export CACHEKIT_REDIS_URL=redis://localhost:6379
```

</details>

<details>
<summary><strong>Issue: Variable not being read</strong></summary>

Check if variable is properly exported:

```bash
# Print all CACHEKIT variables
env | grep CACHEKIT

# Ensure variable is exported (not just set in shell)
export CACHEKIT_REDIS_URL=redis://localhost:6379  # Correct - variable is exported
CACHEKIT_REDIS_URL=redis://localhost:6379  # Wrong - not exported to child processes
```

</details>

<details>
<summary><strong>Issue: "CACHEKIT_MASTER_KEY not set" when using encryption</strong></summary>

When using `@cache.secure()`, the master key is required:

```bash
# Generate secure master key
export CACHEKIT_MASTER_KEY=$(openssl rand -hex 32)

# Verify key is set
python -c "import os; print(f'Key length: {len(os.getenv(\"CACHEKIT_MASTER_KEY\", \"\"))}')"
# Output: Key length: 64 (hex-encoded 32 bytes)
```

**Valid key formats**:
- Use exactly 32 bytes: a 64-character hex string
- Validation accepts 32 bytes or more, but cachekit-ts accepts only exactly 32, so a longer key cannot share a cache with it

**Invalid key formats**:
```bash
# WRONG - not hex
export CACHEKIT_MASTER_KEY="my-secret-key"

# WRONG - too short
export CACHEKIT_MASTER_KEY="abcd1234"

# CORRECT - 64 hex characters = 32 bytes
export CACHEKIT_MASTER_KEY=$(openssl rand -hex 32)
```

</details>

<details>
<summary><strong>Issue: Connection timeout errors</strong></summary>

Adjust timeout settings:

```bash
# Increase timeout values (in seconds)
export CACHEKIT_SOCKET_TIMEOUT=5.0
export CACHEKIT_SOCKET_CONNECT_TIMEOUT=5.0

# These are often needed for:
# - High-latency networks
# - Slow Redis instance
# - High load scenarios
```

</details>

---

## Performance Configuration

### Value Size Limit

```bash
# Reject values whose serialized envelope exceeds this many bytes (L2 ceiling)
export CACHEKIT_MAX_VALUE_SIZE=104857600  # Default is 100MB

# Tighten for memory-constrained environments
export CACHEKIT_MAX_VALUE_SIZE=10485760   # 10MB
```

### Compression

Arrow payloads are compressed automatically. Select the codec:

```bash
# zstd (default), lz4, or none
export CACHEKIT_ARROW_COMPRESSION=zstd
```

> [!TIP]
> Compression saves network bandwidth for large values. `none` lets plaintext (unencrypted) File-backend hits stay zero-copy, depending on `return_format` and the Python version ([details](serializers/arrow.md#zero-copy-reads-on-the-file-backend)). This setting applies to `serializer="arrow"` and to `ArrowSerializer()` instances left at `compression="auto"`. Writes are independent of this setting: plaintext Arrow values stream to the File backend record batch by record batch (compressed or not), never materializing the full payload in memory; encrypted values and other backends use the buffered write path.

### Connection Pooling

One variable sizes the pool of whichever backend is in use: Redis defaults to 50 connections, CacheKit Cloud to 32. A Redis operation that finds every connection in use waits up to the socket timeout for one, then fails as a cache miss. That timeout is `CACHEKIT_SOCKET_TIMEOUT`, unless the Redis URL sets `?socket_timeout=`, which wins. A CacheKit Cloud sync request holds a connection for its whole round trip (HTTP/1.1), so the pool caps how many run at once: size it to at least the number of threads that share one backend ([details](backends/cachekitio.md#characteristics)).

```bash
# Tune connection pool size based on concurrency
export CACHEKIT_CONNECTION_POOL_SIZE=100  # Defaults: Redis 50, CacheKit Cloud 32

# Higher for:
# - Many concurrent requests
# - High-concurrency workloads
#
# Lower for:
# - Memory-constrained environments
# - Single-threaded applications
```

## See Also

- [API Reference](api-reference.md) - All decorator parameters
- [Troubleshooting Guide](troubleshooting.md) - Common errors and solutions
- [Zero-Knowledge Encryption](features/zero-knowledge-encryption.md) - Encryption setup
- [Getting Started](getting-started.md) - Quick start guide

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](README.md)**

</div>
