"""S3 backend for cachekit.

Stores each cache entry as one S3 object, in the bytes and under the name the file backend uses,
on AWS S3 or any store that serves the S3 API at an ``endpoint_url``. Authenticates through
boto3's default credential chain. Requires the ``s3`` extra: ``pip install 'cachekit[s3]'``.

Public API:
    - S3Backend: Main backend implementation
    - S3BackendConfig: Configuration class

Example:
    >>> from cachekit.backends.s3 import S3Backend, S3BackendConfig
    >>> config = S3BackendConfig(bucket="my-cache-bucket", prefix="cachekit/")
    >>> backend = S3Backend(config)  # doctest: +SKIP
    >>> backend.set("key", b"value", ttl=60)  # doctest: +SKIP
"""

from __future__ import annotations

from cachekit.backends.s3.backend import S3Backend
from cachekit.backends.s3.config import S3BackendConfig

__all__ = [
    "S3Backend",
    "S3BackendConfig",
]
