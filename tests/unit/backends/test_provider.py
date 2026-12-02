"""Unit tests for backend provider interfaces and implementations.

Tests for backends/provider.py covering:
- Abstract provider interfaces (NotImplementedError stubs)
- SimpleLogger all logging methods
- DefaultLoggerProvider
- DefaultCacheClientProvider (sync and async)
- DefaultBackendProvider with lazy initialization and tenant context
"""

from __future__ import annotations

import logging
from pathlib import Path
from unittest import mock

import pytest

from cachekit.backends.provider import (
    BackendProviderInterface,
    CacheClientProvider,
    DefaultBackendProvider,
    DefaultCacheClientProvider,
    DefaultLoggerProvider,
    LoggerProvider,
    PooledClientProvider,
    SimpleLogger,
)
from cachekit.hash_utils import redact_cache_key  # noqa: I001
from tests.fixtures.zero_config import clear_cachekit_env


@pytest.mark.unit
class TestCacheClientProvider:
    """Test CacheClientProvider abstract interface."""

    def test_get_sync_client_not_implemented(self) -> None:
        """Test get_sync_client raises NotImplementedError."""
        provider = CacheClientProvider()

        with pytest.raises(NotImplementedError):
            provider.get_sync_client()

    def test_get_async_client_not_implemented(self) -> None:
        """Test get_async_client raises NotImplementedError."""
        provider = CacheClientProvider()

        with pytest.raises(NotImplementedError):
            import asyncio

            asyncio.run(provider.get_async_client())


@pytest.mark.unit
class TestLoggerProvider:
    """Test LoggerProvider abstract interface."""

    def test_get_logger_not_implemented(self) -> None:
        """Test get_logger raises NotImplementedError."""
        provider = LoggerProvider()

        with pytest.raises(NotImplementedError):
            provider.get_logger("test")


