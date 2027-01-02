"""OrjsonSerializer - High-performance JSON serialization with meteorjson, a maintained fork of orjson.

This module provides fast JSON serialization using the meteorjson library (Rust-powered), which keeps
orjson 3.13.0's API. The serializer keeps its name: "orjson" is part of its cache keys and stored metadata.
Optimized for JSON-friendly data (dicts, lists, strings, numbers, booleans, None).

Integrity Protection:
- xxHash3-64 checksums protect against silent data corruption
- Checksum is computed on original data before storage
- Validation occurs during deserialization (detects bit flips, truncation, corruption)
- 8-byte overhead per cached item (faster than cryptographic hashes)
"""

from __future__ import annotations

from typing import Any, ClassVar

# Required dependency: meteorjson (fail-fast with install hint when the [json] extra is absent). No fallback to orjson:
# it has published advisories and no fixed release (GHSA-x24x-6cph-g679).
try:
    import meteorjson
except ImportError as e:  # pragma: no cover - only reachable without the [json] extra (behavior tested via subprocess)
    raise ImportError(
        "meteorjson is not installed. OrjsonSerializer requires the [json] extra: pip install 'cachekit[json]'"
    ) from e

import xxhash

from .base import SerializationError, SerializationFormat, SerializationMetadata, VerifiedPayload, immutable_buffer


