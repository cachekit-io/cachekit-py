"""Unit tests for S3BackendConfig. They need no boto3: the config imports none of it."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from cachekit.backends.s3.config import MAX_PREFIX_BYTES, S3BackendConfig


@pytest.fixture(autouse=True)
def _no_s3_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for field in S3BackendConfig.model_fields:
        monkeypatch.delenv(f"CACHEKIT_S3_{field.upper()}", raising=False)


@pytest.mark.unit
class TestS3BackendConfig:
    def test_defaults(self) -> None:
        config = S3BackendConfig(bucket="cache-bucket")

        assert (config.bucket, config.prefix, config.endpoint_url, config.region, config.timeout) == (
            "cache-bucket",
            "",
            None,
            None,
            10.0,
        )

    def test_fields_are_exactly_these(self) -> None:
        """No credential field: authentication is boto3's default credential chain only."""
        assert set(S3BackendConfig.model_fields) == {"bucket", "prefix", "endpoint_url", "region", "timeout"}

    def test_bucket_is_required(self) -> None:
        with pytest.raises(ValidationError):
            S3BackendConfig.from_env()

    @pytest.mark.parametrize("bucket", ["", "s3://cache-bucket", "cache-bucket/prefix"])
    def test_bucket_must_be_a_bare_name(self, bucket: str) -> None:
        with pytest.raises(ValidationError):
            S3BackendConfig(bucket=bucket)

    @pytest.mark.parametrize("prefix", ["a\nb", "a\rb", "x" * (MAX_PREFIX_BYTES + 1), "é" * (MAX_PREFIX_BYTES // 2 + 1)])
    def test_prefix_with_a_line_break_or_too_long_is_rejected(self, prefix: str) -> None:
        with pytest.raises(ValidationError):
            S3BackendConfig(bucket="cache-bucket", prefix=prefix)

    def test_longest_prefix_is_accepted(self) -> None:
        assert len(S3BackendConfig(bucket="cache-bucket", prefix="x" * MAX_PREFIX_BYTES).prefix) == MAX_PREFIX_BYTES

    def test_empty_endpoint_url_and_region_mean_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A variable set to nothing, as a compose file gives for an unset one, must not fail or reach boto3."""
        monkeypatch.setenv("CACHEKIT_S3_BUCKET", "env-bucket")
        monkeypatch.setenv("CACHEKIT_S3_ENDPOINT_URL", "")
        monkeypatch.setenv("CACHEKIT_S3_REGION", " ")

        config = S3BackendConfig.from_env()

        assert (config.endpoint_url, config.region) == (None, None)

    @pytest.mark.parametrize("endpoint_url", ["s3.example.com", "ftp://s3.example.com"])
    def test_endpoint_url_needs_an_http_scheme(self, endpoint_url: str) -> None:
        with pytest.raises(ValidationError):
            S3BackendConfig(bucket="cache-bucket", endpoint_url=endpoint_url)

    @pytest.mark.parametrize("endpoint_url", ["https://s3.example.com", "http://localhost:5000"])
    def test_endpoint_url_is_kept_verbatim(self, endpoint_url: str) -> None:
        assert S3BackendConfig(bucket="cache-bucket", endpoint_url=endpoint_url).endpoint_url == endpoint_url

    @pytest.mark.parametrize("timeout", [0, 0.05, 601])
    def test_timeout_bounds(self, timeout: float) -> None:
        with pytest.raises(ValidationError):
            S3BackendConfig(bucket="cache-bucket", timeout=timeout)

    def test_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CACHEKIT_S3_BUCKET", "env-bucket")
        monkeypatch.setenv("CACHEKIT_S3_PREFIX", "cachekit/")
        monkeypatch.setenv("CACHEKIT_S3_ENDPOINT_URL", "https://s3.example.com")
        monkeypatch.setenv("CACHEKIT_S3_REGION", "eu-west-2")
        monkeypatch.setenv("CACHEKIT_S3_TIMEOUT", "2.5")

        config = S3BackendConfig.from_env()

        assert (config.bucket, config.prefix, config.endpoint_url, config.region, config.timeout) == (
            "env-bucket",
            "cachekit/",
            "https://s3.example.com",
            "eu-west-2",
            2.5,
        )

    def test_constructor_beats_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CACHEKIT_S3_BUCKET", "env-bucket")
        assert S3BackendConfig(bucket="explicit").bucket == "explicit"
