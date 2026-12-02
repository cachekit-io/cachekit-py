"""S3 backend configuration.

Holds no credential fields: the backend authenticates through boto3's default credential chain.
"""

from __future__ import annotations

from pydantic import Field, field_validator
from pydantic_settings import SettingsConfigDict

from cachekit.backends.base_config import BaseBackendConfig, inherit_config

# S3 caps an object key at 1024 bytes of UTF-8; an entry's key is the prefix plus 32 hex characters.
MAX_PREFIX_BYTES: int = 1024 - 32


class S3BackendConfig(BaseBackendConfig):
    """S3 backend configuration.

    Attributes:
        bucket: Name of the bucket that holds the entries. Required.
        prefix: Object-key prefix, used verbatim (``"cache/"`` gives ``cache/<name>``). A storage
            location only: it does not change the cache key.
        endpoint_url: Endpoint of an S3-compatible store. Optional: without it the client
            addresses AWS S3.
        region: Region of the bucket. Optional: without it boto3 looks for one in
            ``AWS_DEFAULT_REGION`` and the shared config file.
        timeout: Seconds to wait for the server to connect, and between bytes of a response.

    Examples:
        Create with a bucket:

        >>> config = S3BackendConfig(bucket="my-cache-bucket")
        >>> config.prefix
        ''
        >>> config.timeout
        10.0

        Address an S3-compatible store:

        >>> S3BackendConfig(bucket="my-cache-bucket", endpoint_url="https://s3.example.com").endpoint_url
        'https://s3.example.com'
    """

    model_config = SettingsConfigDict(
        **inherit_config(BaseBackendConfig),
        env_prefix="CACHEKIT_S3_",
    )

    bucket: str = Field(
        ...,  # Required field
        min_length=1,
        description="Bucket that holds the cache entries (a name, not an s3:// URL)",
    )
    prefix: str = Field(
        default="",
        description="Object-key prefix, used verbatim; a storage location only",
    )
    endpoint_url: str | None = Field(
        default=None,
        description="Endpoint of an S3-compatible store; AWS S3 when unset",
    )
    region: str | None = Field(
        default=None,
        description="Region of the bucket; boto3's own lookup when unset",
    )
    timeout: float = Field(
        default=10.0,
        ge=0.1,
        le=600.0,
        description="Seconds to wait for a connection, and between bytes of a response",
    )

    @field_validator("bucket", mode="after")
    @classmethod
    def validate_bucket(cls, v: str) -> str:
        """Reject a URL or a path: the client would address a bucket of that literal name."""
        if "/" in v:
            raise ValueError("bucket must be a bucket name, without s3:// or a path; put a path in prefix")
        return v

    @field_validator("prefix", mode="after")
    @classmethod
    def validate_prefix(cls, v: str) -> str:
        """Reject a line break, and a prefix that leaves no room for the name within S3's key limit."""
        if "\r" in v or "\n" in v:
            raise ValueError("prefix must not contain a carriage return or line feed")
        if len(v.encode("utf-8")) > MAX_PREFIX_BYTES:
            raise ValueError(f"prefix must be at most {MAX_PREFIX_BYTES} bytes of UTF-8")
        return v

    @field_validator("endpoint_url", "region", mode="before")
    @classmethod
    def empty_is_unset(cls, v: object) -> object:
        """An empty value, as an environment variable set to nothing gives, means unset."""
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("endpoint_url", mode="after")
    @classmethod
    def validate_endpoint_url(cls, v: str | None) -> str | None:
        """Reject an endpoint without a scheme: boto3 would refuse it only when the backend is built."""
        if v is not None and not v.startswith(("https://", "http://")):
            raise ValueError("endpoint_url must start with https:// or http://")
        return v

    @classmethod
    def from_env(cls) -> S3BackendConfig:
        """Create configuration from environment variables.

        Reads CACHEKIT_S3_BUCKET, CACHEKIT_S3_PREFIX, CACHEKIT_S3_ENDPOINT_URL, CACHEKIT_S3_REGION
        and CACHEKIT_S3_TIMEOUT.

        Returns:
            S3BackendConfig instance loaded from environment.
        """
        return cls()  # type: ignore[call-arg]
