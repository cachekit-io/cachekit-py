**[Home](../README.md)** › **[Serializers](README.md)** › **OrjsonSerializer**

# OrjsonSerializer

**JSON-optimized serializer** — Fast JSON serialization powered by Rust (the meteorjson library, a maintained fork of orjson). Ideal for JSON-heavy workloads and API response caching.

**Requires the `[json]` extra** — it installs [meteorjson](https://pypi.org/project/meteorjson/), an optional dependency:

```bash
pip install 'cachekit[json]'
# or
uv add 'cachekit[json]'
```

Without meteorjson installed, `get_serializer("orjson")` raises `ImportError: meteorjson is not installed. OrjsonSerializer requires the [json] extra: pip install 'cachekit[json]'`.

> [!NOTE]
> **The extra installs meteorjson, not orjson.** [meteorjson](https://github.com/trailofbits/meteorjson) is Trail of Bits' patched fork of orjson 3.13.0. orjson has published advisories and no fixed release ([GHSA-x24x-6cph-g679](https://github.com/advisories/GHSA-x24x-6cph-g679), [GHSA-gxwc-9pfr-x84p](https://github.com/advisories/GHSA-gxwc-9pfr-x84p), [GHSA-8w9h-qcf8-jg86](https://github.com/advisories/GHSA-8w9h-qcf8-jg86), [GHSA-xx49-6mph-j9xm](https://github.com/advisories/GHSA-xx49-6mph-j9xm)). cachekit never falls back to an installed orjson.
>
> - **Nothing to change in your cache configuration.** `serializer="orjson"`, `OrjsonSerializer` and the cache keys keep their names, and entries written with orjson still read back.
> - **If you pass `option=`,** write `import meteorjson` and `meteorjson.OPT_*`. The flags have the same names and values.
> - **If your own code imports orjson,** list it in your own dependencies: `cachekit[json]` no longer installs it.
> - **One value is written differently:** a `datetime.time` with 10,000 to 99,999 microseconds. orjson dropped a zero (`01:02:03.05` became `"01:02:03.50000"`); meteorjson writes `"01:02:03.050000"`. An entry orjson wrote keeps the old string until it expires.
> - **Support ends on 2027-05-31.** Trail of Bits maintains meteorjson until that date.

## Overview

**Best for:**
- API response caching (JSON-native data)
- Web application session data
- JSON-heavy configuration/metadata
- Cross-language compatibility (JSON ubiquitous)
- When human-readable format matters

**Performance characteristics:**
- Encoding: meteorjson, a Rust JSON library. The [Performance Guide](../performance.md#not-measured-here) publishes no timing for it against stdlib json or MessagePack
- Memory overhead: Low
- Network overhead: JSON format (larger than msgpack, but human-readable)

**Native type support:**
- datetime → ISO-8601 strings (automatic conversion)
- UUID → string representation
- Dataclass → dict (encoded by default; a hit returns the dict, not the dataclass)
- Sorted keys by default (deterministic caching)

## Basic Usage

```python
from cachekit import cache
from cachekit.serializers import OrjsonSerializer

@cache(serializer=OrjsonSerializer())
def get_api_data(endpoint: str):
    return fetch_json_api(endpoint)
```

**Example with datetime handling:**

```python notest
from cachekit import cache
from cachekit.serializers import OrjsonSerializer
from datetime import datetime

# Explicit OrjsonSerializer for JSON-heavy caching
@cache(serializer=OrjsonSerializer(), backend=None)
def get_api_response(endpoint: str):
    return {
        "status": "success",
        "data": fetch_external_api(endpoint),  # illustrative - not defined
        "timestamp": datetime.now(),  # Auto-converts to ISO string
        "metadata": {"cached": True}
    }

# JSON response is cached efficiently
response = get_api_response("/users/123")  # Cache miss: calls API
response = get_api_response("/users/123")  # Cache hit: fast retrieval
```

## Configuration Options

OrjsonSerializer supports meteorjson option flags for customization:

```python
import meteorjson
from cachekit.serializers import OrjsonSerializer

# Default: sorted keys for deterministic output (OPT_SORT_KEYS)
serializer = OrjsonSerializer()

# Pretty-printed JSON (debugging only - larger output)
serializer_debug = OrjsonSerializer(option=meteorjson.OPT_INDENT_2)

# Treat naive datetime as UTC
serializer_utc = OrjsonSerializer(option=meteorjson.OPT_NAIVE_UTC)

# Combine multiple options
serializer_multi = OrjsonSerializer(
    option=meteorjson.OPT_SORT_KEYS | meteorjson.OPT_NAIVE_UTC
)
```

## Supported Data Types

OrjsonSerializer handles JSON-compatible types plus extended types:

**Native JSON types** (work automatically):
- `dict`, `list`, `str`, `int`, `float`, `bool`, `None`
- Nested structures (dicts of lists of dicts, etc.)
- Unicode strings (emoji, international characters)

**Extended types** (auto-converted):
- `datetime` → ISO-8601 string (`"2025-01-15T12:30:45Z"`)
- `UUID` → string representation
- `dataclass` → dict (a hit returns the dict, not the dataclass)

**NOT supported.** Calling `serialize()` directly raises `TypeError`. A `@cache`-decorated call with a backend does not raise: it returns the value, caches nothing, and logs the failure ([Troubleshooting → Serialization Failures](../troubleshooting.md#common-errors)).
- `bytes` → use `StandardSerializer` instead
- Custom classes → convert to a dict (`dataclasses.asdict`, `model_dump`) or use a [custom serializer](./custom.md)
- `set`, `frozenset` → convert to `list` first

**Type checking example:**
```python
from cachekit.serializers import OrjsonSerializer

serializer = OrjsonSerializer()

# Works: JSON-compatible types
data = {"name": "Alice", "age": 30, "active": True}
serialized, metadata = serializer.serialize(data)

# Raises TypeError with helpful message
try:
    serializer.serialize({"binary": b"data"})
except TypeError as e:
    print(e)
    # "OrjsonSerializer only supports JSON types. Use StandardSerializer for binary data."
```

## Comparison with StandardSerializer

This table compares formats, not speed:

| Metric | OrjsonSerializer | msgpack+LZ4 | Note |
|--------|--------|-------------|------|
| Output size | Usually larger | Usually smaller | msgpack+LZ4 is compressed binary; small payloads can differ |
| Human-readable | Yes ✅ | No ❌ | JSON is text |
| Cross-language | Yes ✅ | Limited | JSON ubiquitous |

**When to prefer OrjsonSerializer:**
- JSON-native APIs (already producing JSON)
- Cross-language interoperability matters
- Human-readable cache inspection needed
- Trading usually larger cache entries for JSON compatibility

**When to prefer StandardSerializer:**
- Maximum compression needed
- Binary data (bytes, images, etc.)
- Smallest possible cache footprint

**Limitations:**
- JSON-compatible types only (dict, list, str, int, float, bool, None)
- NO binary data (`bytes`) → use StandardSerializer
- NO arbitrary Python objects → convert to a dict first
- Output is usually larger than msgpack+LZ4 (acceptable tradeoff for JSON interop)

---

## See Also

- [StandardSerializer](default.md) — General-purpose alternative with binary data support
- [ArrowSerializer](arrow.md) — DataFrame-optimized serializer
- [Encryption Wrapper](encryption.md) — Add zero-knowledge encryption to OrjsonSerializer
- [Performance Guide](../performance.md) — How cachekit's figures are measured

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](../README.md)**

</div>
