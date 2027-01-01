**[Home](../README.md)** › **[Serializers](README.md)** › **AutoSerializer**

# AutoSerializer

The AutoSerializer (`serializer='auto'`) extends the default MessagePack serialization with **Python-specific type detection and preservation**. Use it when your cache is Python-only and you want types like tuples, sets, frozensets, UUID, and NumPy arrays to survive cache roundtrips intact.

> [!TIP]
> If you're hitting tuple→list conversion, or a `TypeError` on a set or UUID, with the default serializer, `serializer='auto'` is the fix.

## Quick Start

```python notest
from cachekit import cache

@cache(serializer='auto', ttl=300)
def get_data():
    return {"tags": {"admin", "user"}, "created": datetime.now()}

result = get_data()
# Sets preserved: isinstance(result["tags"], set) → True
# Datetime preserved: isinstance(result["created"], datetime) → True
```

## What It Preserves

How the default `StandardSerializer` (MessagePack) and `AutoSerializer` handle Python-specific types:

| Type | Default (`"default"`) | Auto (`"auto"`) |
|------|:---------------------:|:---------------:|
| `tuple` | → `list` | Preserved |
| `set` | Raises `TypeError` | Preserved |
| `frozenset` | Raises `TypeError` | Preserved |
| `datetime` | Preserved | Preserved (ISO-8601 roundtrip, to the microsecond) |
| `date` / `time` | Preserved | Preserved |
| `UUID` | Raises `TypeError` | Preserved |
| `numpy.ndarray` | Not supported | Preserved (zero-copy binary) |
| `pandas.DataFrame` | Not supported | Preserved (columnar format), top-level value only |
| `pandas.Series` | Not supported | Preserved, top-level value only; sub-microsecond `datetime64[ns]` values are refused |

A pandas `Timestamp` is a `datetime` and is stored as one: it reads back as a `datetime`, exact to the microsecond. A `Timestamp` with non-zero nanoseconds raises `TypeError` at write, bare or inside any container, because the read would drop them and return another value. Round it first (`ts.floor("us")`) or cache its int nanoseconds (`ts.value`). `pd.NaT` is written without an error, but no read can parse it, so every read of it raises `SerializationError`, a miss under `@cache`.

A DataFrame or Series is encoded only as the whole cached value. Nested inside a dict, list or other container it raises `TypeError`; return it on its own, or convert it first (for example with `df.to_dict("list")`). A NumPy array has no such limit and can sit at any depth.

`TypeError` is what the serializer raises when you call it directly. Under `@cache` with a backend, the decorated function's result is returned but not cached, and the failure is logged: see [Serialization unsupported type](../error-codes.md#serialization-unsupported-type).

## How It Works

AutoSerializer uses **type markers** in the serialized data to preserve Python types:

```python notest
# set {1, 2, 3} is serialized as:
{"__set__": True, "value": [1, 2, 3], "frozen": False}

# frozenset({1, 2, 3}) is serialized as:
{"__set__": True, "value": [1, 2, 3], "frozen": True}

# datetime is serialized as:
{"__datetime__": True, "value": "2026-03-28T12:00:00+00:00"}

# tuple (1, 2) is serialized as:
{"__tuple__": True, "value": [1, 2]}
```

In a general value, tuples keep their marker at any depth, including inside a set or frozenset, so `frozenset({(1, 2)})` reads back as written. A tuple used as a dict key is not supported. The columnar DataFrame and Series format is the exception: a tuple in an index, a name or a column label is stored as a plain array.

These markers are Python-specific — other language SDKs (Rust, TypeScript, PHP) will see them as plain dicts, not as the original types.

`import cachekit` never imports numpy, pandas or pyarrow, even when they are installed. Writing an array, DataFrame or Series uses the module your code already imported. The first read of such an entry in a process imports the module it needs, so that read pays the import cost once. If that module is missing or fails to import, the read raises `SerializationError`, whose message names `pip install 'cachekit[data]'`, so a caller that treats `SerializationError` as a miss recomputes.

