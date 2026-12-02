"""S3 backend implementation for cachekit.

One S3 object per cache entry, in the file backend's entry format: a 14-byte header that carries
the expiry, then the payload, named by the BLAKE2b-128 hex of the cache key. Implements
BaseBackend protocol.
"""

from __future__ import annotations

import hashlib
import struct
import time
from typing import Any

# The entry format has one definition, the file backend's: an object this backend writes is the
# file that backend would write, so the header is built and judged by the same code.
from cachekit.backends.file.backend import FORMAT_VERSION, HEADER_SIZE, MAGIC, FileBackend, _has_unknown_transform
from cachekit.backends.s3.config import S3BackendConfig
from cachekit.backends.s3.error_handler import classify_s3_error, error_response

_CONTENT_TYPE = "application/octet-stream"
_HEADER_RANGE = f"bytes=0-{HEADER_SIZE - 1}"


def _build_client(config: S3BackendConfig) -> Any:
    """An S3 client on boto3's default credential chain, which sends each request once.

    The retry settings are explicit, so ``AWS_MAX_ATTEMPTS`` and ``AWS_RETRY_MODE`` do not reach
    this client. The session is the client's own: boto3's shared default session is not safe to
    build clients from on several threads at once.

    Raises:
        ImportError: If boto3 is not installed.
    """
    try:
        import boto3.session
        from botocore.config import Config
    except ImportError as exc:
        raise ImportError("S3Backend requires boto3. Install it with: pip install 'cachekit[s3]'") from exc
    return boto3.session.Session().client(
        "s3",
        endpoint_url=config.endpoint_url,
        region_name=config.region,
        config=Config(
            retries={"total_max_attempts": 1, "mode": "standard"},
            connect_timeout=config.timeout,
            read_timeout=config.timeout,
        ),
    )


def _is_absent(exc: Exception, header_only: bool) -> bool:
    """Whether a failed read means there is no entry: no such object, or no header in an empty one.

    A 404 for the bucket itself is not a miss. S3 names which of the two is absent, so a wrong
    bucket name raises instead of reading as an empty cache.
    """
    status, code = error_response(exc)
    if status == 404:
        return code != "NoSuchBucket"
    # An empty object has no byte range to serve, so a ranged read of it is refused.
    return header_only and status == 416