@pytest.mark.unit
class TestSimpleLogger:
    """Test SimpleLogger wrapper for cache-specific logging."""

    def test_debug_message(self) -> None:
        """Test debug logging."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.debug("test message")

        mock_logger.debug.assert_called_once_with("test message")

    def test_info_message(self) -> None:
        """Test info logging."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.info("test info")

        mock_logger.info.assert_called_once_with("test info")

    def test_info_message_with_extra(self) -> None:
        """Test info logging with extra parameter (ignored by SimpleLogger)."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.info("test info", extra={"key": "value"})

        # SimpleLogger ignores extra parameter
        mock_logger.info.assert_called_once_with("test info")

    def test_warning_message(self) -> None:
        """Test warning logging."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.warning("test warning")

        mock_logger.warning.assert_called_once_with("test warning")

    def test_error_message(self) -> None:
        """Test error logging."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.error("test error")

        mock_logger.error.assert_called_once_with("test error")

    def test_cache_hit_default_source(self) -> None:
        """Test cache hit logging with default source."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.cache_hit("key:123")

        mock_logger.debug.assert_called_once_with(f"Redis cache hit for key: {redact_cache_key('key:123')}")

    def test_cache_hit_custom_source(self) -> None:
        """Test cache hit logging with custom source."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.cache_hit("key:456", source="Memcached")

        mock_logger.debug.assert_called_once_with(f"Memcached cache hit for key: {redact_cache_key('key:456')}")

    def test_cache_miss(self) -> None:
        """Test cache miss logging."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.cache_miss("key:789")

        mock_logger.debug.assert_called_once_with(f"Cache miss for key: {redact_cache_key('key:789')}")

    def test_cache_stored_without_ttl(self) -> None:
        """Test cache storage logging without TTL."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.cache_stored("key:111")

        mock_logger.debug.assert_called_once_with(f"Cached result for key: {redact_cache_key('key:111')}")

    def test_cache_stored_with_ttl(self) -> None:
        """Test cache storage logging with TTL."""
        mock_logger = mock.MagicMock()
        logger = SimpleLogger(mock_logger)

        logger.cache_stored("key:222", ttl=3600)

        mock_logger.debug.assert_called_once_with(f"Cached result for key: {redact_cache_key('key:222')} with TTL 3600")


@pytest.mark.unit
class TestDefaultLoggerProvider:
    """Test DefaultLoggerProvider creates SimpleLogger instances."""

    def test_get_logger_returns_simple_logger(self) -> None:
        """Test get_logger returns a SimpleLogger instance."""
        provider = DefaultLoggerProvider()

        logger = provider.get_logger("test.module")

        assert isinstance(logger, SimpleLogger)

    def test_get_logger_uses_standard_logging(self) -> None:
        """Test get_logger wraps standard Python logger."""
        provider = DefaultLoggerProvider()

        logger = provider.get_logger("test.module")

        # The inner logger should be a standard Python logger
        assert isinstance(logger._logger, logging.Logger)
        assert logger._logger.name == "test.module"

    def test_get_logger_different_names(self) -> None:
        """Test get_logger creates loggers with different names."""
        provider = DefaultLoggerProvider()

        logger1 = provider.get_logger("module1")
        logger2 = provider.get_logger("module2")

        assert logger1._logger.name == "module1"
        assert logger2._logger.name == "module2"


@pytest.mark.unit
class TestBackendProviderInterface:
    """Test BackendProviderInterface abstract interface."""

    def test_get_backend_not_implemented(self) -> None:
        """Test get_backend raises NotImplementedError."""
        provider = BackendProviderInterface()

        with pytest.raises(NotImplementedError):
            provider.get_backend()


@pytest.mark.unit
class TestDefaultCacheClientProvider:
    """Test DefaultCacheClientProvider implementation."""

    def test_get_sync_client(self) -> None:
        """Test get_sync_client returns a Redis client."""
        provider = DefaultCacheClientProvider()

        with mock.patch("cachekit.backends.redis.client.get_cached_redis_client") as mock_get:
            mock_client = mock.MagicMock()
            mock_get.return_value = mock_client

            client = provider.get_sync_client()

            assert client is mock_client
            mock_get.assert_called_once()

    @pytest.mark.asyncio
    async def test_get_async_client(self) -> None:
        """Test get_async_client returns an async Redis client."""
        provider = DefaultCacheClientProvider()

        with mock.patch("cachekit.backends.redis.client.get_cached_async_redis_client") as mock_get:
            mock_client = mock.AsyncMock()
            mock_get.return_value = mock_client

            client = await provider.get_async_client()

            assert client is mock_client
            mock_get.assert_called_once()


@pytest.mark.unit
class TestPooledClientProvider:
    """PooledClientProvider builds its clients once, not per operation."""

    def test_get_sync_client_is_cached_over_own_pool(self) -> None:
        provider = PooledClientProvider("redis://127.0.0.1:1/0")

        client = provider.get_sync_client()

        assert provider.get_sync_client() is client
        assert client.connection_pool is provider._pool

    @pytest.mark.asyncio
    async def test_get_async_client_is_cached(self) -> None:
        provider = PooledClientProvider("redis://127.0.0.1:1/0")

        client = await provider.get_async_client()

        assert await provider.get_async_client() is client
        assert client.connection_pool.connection_kwargs["port"] == 1


_FAKE_API_KEY = "ck_sdk_test"  # pragma: allowlist secret


@pytest.mark.unit
class TestDefaultBackendProvider:
    """Test DefaultBackendProvider env-based auto-detection."""

    def test_init_fields_are_none(self) -> None:
        """Test __init__ sets cached fields to None."""
        provider = DefaultBackendProvider()
        assert provider._cachekitio_backend is None
        assert provider._redis_backend is None

    def test_get_backend_returns_cachekitio_when_api_key_set(self) -> None:
        """CACHEKIT_API_KEY → CachekitIOBackend (highest priority)."""
        provider = DefaultBackendProvider()

        with mock.patch.dict("os.environ", {"CACHEKIT_API_KEY": _FAKE_API_KEY}):
            with mock.patch("cachekit.backends.cachekitio.CachekitIOBackend") as mock_ckio:
                mock_instance = mock.MagicMock()
                mock_ckio.return_value = mock_instance

                backend = provider.get_backend()

                assert backend is mock_instance
                mock_ckio.assert_called_once()

    def test_get_backend_falls_through_to_redis_without_api_key(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Nothing configured → Redis from RedisBackendConfig, at its default URL.

        Still the documented contract for the decorators that resolve a backend with nothing configured
        (@cache.secure, encryption=True, interop=): docs/backends/README.md, "Nothing Configured". A
        plaintext decorator never asks: it runs L1-only (tests/unit/test_zero_config_l1.py).
        """
        clear_cachekit_env(monkeypatch)
        provider = DefaultBackendProvider()

        with mock.patch("cachekit.backends.redis.config.RedisBackendConfig") as mock_config_class:
            with mock.patch("cachekit.backends.redis.provider.RedisBackendProvider") as mock_provider_class:
                mock_config_instance = mock.MagicMock()
                mock_config_class.from_env.return_value = mock_config_instance
                mock_config_instance.redis_url = "redis://localhost:6379"

                mock_provider_instance = mock.MagicMock()
                mock_backend_instance = mock.MagicMock()
                mock_provider_class.return_value = mock_provider_instance
                mock_provider_instance.get_shared_backend.return_value = mock_backend_instance

                backend = provider.get_backend()

                assert backend is mock_backend_instance
                mock_config_class.from_env.assert_called_once()
                mock_provider_class.assert_called_once_with("redis://localhost:6379", config=mock_config_instance)

    def test_get_backend_caches_result(self) -> None:
        """Second call returns cached backend, no re-init."""
        provider = DefaultBackendProvider()

        with mock.patch.dict("os.environ", {"CACHEKIT_API_KEY": _FAKE_API_KEY}):
            with mock.patch("cachekit.backends.cachekitio.CachekitIOBackend") as mock_ckio:
                mock_instance = mock.MagicMock()
                mock_ckio.return_value = mock_instance

                b1 = provider.get_backend()
                b2 = provider.get_backend()

                assert b1 is b2
                mock_ckio.assert_called_once()

    def test_redis_backend_is_cached_and_tenant_context_left_alone(self) -> None:
        """Redis path caches ONE shared backend and never writes tenant_context.

        The backend resolves the tenant per operation, so caching it cannot pin a tenant;
        writing "default" into the first caller's context was the old per-context workaround.
        """
        provider = DefaultBackendProvider()

        with mock.patch.dict("os.environ", {"CACHEKIT_REDIS_URL": "redis://localhost:6379"}, clear=True):
            with mock.patch("cachekit.backends.redis.config.RedisBackendConfig") as mock_config_class:
                with mock.patch("cachekit.backends.redis.provider.RedisBackendProvider") as mock_provider_class:
                    with mock.patch("cachekit.backends.redis.provider.tenant_context") as mock_context:
                        mock_config_class.from_env.return_value = mock.MagicMock(redis_url="redis://localhost:6379")

                        b1 = provider.get_backend()
                        b2 = provider.get_backend()

                        assert b1 is b2
                        assert b1 is mock_provider_class.return_value.get_shared_backend.return_value
                        mock_provider_class.assert_called_once()
                        mock_provider_class.return_value.get_backend.assert_not_called()
                        mock_context.set.assert_not_called()

    def test_init_includes_memcached_and_file_caches(self) -> None:
        """New cached fields start as None."""
        provider = DefaultBackendProvider()
        assert provider._memcached_backend is None
        assert provider._file_backend is None

    def test_get_backend_returns_memcached_when_servers_set(self) -> None:
        """CACHEKIT_MEMCACHED_SERVERS → MemcachedBackend."""
        provider = DefaultBackendProvider()

        with mock.patch.dict("os.environ", {"CACHEKIT_MEMCACHED_SERVERS": '["127.0.0.1:11211"]'}, clear=True):
            with mock.patch("cachekit.backends.memcached.MemcachedBackend") as mock_mc:
                with mock.patch("cachekit.backends.memcached.MemcachedBackendConfig"):
                    mock_instance = mock.MagicMock()
                    mock_mc.return_value = mock_instance

                    backend = provider.get_backend()

                    assert backend is mock_instance
                    mock_mc.assert_called_once()

    def test_get_backend_returns_file_when_cache_dir_set(self, tmp_path: Path) -> None:
        """CACHEKIT_FILE_CACHE_DIR → FileBackend."""
        provider = DefaultBackendProvider()

        with mock.patch.dict("os.environ", {"CACHEKIT_FILE_CACHE_DIR": str(tmp_path)}, clear=True):
            with mock.patch("cachekit.backends.file.FileBackend") as mock_file:
                with mock.patch("cachekit.backends.file.FileBackendConfig"):
                    mock_instance = mock.MagicMock()
                    mock_file.return_value = mock_instance

                    backend = provider.get_backend()

                    assert backend is mock_instance
                    mock_file.assert_called_once()

    def test_get_backend_returns_gcs_when_bucket_set(self) -> None:
        """CACHEKIT_GCS_BUCKET alone → GCSBackend, built once from the environment."""
        from cachekit.backends.gcs import GCSBackendConfig

        provider = DefaultBackendProvider()
        assert provider._gcs_backend is None

        with mock.patch.dict("os.environ", {"CACHEKIT_GCS_BUCKET": "cache-bucket"}, clear=True):
            with mock.patch("cachekit.backends.gcs.GCSBackend") as mock_gcs:
                backend = provider.get_backend()

                assert backend is mock_gcs.return_value
                assert provider.get_backend() is backend
                mock_gcs.assert_called_once()
                (config,) = mock_gcs.call_args.args
                assert isinstance(config, GCSBackendConfig)
                assert config.bucket == "cache-bucket"

    def test_gcs_bucket_with_file_cache_dir_is_ambiguous(self, tmp_path: Path) -> None:
        """CACHEKIT_GCS_BUCKET is a selector like the others: a second one raises, and the message lists it."""
        from cachekit.config.validation import ConfigurationError

        provider = DefaultBackendProvider()

        with mock.patch.dict(
            "os.environ", {"CACHEKIT_GCS_BUCKET": "cache-bucket", "CACHEKIT_FILE_CACHE_DIR": str(tmp_path)}, clear=True
        ):
            with pytest.raises(ConfigurationError, match="Ambiguous backend") as exc_info:
                provider.get_backend()

        message = str(exc_info.value)
        assert "(CACHEKIT_FILE_CACHE_DIR, CACHEKIT_GCS_BUCKET)" in message
        assert "CACHEKIT_FILE_CACHE_DIR / CACHEKIT_GCS_BUCKET / CACHEKIT_S3_BUCKET, or pass backend=" in message

    def test_gcs_bucket_counts_as_configured(self) -> None:
        """With only CACHEKIT_GCS_BUCKET set, in any casing, a decorator must not fall back to L1 only."""
        for name in ("CACHEKIT_GCS_BUCKET", "cachekit_gcs_bucket"):
            with mock.patch.dict("os.environ", {name: "cache-bucket"}, clear=True):
                assert DefaultBackendProvider()._is_configured() is True

    def test_get_backend_returns_s3_when_bucket_set(self) -> None:
        """CACHEKIT_S3_BUCKET alone → S3Backend, built once from the environment."""
        from cachekit.backends.s3 import S3BackendConfig

        provider = DefaultBackendProvider()
        assert provider._s3_backend is None

        with mock.patch.dict("os.environ", {"CACHEKIT_S3_BUCKET": "cache-bucket"}, clear=True):
            with mock.patch("cachekit.backends.s3.S3Backend") as mock_s3:
                backend = provider.get_backend()

                assert backend is mock_s3.return_value
                assert provider.get_backend() is backend
                mock_s3.assert_called_once()
                (config,) = mock_s3.call_args.args
                assert isinstance(config, S3BackendConfig)
                assert config.bucket == "cache-bucket"

    def test_s3_bucket_with_gcs_bucket_is_ambiguous(self) -> None:
        """CACHEKIT_S3_BUCKET is a selector like the others: a second one raises, and the message lists it."""
        from cachekit.config.validation import ConfigurationError

        provider = DefaultBackendProvider()

        with mock.patch.dict(
            "os.environ", {"CACHEKIT_S3_BUCKET": "cache-bucket", "CACHEKIT_GCS_BUCKET": "cache-bucket"}, clear=True
        ):
            with pytest.raises(ConfigurationError, match="Ambiguous backend") as exc_info:
                provider.get_backend()

        message = str(exc_info.value)
        assert "(CACHEKIT_GCS_BUCKET, CACHEKIT_S3_BUCKET)" in message
        assert "CACHEKIT_GCS_BUCKET / CACHEKIT_S3_BUCKET, or pass backend=" in message

    def test_s3_bucket_counts_as_configured(self) -> None:
        """With only CACHEKIT_S3_BUCKET set, in any casing, a decorator must not fall back to L1 only."""
        for name in ("CACHEKIT_S3_BUCKET", "cachekit_s3_bucket"):
            with mock.patch.dict("os.environ", {name: "cache-bucket"}, clear=True):
                assert DefaultBackendProvider()._is_configured() is True

    def test_get_backend_explicit_redis_url(self) -> None:
        """CACHEKIT_REDIS_URL is an explicit selector → RedisBackend."""
        provider = DefaultBackendProvider()

        with mock.patch.dict("os.environ", {"CACHEKIT_REDIS_URL": "redis://localhost:6379"}, clear=True):
            with mock.patch("cachekit.backends.redis.config.RedisBackendConfig") as mock_config_class:
                with mock.patch("cachekit.backends.redis.provider.RedisBackendProvider") as mock_provider_class:
                    mock_config_class.from_env.return_value = mock.MagicMock(redis_url="redis://localhost:6379")
                    mock_provider_instance = mock.MagicMock()
                    mock_backend_instance = mock.MagicMock()
                    mock_provider_class.return_value = mock_provider_instance
                    mock_provider_instance.get_shared_backend.return_value = mock_backend_instance

                    backend = provider.get_backend()

                    assert backend is mock_backend_instance

    def test_get_backend_raises_on_ambiguous_selectors(self) -> None:
        """More than one prefixed selector → ConfigurationError (unambiguous auto-detect)."""
        from cachekit.config.validation import ConfigurationError

        provider = DefaultBackendProvider()

        with mock.patch.dict(
            "os.environ",
            {"CACHEKIT_API_KEY": _FAKE_API_KEY, "CACHEKIT_REDIS_URL": "redis://localhost:6379"},
            clear=True,
        ):
            with pytest.raises(ConfigurationError, match="Ambiguous backend"):
                provider.get_backend()

    def test_redis_url_fallback_is_not_a_conflict(self) -> None:
        """Non-prefixed REDIS_URL alongside a prefixed selector is a fallback, not a conflict."""
        provider = DefaultBackendProvider()

        with mock.patch.dict(
            "os.environ",
            {"CACHEKIT_API_KEY": _FAKE_API_KEY, "REDIS_URL": "redis://localhost:6379"},
            clear=True,
        ):
            with mock.patch("cachekit.backends.cachekitio.CachekitIOBackend") as mock_ckio:
                mock_instance = mock.MagicMock()
                mock_ckio.return_value = mock_instance

                backend = provider.get_backend()

                # API_KEY wins; REDIS_URL is ignored and does not raise.
                assert backend is mock_instance