Without pyarrow, DataFrames use the columnar MessagePack format. That format and a Series store `datetime64[ns]` values as `Timestamp`s, so one with a sub-microsecond part raises `TypeError` at write. With pyarrow installed, a DataFrame uses the Arrow format, which keeps nanoseconds. If pyarrow is installed but fails to import, the first DataFrame write or Arrow read on each `AutoSerializer` logs a warning on the `cachekit.serializers.auto_serializer` logger. New DataFrames are then written in the columnar format, and reading an Arrow entry raises `SerializationError`.

## Set Size Bound

A set or frozenset holds at most 1,024 elements that are neither strings nor bytes, at most 8 of those that share one hash value, and the empty string `""` and empty bytes `b""` at most once each. No two of its frozensets may share a hash, and no two of its tuples may once a frozenset sits anywhere inside one of its tuples. Writing a set over any of these bounds raises `TypeError`; under `@cache` the result is returned but not cached, and the failure is logged (see [Serialization unsupported type](../error-codes.md#serialization-unsupported-type)). Reading one, which a forged entry or an earlier cachekit version can hold, raises `SerializationError`, which a cached read treats as a miss.

The writer also refuses elements that the round trip could make equal to another element, because such a set could cross these bounds only once read back, or read back with fewer elements than it held. A pandas `Timestamp` with nanoseconds raises `TypeError` wherever it sits (see [What It Preserves](#what-it-preserves)): `Timestamp`s that differ only in nanoseconds would read back as one `datetime`. A set or frozenset that holds an aware `datetime` whose UTC offset depends on `fold`, as an element or anywhere inside one of its tuples, raises `TypeError` too. That is a wall time its zone repeats or skips, such as 01:30 on the night New York leaves daylight saving time, at either `fold`. Python never finds such a `datetime` equal to one in another zone, but it reads back with its offset and without `fold`, so it can come back equal to another element. Convert it to UTC first (`dt.astimezone(timezone.utc)`). The same `datetime` outside a set is stored as before. An earlier cachekit version wrote such sets without an error: reading one either refuses it as above or returns fewer elements than were written.

The count takes every element that is not a string or bytes, whatever its type: an int, a float, a bool, `None`, a UUID, a tuple, a frozenset or a datetime. Ints, floats, UUIDs and tuples hash without a random seed, so a forged entry could choose colliding element hashes that make one read quadratic in the set's size. A stored set is a list, so it can also repeat an element, and every copy counts toward both bounds. Strings and bytes hash under a per-process secret, so a set of them is bounded only by the size bounds every read applies, except `""` and `b""`, which hash to 0 in every process. The secret holds while Python's hash randomization is on, its default: a process run with `PYTHONHASHSEED` set to a fixed value hashes strings and bytes predictably, so a forged entry could then flood a set of them too.

Honest elements can share a hash: `hash(-1) == hash(-2)`, so the 3-D offsets over -1 and -2, such as `(-1, -2, -1)`, put 8 tuples on one hash, the most the bound admits; 4-D offsets put 16 there and are refused. Frozensets get no such allowance, because comparing two of them costs more with every level they nest. So `{frozenset({-1}), frozenset({-2})}` is refused, and so is `{(-1, frozenset()), (-2, frozenset())}`, two tuples on one hash in a set whose tuples hold a frozenset. Tuples that hold only tuples and scalars keep the allowance: `{((0, -1), (0, -2)), ((0, -2), (0, -1))}` round-trips.

Checking a set adds cost to every read and every write of it. For a set of more than 8 ints, floats, UUIDs or other elements that are not strings, sorting their hashes dominates, and it can make decoding a large set several times slower. A set of only strings or only bytes pays a smaller per-element check. To cache more elements than the bounds admit, cache them as a list.

## When to Use

**Use `serializer='auto'` when:**
- Your cache is Python-only (no cross-language SDK sharing)
- You need set, frozenset, tuple or UUID type preservation
- You're caching NumPy arrays or pandas DataFrames
- Type fidelity matters more than cross-language compatibility

**Use `serializer='default'` (the default) when:**
- Multiple language SDKs share the same cache (Python + Rust + TypeScript)
- You only cache basic types (dicts, lists, strings, numbers)
- Cross-language interoperability is a requirement

## With Different Backends

AutoSerializer works with all backends — it's a serialization format choice, not a backend choice:

```python notest
from cachekit import cache

# L1-only
@cache(backend=None, serializer='auto', ttl=300)
def fn(): return {1, 2, 3}

# Redis
@cache(serializer='auto', ttl=300)
def fn(): return {1, 2, 3}

# Memcached
@cache(backend=memcached_backend, serializer='auto', ttl=300)
def fn(): return {1, 2, 3}
```

## Cross-Config Reads (integrity_checking Mismatch)

**When this applies.** With the default key derivation a mismatch isn't reachable through `@cache`: `integrity_checking` is part of the generated cache key, so a reader configured differently from the writer misses the entry and recomputes it. That segregation does **not** hold when the key is built with `key=` or `fast_mode` — those keys omit the flag, so two `@cache` sites differing only in `integrity_checking` share an entry and everything below applies. It also applies to direct `AutoSerializer.serialize()` / `.deserialize()` calls with hand-passed metadata. Omitting the metadata is not a way around a mismatch raise: an integrity-off reader given an enveloped entry and no metadata raises `EnvelopeShapeError` (a `SerializationError`) rather than return the envelope's internal fields as your value.

What happens when the reader's `integrity_checking` (see [API Reference](../api-reference.md#core-parameters)) differs from the writer's depends on which path the value takes, not on the direction of the mismatch:

| Value | Path | Mismatch in either direction |
|---|---|---|
| dict, list, str, set, datetime, … | MessagePack (+ envelope when integrity checking is on) | Raises `SerializationError` |
| `pandas.Series`; `pandas.DataFrame` without pyarrow | Columnar MessagePack (+ envelope when on) | Raises `SerializationError` |
| `pandas.DataFrame` with pyarrow | [ArrowSerializer](arrow.md) — always checksummed | Decodes; corruption always detected |
| `numpy.ndarray` | Raw buffer, checksummed only when the **writer** had it on | Decodes; corruption detected only if the writer had it on |

**MessagePack paths** fail closed. A reader with integrity checking off has no way to verify or unwrap an envelope, and a reader with it on treats bytes that fail envelope verification as corruption rather than guessing they might be plain MessagePack. (Only when no metadata is passed at all does an integrity-on reader fall back to decoding plain MessagePack.)

**DataFrames with pyarrow installed** (`pip install 'cachekit[data]'`) have no mismatch to fail on: ArrowSerializer always writes and validates an 8-byte xxHash3-64 checksum regardless of `integrity_checking`, so either reader decodes the entry and both still raise on corruption. What is *not* interchangeable on this path is pyarrow itself: a DataFrame written with pyarrow installed raises `SerializationError` when read by an install without it.

**NumPy arrays** are the exception to watch. The checksum is a prefix the *writer* adds when its flag is on; the reader verifies it if present and otherwise decodes the raw buffer. An array written with `integrity_checking=False` is therefore never verified — a flipped byte decodes into wrong values even for a reader with the flag on. The reader's setting buys it nothing here; protection depends entirely on the writer's.

In every case the checksum is unkeyed xxHash3-64: it detects corruption, not tampering. Anyone who can write to the backend can recompute it — see [Decryption failed](../error-codes.md#decryption-failed---authentication-tag-mismatch) for the encrypted path that does resist tampering.

See [Deserialization failed](../error-codes.md#deserialization-failed) for the exact error messages.

## Unsupported Types

AutoSerializer explicitly rejects types it can't handle safely:

- **Pydantic models**: Use `.model_dump()` first. See [Pydantic guide](pydantic.md).
- **ORM models** (SQLAlchemy, Django): Convert to dict.
- **Custom classes**: Use `dataclasses.asdict()` or implement a [custom serializer](custom.md).

---

## See Also

- [Default Serializer (StandardSerializer)](default.md) — Cross-language MessagePack
- [ArrowSerializer](arrow.md) — Optimized for large DataFrames
- [Serializer Overview](README.md) — Decision matrix

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](../README.md)**

</div>