class S3Backend:
    """S3 backend implementing BaseBackend protocol, for AWS S3 and S3-compatible stores.

    Each entry is one object named ``<prefix><BLAKE2b-128 hex of the key>``, holding the bytes the
    file backend would write for the same key, value and expiry. Expiry is checked on read: an
    expired entry is a miss. No read deletes anything, so expired entries stay until a bucket
    lifecycle rule removes them (see docs/backends/s3.md).

    Authentication is boto3's default credential chain only. The backend retries no request: a
    failed one raises a ``BackendError`` and the next call tries again.

    Examples:
        Create a backend (requires credentials and a bucket):

        >>> from cachekit.backends.s3 import S3Backend, S3BackendConfig
        >>> backend = S3Backend(S3BackendConfig(bucket="my-cache-bucket"))  # doctest: +SKIP
        >>> backend.set("key", b"value", ttl=60)  # doctest: +SKIP
        >>> backend.get("key")  # doctest: +SKIP
        b'value'
        >>> backend.delete("key")  # doctest: +SKIP
        True
    """

    def __init__(self, config: S3BackendConfig | None = None) -> None:
        """Initialize S3Backend. Builds the client and sends no request to S3.

        A missing credential does not fail here: it raises on the first operation.

        Args:
            config: Optional configuration. Defaults to loading from environment.

        Raises:
            ImportError: If boto3 is not installed.
            BackendError: If boto3 cannot build a client from the configuration.
        """
        self._config = config or S3BackendConfig.from_env()
        try:
            self._client = _build_client(self._config)
        except ImportError:
            raise
        except Exception as exc:
            raise classify_s3_error(exc, operation="init") from exc
        self._bucket = self._config.bucket
        self._prefix = self._config.prefix

    def _object_key(self, key: str) -> str:
        """The key's object: the prefix, then the file backend's name for the key."""
        return self._prefix + hashlib.blake2b(key.encode("utf-8"), digest_size=16).hexdigest()

    def _read(self, operation: str, key: str, header_only: bool) -> bytes | None:
        """Download the key's entry in one request, or its header alone; None for a miss.

        An expired or corrupt entry is a miss and stays where it is. Removing it safely needs a
        delete that is conditional on the object the read saw, and not every S3-compatible store
        honours one: an unconditional delete could remove an entry a writer stored in between.

        Raises:
            BackendError: If the request fails for any reason but the object being absent.
        """
        request: dict[str, str] = {"Bucket": self._bucket, "Key": self._object_key(key)}
        if header_only:
            request["Range"] = _HEADER_RANGE
        try:
            data: bytes = self._client.get_object(**request)["Body"].read()
        except Exception as exc:
            if _is_absent(exc, header_only):
                return None
            raise classify_s3_error(exc, operation=operation, key=key) from exc

        header = data[:HEADER_SIZE]
        if len(header) < HEADER_SIZE or header[0:2] != MAGIC or header[2] != FORMAT_VERSION:
            return None  # corrupt
        if _has_unknown_transform(header):
            return None  # a transform this reader does not implement
        expiry_timestamp = struct.unpack(">Q", header[6:14])[0]
        if expiry_timestamp > 0 and time.time() >= expiry_timestamp:
            return None
        return data

    def get(self, key: str) -> bytes | None:
        """Retrieve value from S3, in one GetObject request.

        Args:
            key: Cache key to retrieve.

        Returns:
            Bytes value if found and not expired, None otherwise.

        Raises:
            BackendError: If the request fails.
        """
        data = self._read("get", key, header_only=False)
        return None if data is None else data[HEADER_SIZE:]

    def set(self, key: str, value: bytes, ttl: int | None = None) -> None:
        """Store value in S3, replacing the key's object in one PutObject request.

        Args:
            key: Cache key to store.
            value: Bytes value to store.
            ttl: Time-to-live in seconds. None or 0 means no expiry.

        Raises:
            BackendError: If the TTL is out of range or the upload fails.
        """
        body = FileBackend._build_header(FileBackend._expiry_from_ttl(ttl)) + value
        try:
            self._client.put_object(Bucket=self._bucket, Key=self._object_key(key), Body=body, ContentType=_CONTENT_TYPE)
        except Exception as exc:
            raise classify_s3_error(exc, operation="set", key=key) from exc

    def delete(self, key: str) -> bool:
        """Delete key from S3.

        Args:
            key: Cache key to delete.

        Returns:
            True whenever the key is gone afterwards, whether or not it existed: S3's
            DeleteObject answers the same for both. A store that answers 404 for an absent
            object gets the same True.

        Raises:
            BackendError: If the request fails.
        """
        try:
            self._client.delete_object(Bucket=self._bucket, Key=self._object_key(key))
        except Exception as exc:
            if not _is_absent(exc, header_only=False):
                raise classify_s3_error(exc, operation="delete", key=key) from exc
        return True

    def exists(self, key: str) -> bool:
        """Check if key exists and is not expired, reading only the entry's 14-byte header.

        Args:
            key: Cache key to check.

        Returns:
            True if key exists and is not expired, False otherwise.

        Raises:
            BackendError: If the request fails.
        """
        return self._read("exists", key, header_only=True) is not None

    def health_check(self) -> tuple[bool, dict[str, Any]]:
        """Check that the bucket answers, by listing at most one object under the prefix.

        A listing needs ``s3:ListBucket``, the permission without which S3 answers a read of an
        absent object with 403 instead of 404. It also fails for a bucket that does not exist.

        Returns:
            Tuple of (is_healthy, details_dict) with latency_ms and backend_type.
        """
        details: dict[str, Any] = {"backend_type": "s3", "bucket": self._bucket}
        start = time.perf_counter()
        try:
            self._client.list_objects_v2(Bucket=self._bucket, Prefix=self._prefix, MaxKeys=1)
        except Exception as exc:
            details["error"] = str(classify_s3_error(exc, operation="health_check"))
        details["latency_ms"] = round((time.perf_counter() - start) * 1000, 2)
        return "error" not in details, details
