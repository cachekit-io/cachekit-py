**[Home](README.md)** › **Architecture** › **Data Flow**

# cachekit Data Flow Architecture

> **Complete visualization of the data path from user code to Redis and back**

*Version: v0.4.0 (Multi-Backend)*

---

## Quick Navigation

- [Overview](#overview) - High-level architecture
- [Complete Flow Diagram](#complete-data-flow-diagram) - ASCII visualization
- [Entry Point](#entry-point-decorator-interface) - Decorator usage
- [Key Generation](#cache-key-generation) - Blake2b hashing
- [L1 Cache](#l1-cache-layer-in-memory) - In-memory layer
- [Serialization](#serialization-path) - Python → bytes
- [Redis Ops](#redis-operations) - Connection & operations
- [Deserialization](#deserialization-path) - bytes → Python
- [Performance](#performance-characteristics) - Latency & optimization
- [Error Handling](#error-handling) - Graceful degradation

---

## Overview

cachekit uses a hybrid Python-Rust architecture to provide production caching with built-in reliability. Data flows through multiple layers, each optimized for specific performance and reliability goals.

> [!TIP]
> **Architecture Principles:**
> - **L1 + L2 Caching**: In-memory bytes cache (L1) + pluggable backend storage (L2) for optimal performance
> - **Backend Abstraction**: Protocol-based L2 backend layer (Redis, CacheKit Cloud, File, Memcached, Google Cloud Storage, S3, custom)
> - **Bytes-Only Storage**: with a backend configured, L1 stores serialized bytes (encrypted or plaintext), not Python objects; L1-only mode (`backend=None`) stores the object itself. After its first hit, a plaintext entry of the default or auto serializer with integrity checking on is held as its verified MessagePack where that is no longer than the envelope, so later hits skip the decompress and checksum, and an orjson entry as its checksummed JSON, so later hits skip the checksum; every hit still runs the bounded decode (see [Storage Architecture](#storage-architecture)); encrypted caches keep the ciphertext
> - **Security First**: Decompression bomb protection, checksum validation, size limits, encrypted-at-rest
> - **Performance Optimized**: Thread affinity, connection pooling, pre-cached serializers
> - **Flexible Configuration**: L1+L2, L1-only, L2-only, or observability-only modes

---

## Complete Data Flow Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                           USER APPLICATION CODE                             │
│                     my_cached_function(arg1, arg2)                          │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 1: DECORATOR ENTRY POINT                                              │
│  File: src/cachekit/decorators/intent.py                                    │
├─────────────────────────────────────────────────────────────────────────────┤
│  @cache                          # L1-only with nothing configured,         │
│                                  # L1+L2 once a backend is set              │
│  @cache.minimal                  # Speed-critical (low latency)             │
│  @cache.production               # Reliability-critical (circuit breaker)   │
│  @cache.secure                   # Security-critical (encrypted L1+L2)      │
│  @cache(backend=None)            # L1-only mode (local dev, no Redis)       │
│                                                                             │
│  Intent Resolution → Config Dictionary (includes l1_enabled, l2_backend)    │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 2: CACHE KEY GENERATION                                               │
│  File: src/cachekit/key_generator.py                                        │
├─────────────────────────────────────────────────────────────────────────────┤
│  CacheKeyGenerator.generate_key(func, args, kwargs, namespace)              │
│                                                                             │
│  Key Structure: "ns:{ns}:func:{module}.{qualname}:args:{blake2b}:{flags}"   │
│  Example: "ns:users:func:myapp.get_user:args:7a8b9c0d1e2f3a4b:1s"           │
│                                                                             │
│  Blake2b Hashing (16-byte digest = 32 hex chars):                           │
│  • Fast paths for primitives (str, int, float, bool, None)                  │
│  • Inline hashing for small collections (<10 items)                         │
│  • JSON fallback for complex types (security-first)                         │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 3: L1 CACHE CHECK (In-Memory Fast Path)                               │
│  File: src/cachekit/l1_cache.py                                             │
├─────────────────────────────────────────────────────────────────────────────┤
│  L1Cache.get(cache_key) → (found: bool, value: bytes)                       │
│                                                                             │
│  Thread-safe OrderedDict lookup with RLock                                  │
│  • Check if key exists                                                      │
│  • Validate TTL (not expired)                                               │
│  • Update LRU (move to end)                                                 │
│  • Return bytes (encrypted or plaintext)                                    │
│                                                                             │
│  ┌──────────────────────────────────────────┐                               │
│  │ L1 HIT → DESERIALIZE & RETURN ✓          │                               │
│  │ Jump to STEP 6 (Deserialization)         │                               │
│  └──────────────────────────────────────────┘                               │
│                                                                             │
│  L1 MISS → Continue to L2 Backend (if enabled)                              │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 4: L2 BACKEND CHECK (Pluggable Storage Layer)                         │
│  File: src/cachekit/backends/redis_backend.py                               │
│  File: src/cachekit/cache_handler.py                                        │
├─────────────────────────────────────────────────────────────────────────────┤
│  if l2_backend is None:                                                     │
│      # L1-only mode - skip to STEP 11 (execute function)                    │
│      jump to STEP 11                                                        │
│                                                                             │
│  # L2 backend enabled (e.g. RedisBackend from REDIS_URL)                    │
│  l2_backend.get(cache_key) → bytes or None                                  │
│                                                                             │
│  Backend types:                                                             │
│  • RedisBackend: Distributed Redis storage                                  │
│  • CachekitIOBackend: Managed cloud storage via HTTPS (api.cachekit.io)     │
│  • Future: DynamoDBBackend, etc.                                            │
│                                                                             │
│  RedisBackend internal flow:                                                │
│  1. Get Redis client from CacheClientProvider                               │
│  2. Thread affinity optimization (95%+ thread-local cache hit rate)         │
│  3. redis_client.get(cache_key) → bytes or None                             │
│                                                                             │
│  Cost: one network round trip to Redis                                      │
│                                                                             │
│  ┌──────────────────────────────┐    ┌─────────────────────────┐            │
│  │ L2 HIT → Deserialize         │    │ L2 MISS → Execute       │            │
│  │ Continue to STEP 6           │    │ Jump to STEP 11         │            │
│  └──────────────────────────────┘    └─────────────────────────┘            │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │ (HIT path)
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 6: DESERIALIZATION (Bytes → Python Objects)                           │
│  File: src/cachekit/cache_handler.py (_deserialize_bytes)                   │
│  File: src/cachekit/serializers/standard_serializer.py                       │
│  File: rust/src/python_bindings.rs (cachekit-core ByteStorage)              │
├─────────────────────────────────────────────────────────────────────────────┤
│  _deserialize_bytes(data: bytes) → Python object                            │
│                                                                             │
│  Decrypt-at-read-time flow:                                                 │
│  1. If encryption_wrapper set: decrypt bytes → plaintext bytes              │
│  2. If not set: pass through (already plaintext bytes)                      │
│  3. StandardSerializer.deserialize(msgpack_bytes, metadata)                  │
│                                                                             │
│  ┌────────────────────────────────────────────────────────────┐             │
│  │ Path 1: NumPy ULTRA-FAST (Direct Binary)                   │             │
│  │   if data.startswith(b"NUMPY_RAW"):                        │             │
│  │     • Parse dtype + shape from header                      │             │
│  │     • np.frombuffer(raw_bytes).reshape(shape)              │             │
│  └────────────────────────────────────────────────────────────┘             │
│                                                                             │
│  ┌────────────────────────────────────────────────────────────┐             │
│  │ Path 2: Rust ByteStorage (Compressed MessagePack)          │             │
│  │   ByteStorage.retrieve_data(envelope_bytes)                │             │
│  │     ↓ Rust layer (cachekit-core)                           │             │
│  │   1. Deserialize envelope (MessagePack)                    │             │
│  │   2. Security checks (size limits, compression ratio)      │             │
│  │   3. LZ4 decompress                                        │             │
│  │   4. xxHash3-64 checksum validation                        │             │
│  │   5. Size validation                                       │             │
│  │     ↓                                                      │             │
│  │   MessagePack unpack → Python object                       │             │
│  │     • DataFrames: column-wise reconstruction               │             │
│  └────────────────────────────────────────────────────────────┘             │
│                                                                             │
│  Result: Python object fully reconstructed                                  │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 7: UPDATE L1 CACHE & RETURN                                           │
│  File: src/cachekit/cache_handler.py                                        │
│  File: src/cachekit/decorators/wrapper.py                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│  If L2 hit and L1 enabled:                                                  │
│  • Store bytes in L1 cache for future fast access                           │
│  • L1Cache.put(cache_key, encrypted_or_plaintext_bytes, ttl)                │
│                                                                             │
│  Return deserialized Python object to user:                                 │
│  • Record metrics (operation="get", serializer="rust")                      │
│  • Structured logging (if enabled)                                          │
│  • Return cached value to user ✓                                            │
└─────────────────────────────────────────────────────────────────────────────┘


                            ═══ CACHE MISS PATH ═══

┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 11: DISTRIBUTED LOCK (Thundering Herd Protection)                     │
│  File: src/cachekit/decorators/wrapper.py                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│  Concurrent misses on one key in one process share one call                 │
│  (decorators/single_flight.py); async callers share it only on the event    │
│  loop running the key's call, and a caller on another thread's loop runs    │
│  its own (features/distributed-locking.md, In-Process Single-Flight). In    │
│  backed mode, sync or async, the shared call is the whole trip from the L2  │
│  read to the write: only the caller that started it reads L2 (and, if       │
│  async, takes the lock), and the others decode their own copy of its        │
│  result. With write-behind (features/write-behind.md), a sync miss or an    │
│  unlocked async miss can defer the write, so the trip ends before L2 holds  │
│  the value; the lock path writes synchronously. A trip with no serialized   │
│  value to share sends each joined caller on its own trip afterwards (which  │
│  trips those are, per path: features/distributed-locking.md, In-Process     │
│  Single-Flight). In L1-only mode it is the function call.                   │
│                                                                             │
│  lock_key = f"{cache_key}:lock"                                             │
│  redis_lock = redis_client.lock(lock_key, timeout=30, blocking_timeout=5)   │
│                                                                             │
│  with redis_lock:                                                           │
│      # Only ONE thread executes function                                    │
│      # Others wait for lock or timeout                                      │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 12: DOUBLE-CHECK PATTERN                                              │
├─────────────────────────────────────────────────────────────────────────────┤
│  # After acquiring lock, check cache again                                  │
│  # Another thread may have populated it while we waited                     │
│  # On an async miss, CacheKit Cloud and the tenant-scoped Redis backend     │
│  # skip it when the first lock attempt won after a clean miss               │
│                                                                             │
│  cached_result = get_cached_value(cache_key)                                │
│  if cached_result:                                                          │
│      return cached_result  # Early return ✓                                 │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 13: EXECUTE USER FUNCTION                                             │
├─────────────────────────────────────────────────────────────────────────────┤
│  result = func(*args, **kwargs)  # <-- USER FUNCTION RUNS                   │
│                                                                             │
│  Function execution time: Variable (this is what we're caching!)            │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 14: SERIALIZATION (Python Objects → Redis)                            │
│  File: src/cachekit/serializers/standard_serializer.py                       │
│  File: rust/src/python_bindings.rs (cachekit-core ByteStorage)              │
├─────────────────────────────────────────────────────────────────────────────┤
│  StandardSerializer.serialize(result) → (bytes, metadata)                    │
│                                                                             │
│  ┌────────────────────────────────────────────────────────────┐             │
│  │ Path 1: NumPy ULTRA-OPTIMIZED (Skip Rust!)                 │             │
│  │   # Direct binary format (no compression overhead)         │             │
│  │   b"NUMPY_RAW" + dtype + shape + arr.tobytes()             │             │
│  └────────────────────────────────────────────────────────────┘             │
│                                                                             │
│  ┌────────────────────────────────────────────────────────────┐             │
│  │ Path 2: DataFrame Column-wise                              │             │
│  │   1. Extract columns + index                               │             │
│  │   2. Numeric columns → bytes (tobytes())                   │             │
│  │   3. Object columns → MessagePack                          │             │
│  │   4. Pack to MessagePack                                   │             │
│  │   5. ByteStorage.store() → LZ4 + xxHash3-64                │             │
│  └────────────────────────────────────────────────────────────┘             │
│                                                                             │
│  ┌────────────────────────────────────────────────────────────┐             │
│  │ Path 3: General Objects (MessagePack + Rust)               │             │
│  │   1. msgpack.packb(obj)                                    │             │
│  │   2. ByteStorage.store(msgpack_data, "msgpack")            │             │
│  │      ↓ Rust layer                                          │             │
│  │      a. LZ4 compress                                       │             │
│  │      b. xxHash3-64 checksum                                │             │
│  │      c. Create StorageEnvelope {                           │             │
│  │           compressed_data, checksum,                       │             │
│  │           original_size, format                            │             │
│  │         }                                                  │             │
│  │      d. Serialize envelope with MessagePack                │             │
│  └────────────────────────────────────────────────────────────┘             │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 15: L2 BACKEND SET OPERATION                                          │
│  File: src/cachekit/backends/redis_backend.py                               │
│  File: src/cachekit/cache_handler.py                                        │
├─────────────────────────────────────────────────────────────────────────────┤
│  if l2_backend is not None:                                                 │
│      l2_backend.set(cache_key, serialized_bytes, ttl=ttl)                   │
│                                                                             │
│  RedisBackend internal flow:                                                │
│  • Get Redis client from CacheClientProvider                                │
│  • If ttl: redis_client.set(cache_key, serialized_data, ex=ttl)             │
│  • If not ttl: redis_client.set(cache_key, serialized_data)                 │
│                                                                             │
│  Cost: one network round trip to Redis                                      │
│                                                                             │
│  write_behind=True (opt-in): the serialized bytes go to the function's      │
│  writer (decorators/write_behind.py) instead, and a writer thread sends     │
│  this set after the call returns. Not on the async locked path or a sync    │
│  miss's streaming write. See docs/features/write-behind.md.                 │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 16: UPDATE L1 CACHE                                                   │
│  File: src/cachekit/l1_cache.py                                             │
│  File: src/cachekit/cache_handler.py                                        │
├─────────────────────────────────────────────────────────────────────────────┤
│  if l1_enabled:                                                             │
│      L1Cache.put(cache_key, serialized_bytes, redis_ttl=ttl)                │
│                                                                             │
│  1. Calculate expiry: time.time() + ttl - buffer (1s)                       │
│  2. Estimate size: len(serialized_bytes)  # O(1), not recursive             │
│  3. If size > budget/8: drop any older entry for the key, store nothing     │
│  4. Evict LRU entries if needed (max 100MB)                                 │
│  5. Store bytes in OrderedDict with metadata                                │
│  6. Mark as most recently used (move_to_end)                                │
│                                                                             │
│  Note: with a backend, L1 stores bytes (encrypted or plaintext), not Python │
│  objects. L1-only mode (backend=None) stores the object itself.             │
│                                                                             │
│  L1 admits and evicts envelopes. A later L1 hit on a plaintext entry of the │
│  default serializer (integrity on) shrinks it in place to its verified      │
│  MessagePack where that is no longer than the envelope:                     │
│  see Storage Architecture. Encrypted caches keep ciphertext.                │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   │
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│  STEP 17: RECORD METRICS & RETURN                                           │
│  File: src/cachekit/decorators/wrapper.py                                   │
├─────────────────────────────────────────────────────────────────────────────┤
│  • features.record_success() → Circuit breaker                              │
│  • features.record_cache_operation() → Prometheus metrics                   │
│  • features.log_cache_operation() → Structured logging                      │
│                                                                             │
│  return result  # Return computed value to user ✓                           │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Entry Point: Decorator Interface

**File:** `src/cachekit/decorators/intent.py`

### Usage Examples

```python notest
from cachekit import cache
from cachekit.config.nested import CircuitBreakerConfig

# L1-only, in process (what @cache does with nothing configured)
@cache(backend=None)
def expensive_function():
    return compute_result()  # illustrative - not defined

# Intent-based optimization (9% of use cases)
@cache.minimal(backend=None)      # Speed-critical: minimize latency
def get_price(symbol: str):
    return fetch_price(symbol)  # illustrative - not defined

@cache.production(backend=None)      # Reliability-critical: circuit breaker + backpressure
def process_payment(amount):
    return payment_gateway.charge(amount)  # illustrative - not defined

@cache.secure(master_key=secret_key)    # Security-critical: client-side encryption
def get_user_data(user_id: int):
    return db.fetch_user(user_id)  # illustrative - not defined

# L1-only mode (local development, no Redis required)
@cache(backend=None)  # backend=None means L1-only
def local_dev_function():
    return computation()  # illustrative - not defined

# Manual configuration (1% of use cases)
@cache(ttl=3600, namespace="custom", circuit_breaker=CircuitBreakerConfig(enabled=True), backend=None)
def custom_function():
    return special_computation()  # illustrative - not defined
```

### Configuration Profiles

| Profile | Circuit Breaker | L1 Cache | L2 Backend | Stats Collection | Use Case |
|---------|----------------|----------|------------|------------------|----------|
| **default** | ✓ | ✓ | Resolved¹ | ✓ | General purpose caching (L1+L2) |
| **minimal** | ✗ | ✓ | Resolved¹ | ✗ | Low-latency hot paths |
| **production** | ✓ | ✓ | Resolved¹ | ✓ | Mission-critical reliability |
| **secure** | ✓ | ✓ | Resolved² | ✓ | Encrypted sensitive data (L1 stores ciphertext) |
| **dev** | ✓ | ✓ | Resolved¹ | ✗ | Local development |
| **test** | ✗ | ✓ | Resolved¹ | ✗ | Test environments |
| **io** | ✓ | ✓ | `CachekitIOBackend` | ✓ | Managed backend (CacheKit Cloud) |

¹ Per [Backend Resolution Priority](backends/README.md#backend-resolution-priority); with nothing configured, L1-only.
² As ¹, but never L1-only: with nothing configured, Redis at `redis://localhost:6379`.

---

## Cache Key Generation

**File:** `src/cachekit/key_generator.py`

### Key Structure

```
ns:{namespace}:func:{module}.{qualname}:args:{blake2b_hash}:{ic_flag}{serializer_code}
```

Trailing suffix: `1`/`0` for integrity checking, then a one-character serializer code
(`s` standard, `a` auto, `o` orjson, `w` arrow, `l` reference/local; `x` plus four hex
digits for any serializer passed as an instance). See [Changing Serializers](serializers/README.md#changing-serializers-separate-keyspaces).

> **SDK convention, not a server contract.** The CacheKit Cloud backend validates
> keys security-only (length cap, charset whitelist, `..` rejection,
> `ns:{namespace}:` prefix shape) and otherwise stores them as opaque strings —
> the `func:`/`args:` structure exists for deterministic generation and
> function-level invalidation inside this SDK. Other SDKs use shorter formats
> (TypeScript/Rust: `{ns}:{hash}`) against the same server. See
> `protocol/spec/cache-key-format.md` → Server-Side Requirements.

**Example:**
```python
@cache(namespace="users")
def get_user(user_id: int, include_profile: bool = True):
    return db.query(...)

# Call: get_user(123, include_profile=True)
# Key:  "ns:users:func:myapp.get_user:args:7a8b9c0d1e2f3a4b:1s"
```

### Blake2b Hashing Algorithm

**Why Blake2b?**
- **Fast**: designed for speed in software
- **Secure**: Cryptographically secure (unlike xxHash)
- **Compact**: 16-byte digest = 32 hex characters
- **Collision-resistant**: Suitable for cache key deduplication

**Implementation** (lines 71-88):

```python
def _blake2b_pickle_hash(args, kwargs):
    hasher = hashlib.blake2b(digest_size=16)  # 16 bytes = 32 hex chars

    # Fast paths for primitives (no JSON overhead)
    for arg in args:
        if type(arg) is str:
            hasher.update(b"str:" + arg.encode("utf-8"))
        elif type(arg) is int:
            hasher.update(b"int:" + arg.to_bytes(...))
        # ... other primitive types
        else:
            # Complex types → JSON (secure fallback)
            hasher.update(json.dumps(arg, sort_keys=True).encode())

    return hasher.hexdigest()  # 32-char hex string
```

---

## L1 Cache Layer (In-Memory)

**File:** `src/cachekit/l1_cache.py`

### Architecture

```
┌─────────────────────────────────────────┐
│ L1 Cache (In-Memory, Per-Process)       │
│ • Stores bytes (encrypted or plaintext) │
│ • OrderedDict for LRU eviction          │
│ • Thread-safe with RLock                │
│ • TTL-aware (respects Redis TTL)        │
│ • Memory-bounded (100MB default)        │
│ • Namespace-isolated                    │
│ • Size estimation: len(bytes) O(1)      │
└─────────────────────────────────────────┘
            ↓ (on miss)
┌─────────────────────────────────────────┐
│ L2 Backend (Pluggable Storage Layer)    │
│ • RedisBackend                          │
│ • CachekitIOBackend (HTTPS, managed)    │
│ • One network round trip per operation  │
│ • Bytes-based protocol (BaseBackend)    │
│ • Persistent across process restarts    │
└─────────────────────────────────────────┘
```

### Storage Architecture

**L1 Cache Storage (Bytes-Only, with a backend configured):**

L1-only mode (`backend=None`) skips this layer: it stores the Python object itself and returns it on a hit without deserializing.

- **Before refactor**: Stored Python objects → recursive `sys.getsizeof()` for size estimation
- **After refactor**: Stores bytes (encrypted or plaintext) → `len(bytes)` for size estimation
- **Performance improvement**: O(1) size calculation vs recursive traversal
- **Security improvement**: Encrypted bytes at rest (decrypt-at-read-time only)
- **Kept entries**: L1 stores, admits and evicts envelopes. The first L1 hit on a plaintext entry of the default serializer with integrity checking on decodes the envelope as every read does: `ByteStorage.retrieve_data()` checks the envelope and returns the MessagePack its checksum covers, and the Rust decode (`unpackb_standard`) bounds and decodes it in one pass. When the verified MessagePack is no longer than the envelope, L1 then holds it in the envelope's place (`VerifiedPayload`, same expiry and LRU place), and later hits skip the decompress and checksum; otherwise L1 keeps the envelope. The auto serializer does the same for its plain MessagePack envelopes, verifying with `ByteStorage.retrieve()` (it reads the format the envelope names) and decoding with its own one-pass Rust decode (`unpackb_auto`), which runs its object hook only on maps holding one of that hook's marker keys; its NumPy, Arrow, DataFrame and Series entries keep the envelope and are verified on every hit. The orjson serializer keeps the JSON its xxHash3-64 checksum verified, which is always shorter than its envelope, so later hits skip the checksum. A kept entry records the serializer that verified it, and only that serializer decodes it. Every hit still runs the bounded decode. Compressible values are usually longer as MessagePack, so they keep the envelope; small and incompressible ones switch. The swap never grows an entry, so L1 never holds fewer entries than it would hold envelopes, and it never touches an entry stored or removed since the hit read it. Bytes from L2, and bytes still held as bytes, never skip that check: L1 marks a kept entry by its type, which no backend returns

**Hierarchical Read Path:**
1. Check L1 cache (bytes) → if hit, deserialize and return (on a plaintext cache with integrity checking on, the first hit keeps the payload it verified where the serializer allows: every orjson entry, and a default or auto MessagePack entry no longer than its envelope, but never an auto NumPy, Arrow, DataFrame or Series entry. Later hits on a kept payload skip the checksum, and for MessagePack the decompress; see Kept entries above)
2. If L1 miss, check L2 backend (bytes) → if hit, deserialize, populate L1 with bytes, return
3. If L2 miss, execute function → serialize to bytes → store in L2 and L1 → return

### Performance Impact

With a backend configured, an L1 hit deserializes the cached bytes, an L2 hit adds a lookup in the configured backend before that, and a miss runs your function. See [Performance Characteristics](#performance-characteristics) below.

---

## Backend Abstraction Layer (L2 Storage)

**Files:** `src/cachekit/backends/base.py`, `src/cachekit/backends/redis_backend.py`

### Protocol-Based Design

cachekit uses a pluggable backend layer using PEP 544 protocol-based abstraction. This enables custom storage backends beyond Redis.

**BaseBackend Protocol:**
```python
from typing import Optional, Protocol, runtime_checkable

@runtime_checkable
class BaseBackend(Protocol):
    def get(self, key: str) -> Optional[bytes]: ...
    def set(self, key: str, value: bytes, ttl: Optional[int] = None) -> None: ...
    def delete(self, key: str) -> bool: ...
    def exists(self, key: str) -> bool: ...
```

**Design Principles:**
- **Bytes-only interface**: Language-agnostic, no Python-specific types
- **Stateless operations**: No connection management in protocol
- **Simple and focused**: Four operations only (get/set/delete/exists)
- **Works for any backend**: Redis, CacheKit Cloud, File, Memcached, Google Cloud Storage, S3, custom implementations

### RedisBackend

**File:** `src/cachekit/backends/redis_backend.py`

**Features:**
- Implements BaseBackend protocol using existing CacheClientProvider
- Reuses connection pooling, thread affinity, retries from existing infrastructure
- Validates REDIS_URL with actionable error messages
- Wraps all Redis exceptions in BackendError with operation context

**Usage:**
```python notest
from cachekit.backends import RedisBackend
from cachekit import cache

# Default: reads REDIS_URL from environment
backend = RedisBackend()

# Or provide URL explicitly
backend = RedisBackend(redis_url="redis://localhost:6379")

# Use with decorator
@cache(backend=backend)
def my_function():
    return expensive_computation()  # illustrative - not defined
```

### Configuration Modes

**L1+L2:** Fast L1 cache + distributed L2 backend, once a backend is set (`REDIS_URL` or another selector)
```python
@cache  # L1 enabled, L2 = the configured backend (e.g. Redis from REDIS_URL)
def production_function():
    return result
```

**L2-only:** Distributed caching without process memory. Needs a backend set (`REDIS_URL` or another selector): with nothing configured this caches nothing
```python notest
from cachekit.config.nested import L1CacheConfig

@cache(l1=L1CacheConfig(enabled=False))  # L2 = the configured backend, no L1
def memory_constrained_function():
    return result  # illustrative - not defined
```

**L1-only:** Local development, no Redis required
```python notest
@cache(backend=None)  # backend=None means L1-only mode
def local_dev_function():
    return result  # illustrative - not defined
```

**Observability-only:** No caching, metrics/circuit breaker only
```python notest
from cachekit.config.nested import L1CacheConfig

@cache(l1=L1CacheConfig(enabled=False), backend=None)  # No caching
def observability_function():
    return result  # illustrative - not defined
```

---

## Serialization Path

**Files:** `src/cachekit/serializers/standard_serializer.py`, `rust/src/python_bindings.rs` (cachekit-core's ByteStorage)

cachekit v0.1.0 uses only:

1. **StandardSerializer** (`"raw"`, default)
   - MessagePack for Python objects
   - ByteStorage (Rust) for compression + checksums
   - Ultra-optimized NumPy path (bypasses Rust)

2. **EncryptionWrapper** (`"encrypted"`)
   - Wraps StandardSerializer
   - AES-256-GCM client-side encryption

### Serialization Paths

#### Path 1: NumPy ULTRA-OPTIMIZED

**File:** `standard_serializer.py`, lines 190-206

```python notest
import numpy as np

def _serialize_numpy(self, arr: np.ndarray) -> bytes:
    # Skip Rust ByteStorage entirely

    # Binary format: [header][dtype][shape][raw_bytes]
    # Illustrative pseudocode showing the conceptual structure
    return (
        b"NUMPY_RAW" +
        dtype_len + dtype_str +  # dtype metadata
        shape_len + shape_data +  # shape metadata
        arr.tobytes()  # Zero-copy raw bytes
    )
```

**Why Skip Rust?**
- NumPy arrays already binary-efficient
- Random data doesn't compress well

#### Path 2: General Objects (MessagePack + Rust)

```python notest
import msgpack

# Python layer
msgpack_data = msgpack.packb(obj)

# Rust layer (cachekit-core ByteStorage) - conceptual flow:
# 1. LZ4 compress
# 2. xxHash3-64 checksum
# 3. Create StorageEnvelope {
#      compressed_data,
#      checksum: [u8; 8],
#      original_size: u32,
#      format: "msgpack"
#    }
# 4. Serialize envelope (MessagePack)
```

---

## L2 Backend Operations

**Files:** `src/cachekit/backends/redis_backend.py`, `src/cachekit/connection.py`

### Backend Abstraction Flow

**CacheHandler → L2 Backend → Storage:**
```python notest
from typing import Optional

# CacheHandler delegates to L2 backend
if l2_backend is not None:
    data = l2_backend.get(cache_key)  # Returns bytes or None

# RedisBackend implementation
class RedisBackend:
    def get(self, key: str) -> Optional[bytes]:
        client = self._client_provider.get_sync_client()
        return client.get(key)  # Returns bytes
```

### Thread Affinity Optimization (RedisBackend)

**Implementation:**
- Each thread gets its own Redis connection
- Thread-local storage eliminates pool lock contention

### Connection Pool Config

`RedisBackendConfig` defaults (full table: [Redis backend](backends/redis.md)):

```yaml
connection_pool_size: 50     # CACHEKIT_CONNECTION_POOL_SIZE; a full pool waits socket_timeout
socket_timeout: 5.0          # seconds, CACHEKIT_SOCKET_TIMEOUT
socket_connect_timeout: 5.0  # seconds, CACHEKIT_SOCKET_CONNECT_TIMEOUT
socket_keepalive: true       # SO_KEEPALIVE on TCP connections, not unix://
```

### Graceful Backend Error Handling

**BackendError Exception:**
- Contains operation context (operation, key)
- Serializable across network boundaries
- Provides actionable error messages

**Example:**
```python notest
from cachekit.backends.base import BackendError

try:
    data = backend.get(cache_key)  # backend = previously defined backend instance
except BackendError as e:
    logger.warning(f"Backend error: {e}")
    # Graceful degradation: execute function without cache
```

---

## Deserialization Path

**Files:** `src/cachekit/serializers/standard_serializer.py`, `rust/src/python_bindings.rs` (cachekit-core's ByteStorage), `rust/src/msgpack_decode.rs`

### Deserialization Flow

```python notest
from typing import Any

def deserialize(data: bytes, metadata) -> Any:
    # ULTRA-FAST: NumPy arrays
    if data.startswith(b"NUMPY_RAW"):
        # Parse header + np.frombuffer()
        return reconstruct_numpy(data)  # illustrative - not defined

    # Rust envelope path. StandardSerializer reads with retrieve_data(), which skips the format;
    # AutoSerializer reads with retrieve(), which also returns the format it dispatches on.
    original_data = ByteStorage.retrieve_data(data)  # illustrative - Rust FFI
    # ↓ Rust layer:
    #   1. Deserialize envelope (MessagePack)
    #   2. Security checks (size, compression ratio)
    #   3. LZ4 decompress
    #   4. xxHash3-64 validate
    #   5. Size validate

    # MessagePack decode (StandardSerializer): one Rust pass that enforces the untrusted-decode
    # bounds (nesting <= 1,024; no header claiming more than the input can back), builds the
    # Python objects, and runs the datetime hook only on maps holding a marker key. A datetime, date
    # or time in the exact bytes cachekit writes it revives itself, with the same fromisoformat. A
    # decode that fails re-runs the structure walk over the whole input, so the walk's error wins.
    # AutoSerializer (unpackb_auto) and interop reads (unpackb_interop) run the same pass with
    # their own hooks and marker keys.
    return unpackb_standard(original_data, MSGPACK_MAX_NESTING, _standard_object_hook)  # illustrative
```

### Security Protections

**Decompression Bomb Protection:**
- Max uncompressed: 512MB
- Max compressed: 512MB
- Max compression ratio: 1000x

**Checksum Validation:**
- xxHash3-64 hash verification
- Detects data corruption in the **payload bytes** only. The envelope's own `format` and
  `original_size` fields sit outside it, as does the plaintext CK header — see *Deserialization failed* in
  [error-codes.md](error-codes.md) for how the decode path handles that.

**Test Coverage:**
- ByteStorage module: 82% LLVM coverage (all production paths tested)
- Encryption modules: Full integration test coverage (15 tests)
- Security validation: 16 comprehensive tests for corruption detection, size limits, and bomb protection
- Note: PyO3 cdylib architecture prevents LLVM coverage measurement of encryption modules (known limitation)

---

## Performance Characteristics

### Latency

For measured latencies, see the Performance Guide's [GitHub-Hosted Runner](performance.md#github-hosted-runner) table; for deterministic instruction counts per path, see its [Instruction Budgets](performance.md#instruction-budgets). Because every hit with a backend configured deserializes the bytes L1 holds, an L1 hit with a backend costs far more than an L1-only hit.

### Compression Ratios

| Data Type | Typical Ratio | Notes |
|-----------|---------------|-------|
| JSON-like dicts | 3-5x | Text compresses well |
| NumPy arrays | 1.0-1.2x | Skip compression |
| DataFrames | 4-8x | Column-wise excellent |
| Time series | 10-20x | Highly compressible |

---

## Error Handling

### Graceful Degradation

> [!IMPORTANT]
> Cache failures should **never** break the application.

### Error Scenarios

1. **Redis Connection Failed** → Execute function; the result is still stored in L1, unless Redis was down when the backend was first built (then nothing is cached)
2. **Lock Acquisition Timeout** → Execute without lock (thundering herd risk accepted)
3. **Serialization Failed** → Return result, skip caching
4. **Deserialization Failed** → Execute function as if cache miss

### Circuit Breaker

**States:**
- **CLOSED**: Normal operation (requests allowed)
- **OPEN**: Too many failures (L2 skipped: L1 hits still served, an L1 miss runs the function)
- **HALF_OPEN**: Testing recovery (limited requests)

---

## File Reference Guide

**Decorator Layer:**
- `src/cachekit/decorators/intent.py` - Entry point, intent resolution
- `src/cachekit/decorators/wrapper.py` - Core sync/async wrapper logic
- `src/cachekit/decorators/orchestrator.py` - Reliability features

**Caching Layer:**
- `src/cachekit/key_generator.py` - Blake2b key generation
- `src/cachekit/l1_cache.py` - In-memory bytes cache (L1)
- `src/cachekit/cache_handler.py` - L1/L2 orchestration, deserialization

**Backend Layer (L2 Storage):**
- `src/cachekit/backends/base.py` - BaseBackend protocol, BackendError exception
- `src/cachekit/backends/redis_backend.py` - RedisBackend implementation
- `src/cachekit/backends/__init__.py` - Backend exports

**Serialization Layer:**
- `src/cachekit/serializers/standard_serializer.py` - StandardSerializer (MessagePack + ByteStorage)
- `src/cachekit/serializers/encryption_wrapper.py` - EncryptionWrapper (AES-256-GCM)
- `rust/src/python_bindings.rs` - bindings to cachekit-core's ByteStorage (LZ4 + xxHash3-64) and encryption
- `rust/src/msgpack_decode.rs` - StandardSerializer's bounded one-pass MessagePack decode

**Connection Layer:**
- `src/cachekit/connection.py` - Redis connection pooling (used by RedisBackend)
- `src/cachekit/reliability/` - Circuit breaker

---

## See Also

- [Performance Guide](performance.md) - Real latency measurements and optimization strategies
- [Comparison Guide](comparison.md) - How cachekit's architecture compares to alternatives
- [Backend Guide](backends/README.md) - Implement custom storage backends
- [Serializer Guide](serializers/README.md) - Choose the right data format
- [Circuit Breaker](features/circuit-breaker.md) - Failure protection mechanism
- [Distributed Locking](features/distributed-locking.md) - Cache stampede prevention

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](README.md)**

</div>
