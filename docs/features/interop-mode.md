**[Home](../README.md)** › **Features** › **Interop Mode**

# Interop Mode — Cross-SDK Cache Sharing

**Released** — see the [changelog](../../CHANGELOG.md) for the interop entry · Implements [interop/v1](https://github.com/cachekit-io/protocol/blob/main/spec/interop-mode.md)

> [!NOTE]
> **Canonical reference:** the cross-SDK rules live in the docs.cachekit.io guide [Using Interop Mode](https://docs.cachekit.io/concepts/using-interop-mode/) and the normative [interop/v1 specification](https://github.com/cachekit-io/protocol/blob/main/spec/interop-mode.md). This page covers the Python API in detail; where it and those two disagree, they win.

## TL;DR

Interop mode is the opt-in path that lets cachekit-py share cache entries **byte-identically** with cachekit-rs and cachekit-ts. Keys become `{namespace}:{operation}:{args_hash}` and values become one plain MessagePack document — no Python-internal framing, readable by any language with a MessagePack library.

```python
from cachekit import cache
from cachekit.backends import RedisBackend

@cache(interop="get_user", namespace="users", ttl=300, backend=RedisBackend())
def get_user(user_id: int, include_profile: bool = False):
    return db.fetch(user_id)

assert get_user(42) == {"id": 42, "name": "alice"}
```

> [!WARNING]
> **Pass the backend explicitly.** Without `backend=`, a decorator resolves Redis from `CACHEKIT_REDIS_URL` or `REDIS_URL`, or from `redis://localhost:6379` when nothing is configured, through the default provider. That path is a tenant-scoped wrapper that prefixes every key with `t:default:`, a prefix no other SDK writes, so interop refuses it: decoration succeeds and the first call raises `ConfigurationError` (see [Guardrails](#guardrails-all-loud-none-silent)). `RedisBackend()` reads the same two variables and writes the bare key. Two things it does not do that the default path does: it takes no cross-process stampede lock ([Distributed Locking](distributed-locking.md)), and a no-argument `invalidate_cache()` deletes only the entries this process wrote or read, not every process's ([Whole-Function Invalidation](l1-invalidation.md#whole-function-invalidation)).

A Rust service using `#[cachekit(interop = "get_user", namespace = "users")]` or a TypeScript service using `wrap(fetchUser, { interop: "get_user", namespace: "users" })` reads and writes the **same entries**.

Default behavior is completely unchanged: functions that don't pass `interop=` keep auto-mode keys and the Python CK v3 frame, byte-for-byte.

---

## Two Modes

| | Auto mode (default) | Interop mode (opt-in) |
| :--- | :--- | :--- |
| Key format | `ns:{ns}:func:{module.qualname}:args:{hash}:{flags}` | `{namespace}:{operation}:{args_hash}` |
| Operation identity | Derived from the Python function path | **Explicit, user-supplied** |
| Value format | CK v3 frame + ByteStorage envelope (LZ4 + xxHash3-64) | **Plain MessagePack, no envelope** |
| Cross-SDK reads | ❌ Python-only | ✅ py / rs / ts |

## Choosing a Decorator Form

`interop=` is an ordinary [`DecoratorConfig`](../api-reference.md) field, so it rides **every** entry point — bare `@cache`, any intent preset, or the RORO `config=` form. Presets change the *runtime* profile (circuit breaker, monitoring, L1 tuning), never the wire bytes: in interop mode the value encoder is always the canonical interop MessagePack encoder, whatever the preset says.

| Form | Bytes on the wire | Why |
| :--- | :--- | :--- |
| `@cache(interop=..., namespace=...)` | ✅ Spec-identical | Baseline — key and value bytes come only from the interop/v1 spec |
| `@cache.production(interop=..., ...)` | ✅ Spec-identical | **Recommended.** Reliability profile (circuit breaker, monitoring) affects runtime only, never bytes |
| `@cache.minimal(interop=..., ...)` | ✅ Spec-identical | Its `integrity_checking=False` is a no-op here — see [Encryption](#encryption) |
| `@cache.secure(interop=..., ...)` | ✅ Spec-identical ciphertext | Encrypted interop bytes; cross-SDK readable with the same master key (and the same explicit tenant, if one is configured) |
| `@cache.io(interop=..., ...)` | ✅ Spec-identical | The CacheKit Cloud key validator accepts interop keys ([spec → CacheKit Cloud considerations](https://github.com/cachekit-io/protocol/blob/main/spec/interop-mode.md#saas-considerations)) |
| `@cache.local(...)` / `@cache(backend=None)` | ❌ Rejected loudly | No shared medium: `.local` raises `TypeError` (it accepts no `interop=`), `backend=None` raises `ConfigurationError` at decoration time |

**Recommended form** — spec-identical bytes plus the production reliability profile:

```python
from cachekit import cache
from cachekit.backends import RedisBackend

@cache.production(interop="get_user", namespace="users", ttl=300, backend=RedisBackend())
def get_user(user_id: int):
    return db.fetch(user_id)

assert get_user(42) == {"id": 42, "name": "alice"}
```

All three configuration styles accept it — bare `@cache(interop=..., ...)` (see the TL;DR), an intent preset (above), or RORO:

```python
from cachekit import DecoratorConfig

# RORO — interop= is a plain DecoratorConfig field
config = DecoratorConfig.production(interop="get_user", namespace="users", ttl=300)
assert config.interop == "get_user"
assert config.circuit_breaker.enabled  # production profile intact
```

## Operation Names Are a Contract (Shared Entries)

Interop keys are **deliberately function-identity-free**: the key is built from `(namespace, operation, args)` and nothing else — no module path, no function name, no decorator settings. That is the property that makes cross-SDK sharing work at all: a Rust service can't know your Python module path, so the key must not contain one.

The flip side: two *differently decorated* Python functions that declare the same `(namespace, operation)` and receive matching arguments read and write **the same entry — including L1** (same key, same process-wide per-namespace cache). There is nothing function-shaped to include: `generate_interop_key(namespace, operation, args)` takes no function at all — see [Manual Key/Value Helpers](#manual-keyvalue-helpers) for the byte-pinned demonstration.

Treat operation names like queue names or topic names: a **cross-team contract**, not a local variable. Two teams binding `users:get_user` had better agree on the argument list and the meaning of the cached value — the cache will not referee. If two functions must not share entries, give them different operation names.

**Encryption settings are part of that contract.** Every function — and every SDK — binding one `(namespace, operation)` must agree on encryption on/off, master key, and tenant (the implicit `"default"`, or the same explicit `deployment_uuid` everywhere). The failure mode is quiet: an encrypted-config reader treats a plaintext entry as an authentication failure — a miss, unless `fail_closed=True` — and overwrites it with ciphertext; a plaintext-config reader usually can't decode the ciphertext, recomputes, and **re-stores the value unencrypted at the same shared key**, silently defeating the zero-knowledge guarantee — and on those decode failures both sides evict each other's entries on every read. A rare small ciphertext instead parses as valid MessagePack and is served as a wrong value, with no rewrite.

## The Cross-SDK Contract

The contract for one operation is the operation name **plus** the effective argument list (arity, order, types):

- `namespace` and `operation` must match `^[a-z0-9][a-z0-9._-]{0,63}$` (lowercase only — enforced loudly at decoration time, never silently normalized). `ns` and `nsapi` are reserved as namespaces (operations, and namespaces such as `nsx`, are unaffected), because the CacheKit Cloud server parses a key starting `ns:` or `nsapi:` as namespace-prefixed ([cache-key-format.md → Server-Side Requirements](https://github.com/cachekit-io/protocol/blob/main/spec/cache-key-format.md#server-side-requirements)). Neither segment may contain `..` (`a..b` raises; a lone `.`, as in `app.v1`, is fine), because the server rejects `..` anywhere in a key. Both rules apply on every backend, so a namespace valid on one backend is valid on all.
- A `str` subclass is checked and keyed as its plain `str` value, so a `StrEnum` or `(str, Enum)` member `USERS = "users"` is the namespace `users`. Earlier releases put a `(str, Enum)` member's formatted name into the key on Python 3.11 and later (`NS.USERS:get_user:…`, a key no other SDK derives). Upgrading moves those functions to the correct key. The old entries are not deleted: they retire only by TTL (never, if none was set). To erase them on Redis, `SCAN` for the old prefix (here `NS.USERS:get_user:*`) and `UNLINK` the matches.
- Named arguments bind to their declared positions and **introspectable defaults are applied**: `get_user(42)`, `get_user(user_id=42)` and `get_user(42, include_profile=False)` all produce the same key.
- Arguments must fit the closed interop data model (int in `[-2^63, 2^64-1]`, float, str, bytes, bool, None, list/tuple, dict with str keys, set, tz-aware datetime, UUID; Python conveniences: Enum → value, Path → POSIX string, Decimal → string). Anything else raises `InteropError` **at call time** — interop mode never silently degrades to uncached execution. A subclass of `str`, `int`, `float`, `bytes` or `bytearray` is keyed as its plain base-type value, whatever methods it overrides; a dict whose keys become equal that way (possible only through an overridden `__eq__`/`__hash__`) raises `InteropError`. An object that only *reports* one of those types through `__class__` without subclassing it, such as a lazy proxy, is hashed through its own forwarded methods.
- Values are plain MessagePack: None, bool, int, float, str, bytes, list/tuple, dict with str keys, plus datetime/date/time as portable sentinel maps. Python-specific values (sets, custom classes, NumPy/pandas) raise `InteropError` at store time — they would not round-trip cross-SDK.

## Encryption

Encryption works unchanged — and cross-SDK. The AES-256-GCM plaintext is the plain MessagePack bytes (no ByteStorage step), the AAD is always exactly four components (`tenant_id`, `cache_key`, `"msgpack"`, `"False"`), and the ciphertext layout is `nonce(12) ‖ ciphertext ‖ tag(16)`.

```python
from cachekit.backends import RedisBackend

# Its own operation: every binder of one (namespace, operation) must agree on encryption.
@cache(
    interop="get_user_private",
    namespace="users",
    encryption=True,
    master_key=secret_key,
    single_tenant_mode=True,  # tenant_id "default" — the same literal every SDK derives from
    backend=RedisBackend(),
)
def get_user_private(user_id: int):
    return db.fetch(user_id)

assert get_user_private(42) == {"id": 42, "name": "alice"}
```

Three constraints, all fail-closed:

- **Single-tenant only.** Interop entries carry no metadata header, so the read path cannot recover a per-call tenant; `tenant_extractor` is rejected at decoration time. With no tenant configured, every SDK derives under the protocol literal `"default"` ([intent-presets.md § Master Key Input](https://github.com/cachekit-io/protocol/blob/main/spec/intent-presets.md#master-key-input), rule 5), so the same master key alone is enough to share encrypted entries across py, rs and ts.
- **An explicit tenant must be shared and canonical.** To scope keys to a deployment, set the same `deployment_uuid` (or `CACHEKIT_DEPLOYMENT_UUID`) in every SDK, already in canonical lowercase-hyphenated form (Python would otherwise normalize it before key derivation while other SDKs use the raw string — silently different keys). There is no machine-local fallback: a per-host value in a key-derivation input makes every cross-SDK read fail authentication, and that never heals. Under the default fail-open policy each failure is a miss that recomputes and overwrites the entry, so the services evict each other on every read; with `fail_closed=True` it raises a decryption error instead.
- **Config decides, bytes never do.** With encryption enabled, stored bytes are always treated as ciphertext and authenticated before any decode. There is no header to forge, so the CWE-757 downgrade class (see the auto-mode fail-closed read path in [zero-knowledge-encryption.md](zero-knowledge-encryption.md)) cannot exist here.

One thing no guardrail can catch: two *binders* of the same `(namespace, operation)` with different encryption configs. That mismatch is silent — see [Operation Names Are a Contract](#operation-names-are-a-contract-shared-entries).

**Integrity checking is a no-op in interop mode.** Interop values bypass the ByteStorage envelope entirely (no envelope, hence no metadata header and no xxHash3-64 checksum), so `.minimal`'s `integrity_checking=False` and `.production`'s `True` have no effect on interop entries. Without encryption, that means interop entries have **no corruption detection at all**: corrupted bytes that still parse as valid MessagePack are returned as valid values — under `.production` just as under `.minimal`. Tamper and corruption protection, when you need it, is AES-256-GCM: enable encryption, and every read is authenticated before decode.

## Guardrails (all loud, none silent)

| Situation | Behavior |
| :--- | :--- |
| Missing/invalid `namespace` or `operation`, including the reserved namespaces `ns` and `nsapi` and a segment containing `..` | `ConfigurationError` at decoration time |
| `interop=` combined with `key=`, `fast_mode`, `backend=None` (L1-only), or a non-default serializer | `ConfigurationError` at decoration time |
| Explicit deployment UUID not in canonical lowercase-hyphenated form | `ConfigurationError` at decoration time |
| Backend with a wire-level key prefix (e.g. Memcached `key_prefix`), including the default provider's tenant-prefixed Redis path that a decorator with no `backend=` resolves from `CACHEKIT_REDIS_URL`, `REDIS_URL` or `redis://localhost:6379` | `ConfigurationError` — checked at decoration when the backend is known (an explicit `backend=`), at the first call when it is resolved then (no `backend=`), **and re-checked per call**, including `invalidate_cache()` and `ainvalidate_cache()`, with or without arguments (a prefixed key is invisible to other SDKs, and the encryption AAD would bind the prefix, which no other SDK includes) |
| Out-of-model argument | `InteropError` at call time (function does **not** run) |
| Out-of-model return value | `InteropError` after the function runs (never "computed but silently never cached"), also when the call skips the backend because the circuit breaker rejected it, the backend could not be created, or the cache read failed |
| CK v3 frame found at an interop key | Diagnostic error, treated as a miss, entry overwritten (self-healing) |

## Manual Key/Value Helpers

For debugging, migrations, or out-of-band writers:

```python
from cachekit import generate_interop_key, encode_interop_value, decode_interop_value

# Byte-pinned by the protocol vectors (single_int / issue_example_object):
key = generate_interop_key("users", "get_user", [42])
assert key == "users:get_user:61598716255080080f6456eb065c2e51badfaa4320b0efe97469c29cffee8875"

data = encode_interop_value({"name": "alice", "age": 30})
assert data.hex() == "82a36167651ea46e616d65a5616c696365"  # canonical: sorted keys
assert decode_interop_value(data) == {"age": 30, "name": "alice"}
```

`decode_interop_value` accepts any well-formed document, canonical or not, in which no map holds more than 32 entries keyed by neither a string nor bytes. Padded widths, unsorted keys, a float32, an ext type, and a non-string map key such as `{1: 42}` all decode. The bound counts every key that is not a string or bytes, whatever its type: an int, a float, a bool, `None`, a MessagePack timestamp, another ext type or a revived datetime. Some of those (an int, a float, a MessagePack timestamp) hash without a random seed, so a forged entry could choose hashes that make one read quadratic in its key count; the data model writes only string keys. A map over the bound raises `InteropDecodeError`, as do trailing bytes after the one document. Under `@cache(interop=...)` that error reads as a cache miss: the function runs and its result overwrites the entry. The reader decodes the document in one pass in the Rust extension, under the nesting and size bounds every cachekit read applies to untrusted MessagePack. It builds a map whose keys are all strings or bytes as it reads it. From a map's first key of any other type it holds the map's pairs, and the bound counts them before any key is hashed, so a map over the bound is refused without the quadratic build.

## Conformance

Every build byte-verifies the implementation against the shared protocol vectors (`tests/unit/protocol/`): 44 key vectors, 6 value vectors, 34 must-error vectors, 6 non-canonical documents the reader must decode and 1 it must reject, the interop AAD vector, and a full HKDF-SHA256 → AES-256-GCM decrypt of the published cross-SDK ciphertext through the production Rust stack.

> **CacheKit Cloud note**: the api.cachekit.io cache-key validator accepts interop keys. The segment rules above (reserved `ns`/`nsapi` namespaces, no `..`) are what keep every interop key inside what it accepts — see the spec's [CacheKit Cloud considerations](https://github.com/cachekit-io/protocol/blob/main/spec/interop-mode.md#saas-considerations).
