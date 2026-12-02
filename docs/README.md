<div align="center">

# cachekit Documentation

The canonical CacheKit Python docs are at [docs.cachekit.io](https://docs.cachekit.io/python/quickstart/), which is not live yet; until it is, the pages here are the reference.

> **Smart caching that just works — from simple to advanced**

</div>

---

## Quick Navigation

| Audience | Guide |
|:---------|:------|
| Just want to cache data | [Getting Started](getting-started.md) |
| Need API reference | [API Reference](api-reference.md) |
| Solving a problem | [Troubleshooting](troubleshooting.md) |
| Setting up infrastructure | [Configuration](configuration.md) |

---

## Backends

Choose your storage backend:

| Guide | Description |
|:------|:------------|
| [Backend Overview](backends/README.md) | Comparison and selection guide |
| [Redis](backends/redis.md) | Self-hosted, production-grade, connection pooling |
| [File](backends/file.md) | Local filesystem, zero dependencies |
| [Memcached](backends/memcached.md) | High-throughput, consistent hashing |
| [Google Cloud Storage](backends/gcs.md) | Durable, one object per entry, no server |
| [S3](backends/s3.md) | Durable, one object per entry, no server; Amazon S3 and S3-compatible stores |
| [CacheKit Cloud](backends/cachekitio.md) | Managed, zero infrastructure |
| [L1-Only (None)](backends/none.md) | In-memory only, no external services |
| [Custom](backends/custom.md) | Implement your own backend |

## Serializers

Choose how data is stored:

| Guide | Description |
|:------|:------------|
| [Serializer Overview](serializers/README.md) | Decision matrix |
| [Default (MessagePack)](serializers/default.md) | Cross-language, general-purpose |
| [Auto (Python types)](serializers/auto.md) | Preserves sets, datetime, UUID, NumPy |
| [OrjsonSerializer](serializers/orjson.md) | JSON-native, human-readable |
| [ArrowSerializer](serializers/arrow.md) | DataFrames (columnar, exact round trip) |
| [Encryption](serializers/encryption.md) | AES-256-GCM wrapper |
| [Pydantic Models](serializers/pydantic.md) | Caching Pydantic objects |
| [Custom](serializers/custom.md) | SerializerProtocol |

## Features

| Feature | Description |
|:--------|:------------|
| [Circuit Breaker](features/circuit-breaker.md) | Automatic failure protection |
| [Distributed Locking](features/distributed-locking.md) | Prevent thundering herd |
| [Zero-Knowledge Encryption](features/zero-knowledge-encryption.md) | Client-side AES-256-GCM |
| [Prometheus Metrics](features/prometheus-metrics.md) | Production observability |
| [Interop Mode](features/interop-mode.md) | Cross-SDK cache sharing with cachekit-ts/rs |
| [L1 Invalidation & SWR](features/l1-invalidation.md) | Invalidation scope, opt-in cross-process L1 eviction, stale-while-revalidate |
| [Reference Caching](features/reference-caching.md) | `@cache.local()` for non-serializable objects |
| [Rust Serialization](features/rust-serialization.md) | ByteStorage layer: LZ4, xxHash3, AES-256-GCM |
| [SSRF Protection](features/ssrf-protection.md) | URL allowlisting for the CacheKit Cloud backend |
| [Write-Behind](features/write-behind.md) | Opt-in `write_behind=True`: a miss returns before its L2 write lands |

## Architecture & Reference

| Document | Description |
|:---------|:------------|
| [Data Flow Architecture](data-flow-architecture.md) | L1+L2 dual-layer caching internals |
| [Performance](performance.md) | Benchmarks and optimization |
| [Comparison](comparison.md) | vs. lru\_cache, aiocache, cachetools |
| [Error Reference](error-codes.md) | Exceptions cachekit raises or logs |
| [Free-Threaded CPython](free-threading.md) | Support status, concurrency audit, CI safety net |

---

## Documentation Map

```
docs/
├── getting-started.md                # Tutorial (start here)
├── api-reference.md                  # Complete API docs
├── configuration.md                  # Environment setup
├── troubleshooting.md                # Error solutions
│
├── backends/
│   ├── README.md                    # Backend overview (auto-rendered)
│   ├── redis.md, file.md           # Built-in backends
│   ├── memcached.md, cachekitio.md # Optional backends
│   ├── gcs.md                      # Google Cloud Storage (optional)
│   ├── s3.md                       # Amazon S3 and S3-compatible stores (optional)
│   ├── none.md                     # L1-only mode
│   └── custom.md                   # Custom backend guide
│
├── serializers/
│   ├── README.md                    # Serializer overview (auto-rendered)
│   ├── default.md, auto.md         # Built-in serializers
│   ├── orjson.md, arrow.md         # Specialized serializers
│   ├── encryption.md               # AES-256-GCM wrapper
│   ├── pydantic.md                 # Pydantic patterns
│   └── custom.md                   # Custom serializer
│
├── features/                         # Feature deep dives
├── data-flow-architecture.md         # How it works
├── performance.md                    # Benchmarks
└── comparison.md                     # vs. alternatives
```
