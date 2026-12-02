"""Integration tests for S3Backend against an S3 emulator.

Requires a running moto server. Start one with:
    bash .github/scripts/start-moto-s3.sh

Set S3_EMULATOR_ENDPOINT to override the default http://127.0.0.1:5000. The tests only ever talk
to that endpoint, never to AWS, and sign with made-up credentials. They are skipped when it is
unreachable. CI push runs start the emulator and fail the job if any test here skips.
"""

from __future__ import annotations

import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cachekit.backends.errors import BackendError, BackendErrorType
from cachekit.backends.file import FileBackend, FileBackendConfig

EMULATOR_ENDPOINT = os.environ.get("S3_EMULATOR_ENDPOINT", "http://127.0.0.1:5000")


def _emulator_reachable() -> bool:
    """Whether something answers HTTP at the endpoint, and boto3 is installed."""
    try:
        import boto3  # noqa: F401
    except ImportError:
        return False
    if not EMULATOR_ENDPOINT.startswith(("http://", "https://")):
        return False
    try:
        # The scheme is checked above, and the host is this test run's own emulator.
        with urllib.request.urlopen(EMULATOR_ENDPOINT, timeout=2):  # noqa: S310
            return True
    except urllib.error.HTTPError:
        return True  # an S3 endpoint that refuses an unsigned request is still an endpoint
    except (urllib.error.URLError, OSError):
        return False


pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not _emulator_reachable(), reason="S3 emulator not reachable, or the s3 extra is not installed"),
]


# Override autouse Redis fixture — S3 tests don't need Redis
@pytest.fixture(autouse=True)
def setup_di_for_redis_isolation():
    """Override global Redis fixture — S3Backend doesn't need Redis."""
    pass


@pytest.fixture(autouse=True)
def _emulator_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Every client built in a test signs with made-up credentials and reads no ambient AWS configuration."""
    for name in ("AWS_PROFILE", "AWS_SESSION_TOKEN", "AWS_ENDPOINT_URL", "AWS_ENDPOINT_URL_S3"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-access-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret-key")  # pragma: allowlist secret
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-aws-credentials"))


@pytest.fixture
def admin(_emulator_env: None) -> Any:
    """A plain S3 client, to look at the bucket independently of the backend."""
    import boto3

    return boto3.session.Session().client("s3", endpoint_url=EMULATOR_ENDPOINT)


def _names(admin: Any, bucket: str) -> list[str]:
    return sorted(entry["Key"] for entry in admin.list_objects_v2(Bucket=bucket).get("Contents", []))


def _body(admin: Any, bucket: str, name: str) -> bytes:
    return admin.get_object(Bucket=bucket, Key=name)["Body"].read()


@pytest.fixture
def bucket(admin: Any) -> Iterator[str]:
    """A bucket no other test, xdist worker or concurrent run uses."""
    name = f"cachekit-it-{uuid.uuid4().hex[:16]}"
    admin.create_bucket(Bucket=name)
    yield name
    for key in _names(admin, name):
        admin.delete_object(Bucket=name, Key=key)
    admin.delete_bucket(Bucket=name)


def _backend(bucket: str, prefix: str = "") -> Any:
    from cachekit.backends.s3 import S3Backend, S3BackendConfig

    return S3Backend(S3BackendConfig(bucket=bucket, prefix=prefix, endpoint_url=EMULATOR_ENDPOINT))


@pytest.fixture
def backend(bucket: str) -> Any:
    return _backend(bucket)


class TestRoundTrip:
    def test_set_get_exists_delete(self, backend: Any) -> None:
        assert backend.get("k") is None
        assert backend.exists("k") is False

        backend.set("k", b"value", ttl=60)

        assert backend.get("k") == b"value"
        assert backend.exists("k") is True
        assert backend.delete("k") is True
        assert backend.get("k") is None
        assert backend.exists("k") is False

    def test_delete_of_an_absent_key_succeeds(self, backend: Any) -> None:
        """S3 does not say whether the object existed, so delete reports the request, not the object."""
        assert backend.delete("never-stored") is True

    def test_set_replaces(self, backend: Any, admin: Any, bucket: str) -> None:
        backend.set("k", b"one", ttl=60)
        backend.set("k", b"two")

        assert backend.get("k") == b"two"
        assert len(_names(admin, bucket)) == 1

    @pytest.mark.parametrize("value", [b"", b"\x00\xff" * 512, os.urandom(9 * 1024 * 1024)], ids=["empty", "binary", "9MiB"])
    def test_values_survive(self, backend: Any, value: bytes) -> None:
        """9 MiB is past the size at which boto3's transfer manager goes multipart; this backend sends one PutObject."""
        backend.set("k", value, ttl=60)
        assert backend.get("k") == value

    def test_concurrent_threads_share_a_backend(self, backend: Any) -> None:
        errors: list[BaseException] = []

        def work(i: int) -> None:
            try:
                for j in range(10):
                    key = f"thread-{i}-{j}"
                    backend.set(key, key.encode(), ttl=60)
                    assert backend.get(key) == key.encode()
            except BaseException as exc:  # noqa: BLE001 (reported below, on the main thread)
                errors.append(exc)

        threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)

        assert not any(thread.is_alive() for thread in threads)
        assert errors == []