class OrjsonSerializer:
    """High-performance JSON serialization using meteorjson with xxHash3-64 integrity protection.

    Implements SerializerProtocol via structural subtyping (PEP 544).
    No inheritance required - protocol compliance validated at runtime.

    Features:
    - Rust-powered JSON encoding (meteorjson)
    - Compact output (no whitespace)
    - Automatic datetime/UUID serialization
    - Streaming support for large objects
    - Predictable error messages for unsupported types
    - xxHash3-64 checksums for corruption detection

    Integrity Protection:
    - Format: [8-byte xxHash3-64 checksum][serialized data]
    - Checksum computed on original JSON bytes
    - Validation on deserialize detects bit flips, truncation, corruption
    - 8-byte overhead per cached item (faster than cryptographic hashes)

    Use Cases:
    - REST API response caching (JSON-native data)
    - Configuration caching (dict/list structures)
    - Simple data structures (no NumPy/DataFrames)
    - Production caching requiring integrity guarantees

    Limitations:
    - JSON-only: No binary data, custom objects, or complex types
    - No DataFrame optimization (use ArrowSerializer)
    - No NumPy optimization (use StandardSerializer)

    Protocol Compliance:
        serialize(obj) -> tuple[bytes, SerializationMetadata]
        deserialize(data, metadata=None) -> Any

    Examples:
        >>> serializer = OrjsonSerializer()
        >>> data, meta = serializer.serialize({"key": "value"})
        >>> isinstance(data, bytes)
        True
        >>> meta.format
        <SerializationFormat.ORJSON: 'orjson'>
        >>> result = serializer.deserialize(data)
        >>> result == {"key": "value"}
        True

        >>> # Corruption detection
        >>> data, _ = serializer.serialize({"key": "value"})
        >>> corrupted = data[:12] + b'X' + data[13:]  # Corrupt one byte
        >>> serializer.deserialize(corrupted)  # doctest: +SKIP
        Traceback (most recent call last):
        SerializationError: Checksum validation failed - data corruption detected
    """

    # Safe under encryption (ENC-2): configuration (enable_integrity_checking), not the bytes, fixes the
    # container it decodes after decryption.
    cross_sdk_compatible: ClassVar[bool] = True

    def __init__(self, option: int = meteorjson.OPT_SORT_KEYS, enable_integrity_checking: bool = True):
        """Initialize OrjsonSerializer.

        Args:
            option: meteorjson serialization options (bitwise OR of meteorjson.OPT_* flags)
                Default: OPT_SORT_KEYS for deterministic output
                Common options:
                - OPT_SORT_KEYS: Sort dictionary keys (reproducible output)
                - OPT_INDENT_2: Pretty-print with 2-space indentation (debugging)
                - OPT_NAIVE_UTC: Treat naive datetime as UTC
                - Combine with bitwise OR: OPT_SORT_KEYS | OPT_NAIVE_UTC
            enable_integrity_checking: Enable xxHash3-64 checksum validation (default: True)
                When True: 8-byte checksum overhead + validation cost (integrity guarantee)
                When False: No checksum (faster, use for @cache.minimal speed-first scenarios)

        Examples:
            >>> serializer = OrjsonSerializer()  # Default: integrity ON
            >>> serializer_fast = OrjsonSerializer(enable_integrity_checking=False)  # Speed-first
            >>> serializer_multi = OrjsonSerializer(option=meteorjson.OPT_SORT_KEYS | meteorjson.OPT_NAIVE_UTC)
        """
        self.option = option
        self.enable_integrity_checking = enable_integrity_checking

    def serialize(self, obj: Any) -> tuple[bytes, SerializationMetadata]:
        """Serialize object to JSON bytes with optional xxHash3-64 integrity protection.

        Args:
            obj: Python object to serialize (must be JSON-serializable)

        Returns:
            Tuple of (serialized bytes, metadata)
            Format (integrity ON): [8-byte xxHash3-64 checksum][JSON bytes]
            Format (integrity OFF): [JSON bytes]

        Raises:
            TypeError: If object type is not JSON-serializable (bytes, custom objects, etc.)
            SerializationError: If serialization fails (data encoding error)

        Examples:
            >>> serializer = OrjsonSerializer()
            >>> data, meta = serializer.serialize({"test": 123})
            >>> isinstance(data, bytes)
            True
            >>> len(data) > 8  # Has 8-byte checksum prefix
            True
            >>> meta.format.value
            'orjson'
        """
        try:
            # Serialize to JSON bytes
            json_data = meteorjson.dumps(obj, option=self.option)

            # Conditionally add integrity protection
            if self.enable_integrity_checking:
                # Compute xxHash3-64 checksum of original data (8 bytes)
                checksum = xxhash.xxh3_64_digest(json_data)
                # Envelope format: [checksum][data]
                envelope = checksum + json_data
            else:
                # No integrity checking - return raw JSON data
                envelope = json_data

            metadata = SerializationMetadata(
                serialization_format=SerializationFormat.ORJSON,
                compressed=False,  # OrjsonSerializer never uses ByteStorage; output is never compressed
                encrypted=False,  # Encryption is EncryptionWrapper's responsibility
                original_type="orjson",
            )
            return envelope, metadata
        except TypeError as e:
            # TypeError = unsupported type (bytes, custom objects, etc.)
            raise TypeError(
                f"Object of type {type(obj).__name__} is not JSON-serializable. "
                f"OrjsonSerializer supports: dict, list, str, int, float, bool, None, datetime, UUID"
            ) from e
        except ValueError as e:
            # ValueError = data encoding error
            raise SerializationError(f"Failed to serialize object to JSON: {e}") from e

    def deserialize(self, data: bytes | memoryview, metadata: SerializationMetadata | None = None) -> Any:
        """Deserialize JSON bytes with optional xxHash3-64 integrity validation.

        Args:
            data: Bytes from serialize() (with or without checksum envelope)
            metadata: Optional metadata (ignored - JSON is self-describing)

        Returns:
            Deserialized Python object

        Raises:
            SerializationError: If data is malformed, not valid JSON, or checksum validation fails

        Examples:
            >>> serializer = OrjsonSerializer()
            >>> data, _ = serializer.serialize({"test": 123})
            >>> result = serializer.deserialize(data)
            >>> result == {"test": 123}
            True
        """
        # No bytes() copy of unwrap's zero-copy memoryview, and no slice copy of the JSON in it: meteorjson and xxhash
        # read buffers. A mutable one is snapshotted, so the checksum and the decode judge the same bytes. bytes
        # skips the call, which costs more than the copy it saves on a small value.
        if type(data) is not bytes:
            data = immutable_buffer(data)
        try:
            if self.enable_integrity_checking:
                return meteorjson.loads(self._verified_json(data))
            # No integrity checking - deserialize directly
            # This handles both: data written with integrity=False AND backward compatible reads
            # If data has checksum but we're not validating, just try to parse as JSON
            return meteorjson.loads(data)
        except ValueError as e:  # meteorjson.JSONDecodeError is one
            raise SerializationError(f"Failed to deserialize JSON data: {e}") from e

    @staticmethod
    def _verified_json(data: bytes | memoryview) -> bytes | memoryview:
        """The JSON of a ``[8-byte xxHash3-64][JSON]`` envelope, as a view, once its checksum matches.

        Raises:
            SerializationError: The envelope is too short to hold a checksum and JSON, or the checksum does not
                match (corruption).
        """
        # Guard clause: Minimum size check (8 bytes checksum + at least 2 bytes JSON: {})
        if len(data) < 10:
            raise SerializationError(
                f"Invalid data: Expected at least 10 bytes (8-byte checksum + 2-byte JSON), got {len(data)} bytes"
            )
        json_data = data[8:]  # a view of a view; bytes, which only direct callers pass, copies as it always did
        if xxhash.xxh3_64_digest(json_data) != data[:8]:
            raise SerializationError("Checksum validation failed - data corruption detected")
        return json_data

    def _deserialize_keeping(self, data: bytes | memoryview, metadata: SerializationMetadata) -> tuple[Any, VerifiedPayload]:
        """What :meth:`deserialize` returns when integrity checking is on, plus the JSON its checksum verified, for
        the caller to keep and decode later without the checksum (:meth:`_deserialize_verified`). Every entry this
        serializer writes is that envelope, whatever its header (meteorjson reads none), so it never returns None. The
        kept JSON is the one copy of the payload a hit makes. Call it only for an integrity-on serializer. Raises
        SerializationError as deserialize does then.

        Examples:
            >>> serializer = OrjsonSerializer()
            >>> envelope, metadata = serializer.serialize({"test": 123})
            >>> value, kept = serializer._deserialize_keeping(envelope, metadata)
            >>> value, serializer._deserialize_verified(kept.data), len(kept) == len(envelope) - 8
            ({'test': 123}, {'test': 123}, True)
        """
        json_data = bytes(self._verified_json(immutable_buffer(data)))
        return self._deserialize_verified(json_data), VerifiedPayload(json_data, OrjsonSerializer)

    def _deserialize_verified(self, json_data: bytes) -> Any:
        """Decode JSON a decode in this process already verified (:meth:`_deserialize_keeping`), without the
        checksum. Raises SerializationError as deserialize does."""
        try:
            return meteorjson.loads(json_data)
        except ValueError as e:  # meteorjson.JSONDecodeError is one
            raise SerializationError(f"Failed to deserialize JSON data: {e}") from e