class TestObjectFormat:
    @pytest.mark.parametrize("ttl", [None, 3600])
    def test_object_is_the_file_backends_file(
        self, backend: Any, admin: Any, bucket: str, tmp_path: Path, ttl: int | None
    ) -> None:
        """Same key, value and expiry: the stored object and the file backend's file are the same bytes, same name."""
        import time_machine

        key = "ns:app:func:mod.fn:args:" + "ab" * 32 + ":1s"
        cache_dir = tmp_path / "file-backend"
        with time_machine.travel(time.time(), tick=False):
            FileBackend(FileBackendConfig(cache_dir=cache_dir)).set(key, b"payload", ttl=ttl)
            backend.set(key, b"payload", ttl=ttl)

        (written,) = [p for p in cache_dir.iterdir() if p.is_file()]
        assert _names(admin, bucket) == [written.name]
        assert _body(admin, bucket, written.name) == written.read_bytes()

    def test_a_file_backend_entry_uploaded_as_is_is_readable(
        self, backend: Any, admin: Any, bucket: str, tmp_path: Path
    ) -> None:
        cache_dir = tmp_path / "file-backend"
        FileBackend(FileBackendConfig(cache_dir=cache_dir)).set("k", b"from a file", ttl=60)
        (written,) = [p for p in cache_dir.iterdir() if p.is_file()]
        admin.put_object(Bucket=bucket, Key=written.name, Body=written.read_bytes())

        assert backend.get("k") == b"from a file"
        assert backend.exists("k") is True

    def test_prefix_is_part_of_the_object_name_only(self, admin: Any, bucket: str) -> None:
        plain = _backend(bucket)
        prefixed = _backend(bucket, prefix="cachekit/")
        plain.set("k", b"plain")
        prefixed.set("k", b"prefixed")

        plain_name, prefixed_name = _names(admin, bucket)
        assert prefixed_name == f"cachekit/{plain_name}"
        assert (plain.get("k"), prefixed.get("k")) == (b"plain", b"prefixed")


# What a miss is, exactly: no other falsy value will do.
_MISS: dict[str, Any] = {"get": None, "exists": False}


class TestExpiry:
    @pytest.mark.parametrize("read", ["get", "exists"])
    def test_expired_entry_is_a_miss_and_stays_in_the_bucket(self, backend: Any, admin: Any, bucket: str, read: str) -> None:
        # The expiry is a whole second, rounded down: a 1-second TTL lasts at most 1 second.
        backend.set("k", b"v", ttl=1)
        (name,) = _names(admin, bucket)
        stored = _body(admin, bucket, name)

        time.sleep(1.1)

        assert getattr(backend, read)("k") is _MISS[read]
        assert _body(admin, bucket, name) == stored  # no read deletes: the lifecycle rule does

    @pytest.mark.parametrize("body", [b"", b"CK", b"not a cachekit entry at all"], ids=["empty", "truncated", "bad-magic"])
    @pytest.mark.parametrize("read", ["get", "exists"])
    def test_corrupt_object_is_a_miss_and_stays_in_the_bucket(
        self, backend: Any, admin: Any, bucket: str, body: bytes, read: str
    ) -> None:
        backend.set("k", b"v")
        (name,) = _names(admin, bucket)
        admin.put_object(Bucket=bucket, Key=name, Body=body)

        assert getattr(backend, read)("k") is _MISS[read]
        assert _body(admin, bucket, name) == body

    @pytest.mark.parametrize("read", ["get", "exists"])
    def test_unknown_flag_is_a_miss_left_untouched(self, backend: Any, admin: Any, bucket: str, read: str) -> None:
        backend.set("k", b"v")
        (name,) = _names(admin, bucket)
        flagged = b"CK\x01\x00\x00\x01" + b"\x00" * 8 + b"transformed"
        admin.put_object(Bucket=bucket, Key=name, Body=flagged)

        assert getattr(backend, read)("k") is _MISS[read]
        assert _body(admin, bucket, name) == flagged


class TestHealthCheck:
    def test_healthy(self, backend: Any) -> None:
        healthy, details = backend.health_check()

        assert healthy is True
        assert details["backend_type"] == "s3"
        assert details["latency_ms"] >= 0

    def test_missing_bucket_is_unhealthy(self) -> None:
        healthy, details = _backend(f"cachekit-absent-{uuid.uuid4().hex[:16]}").health_check()

        assert healthy is False
        assert "NoSuchBucket (HTTP 404)" in details["error"]

    @pytest.mark.parametrize(
        "operation",
        [lambda b: b.get("k"), lambda b: b.exists("k"), lambda b: b.set("k", b"v"), lambda b: b.delete("k")],
        ids=["get", "exists", "set", "delete"],
    )
    def test_every_operation_on_a_missing_bucket_raises(self, operation: Any) -> None:
        """A wrong bucket name does not read as an empty cache."""
        with pytest.raises(BackendError) as exc_info:
            operation(_backend(f"cachekit-absent-{uuid.uuid4().hex[:16]}"))
        assert exc_info.value.error_type is BackendErrorType.PERMANENT


class TestDecoratorIntegration:
    def test_cache_with_explicit_backend(self, backend: Any, admin: Any, bucket: str) -> None:
        from cachekit import cache

        calls = 0

        @cache(ttl=60, namespace="s3_it", backend=backend, l1_enabled=False)
        def add(a: int, b: int) -> int:
            nonlocal calls
            calls += 1
            return a + b

        assert (add(2, 3), add(2, 3), calls) == (5, 5, 1)
        assert add(10, 20) == 30
        assert calls == 2
        assert len(_names(admin, bucket)) == 2

    def test_env_selection_builds_a_working_backend(self, admin: Any, bucket: str, monkeypatch: pytest.MonkeyPatch) -> None:
        from cachekit.backends.provider import DefaultBackendProvider
        from cachekit.backends.s3 import S3Backend
        from tests.fixtures.zero_config import clear_cachekit_env

        clear_cachekit_env(monkeypatch)
        monkeypatch.setenv("CACHEKIT_S3_BUCKET", bucket)
        monkeypatch.setenv("CACHEKIT_S3_PREFIX", "env/")
        monkeypatch.setenv("CACHEKIT_S3_ENDPOINT_URL", EMULATOR_ENDPOINT)

        selected = DefaultBackendProvider().get_backend()

        assert isinstance(selected, S3Backend)
        selected.set("k", b"v", ttl=60)
        assert selected.get("k") == b"v"
        assert _names(admin, bucket)[0].startswith("env/")
