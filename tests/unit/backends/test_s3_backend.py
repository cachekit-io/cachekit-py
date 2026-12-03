"""Unit tests for S3Backend.

The backend runs on the real boto3 client, built by the backend's own code, with every HTTP
exchange answered from a script at botocore's ``before-send`` event. Each test sees the requests
the backend sends: how many, which method, which headers. Nothing leaves the process.
tests/integration/test_s3_integration.py covers a live server.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
import time_machine

pytest.importorskip("boto3", reason="needs the s3 extra")

import urllib3
from botocore.awsrequest import AWSPreparedRequest, AWSResponse
from botocore.exceptions import (
    ClientError,
    ConnectionClosedError,
    ConnectTimeoutError,
    CredentialRetrievalError,
    EndpointConnectionError,
    FlexibleChecksumError,
    HTTPClientError,
    IncompleteReadError,
    NoCredentialsError,
    ParamValidationError,
    PartialCredentialsError,
    ReadTimeoutError,
    SSLError,
    UnauthorizedSSOTokenError,
)

from cachekit.backends.base import BaseBackend, TTLInspectableBackend
from cachekit.backends.errors import BackendError, BackendErrorType
from cachekit.backends.file import FileBackend, FileBackendConfig
from cachekit.backends.s3 import S3Backend, S3BackendConfig
from cachekit.backends.s3 import backend as backend_module
from cachekit.backends.s3.error_handler import classify_s3_error

BUCKET = "cache-bucket"
FIXTURE_PATH = Path(__file__).parents[1] / "protocol" / "fixtures" / "file-backend.json"
VECTORS: list[dict[str, Any]] = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["vectors"]

# Every AWS_* variable that could point the client at ambient credentials, config or an endpoint.
_AMBIENT_AWS_ENV = (
    "AWS_PROFILE",
    "AWS_DEFAULT_PROFILE",
    "AWS_SESSION_TOKEN",
    "AWS_REGION",
    "AWS_ENDPOINT_URL",
    "AWS_ENDPOINT_URL_S3",
    "AWS_MAX_ATTEMPTS",
    "AWS_RETRY_MODE",
    "AWS_REQUEST_CHECKSUM_CALCULATION",
    "AWS_RESPONSE_CHECKSUM_VALIDATION",
    "AWS_WEB_IDENTITY_TOKEN_FILE",
    "AWS_ROLE_ARN",
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
    "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "CACHEKIT_S3_BUCKET",
    "CACHEKIT_S3_PREFIX",
    "CACHEKIT_S3_ENDPOINT_URL",
    "CACHEKIT_S3_REGION",
    "CACHEKIT_S3_TIMEOUT",
)


def _header(expiry: int = 0, reserved: int = 0, flags: int = 0) -> bytes:
    return b"CK\x01" + bytes([reserved]) + struct.pack(">H", flags) + struct.pack(">Q", expiry)


def _name(key: str) -> str:
    return hashlib.blake2b(key.encode("utf-8"), digest_size=16).hexdigest()


class _Reply:
    """One scripted HTTP response, or the exception the transport raises instead.

    ``code`` makes the body the XML error document S3 sends with a failure.
    """

    def __init__(
        self,
        status: int = 200,
        body: bytes = b"",
        code: str | None = None,
        error: Exception | None = None,
        headers: dict[str, str] | None = None,
        raw: Any = None,
    ):
        if code is not None:
            body = f'<?xml version="1.0"?><Error><Code>{code}</Code><Message>about {BUCKET}</Message></Error>'.encode()
        self.status = status
        self.body = body
        self.error = error
        self.headers = {"Content-Length": str(len(body)), **(headers or {})}
        self.raw = raw


class _Wire:
    """Answers each request with the next scripted reply, and records the request."""

    def __init__(self) -> None:
        self.replies: list[_Reply] = []
        self.requests: list[AWSPreparedRequest] = []

    def __call__(self, request: AWSPreparedRequest, **kwargs: Any) -> AWSResponse:
        self.requests.append(request)
        assert self.replies, f"unscripted request: {request.method} {request.url}"
        reply = self.replies.pop(0)
        if reply.error is not None:
            raise reply.error
        raw = reply.raw or urllib3.HTTPResponse(
            body=io.BytesIO(reply.body), headers=reply.headers, status=reply.status, preload_content=False
        )
        return AWSResponse(request.url, reply.status, reply.headers, raw)

    def script(self, *replies: _Reply) -> None:
        self.replies.extend(replies)

    def sent(self) -> list[tuple[str, str]]:
        """(method, path) of every request so far. The bucket is in the host name, so the path is the object key."""
        return [(r.method, unquote(urlsplit(r.url).path)) for r in self.requests]

    def query(self, index: int = 0) -> dict[str, list[str]]:
        return parse_qs(urlsplit(self.requests[index].url).query, keep_blank_values=True)


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Wire:
    """The wire every client built by S3Backend talks to, with credentials that reach nothing."""
    for name in _AMBIENT_AWS_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-access-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret-key")  # pragma: allowlist secret
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-aws-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-aws-credentials"))

    wire = _Wire()
    build_client = backend_module._build_client

    def build(config: S3BackendConfig) -> Any:
        client = build_client(config)
        # A handler that returns a response stands in for the HTTP send, on every attempt.
        client.meta.events.register("before-send.s3", wire)
        return client

    monkeypatch.setattr(backend_module, "_build_client", build)
    return wire


@pytest.fixture
def backend(wire: _Wire) -> S3Backend:
    return S3Backend(S3BackendConfig(bucket=BUCKET))


def _uploaded(request: AWSPreparedRequest) -> bytes:
    """The object bytes of a PutObject request.

    Over HTTPS botocore frames the body as ``aws-chunked``: hex-sized chunks, then the checksum as
    a trailer. The framing is transfer encoding, so it is undone here; what S3 stores is the bytes inside.
    """
    body = request.body
    if not isinstance(body, (bytes, bytearray)):
        assert body is not None
        body.seek(0)
        body = body.read()
    if request.headers.get("Content-Encoding") not in ("aws-chunked", b"aws-chunked"):
        return bytes(body)
    stored = bytearray()
    while True:
        size, _, body = body.partition(b"\r\n")
        length = int(size, 16)
        if length == 0:
            return bytes(stored)
        stored += body[:length]
        assert body[length : length + 2] == b"\r\n"
        body = body[length + 2 :]


def _crc32(data: bytes) -> str:
    return base64.b64encode(struct.pack(">I", zlib.crc32(data))).decode()


@pytest.mark.unit
class TestProtocolCompliance:
    def test_is_a_base_backend(self, backend: S3Backend) -> None:
        assert isinstance(backend, BaseBackend)

    def test_is_not_ttl_inspectable(self, backend: S3Backend) -> None:
        """Objects are immutable: refreshing a TTL would rewrite the whole object."""
        assert not isinstance(backend, TTLInspectableBackend)

    def test_construction_sends_no_request(self, wire: _Wire) -> None:
        S3Backend(S3BackendConfig(bucket=BUCKET))
        assert wire.requests == []


@pytest.mark.unit
class TestGet:
    def test_hit_is_one_unranged_get_object(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=_header() + b"value"))

        assert backend.get("k") == b"value"

        assert wire.sent() == [("GET", f"/{_name('k')}")]  # no HeadObject first
        assert urlsplit(wire.requests[0].url).hostname == f"{BUCKET}.s3.amazonaws.com"
        assert "Range" not in wire.requests[0].headers

    @pytest.mark.parametrize("reply", [_Reply(status=404, code="NoSuchKey"), _Reply(status=404)], ids=["NoSuchKey", "bare-404"])
    def test_absent_object_is_a_miss_in_one_request(self, backend: S3Backend, wire: _Wire, reply: _Reply) -> None:
        wire.script(reply)

        assert backend.get("k") is None
        assert len(wire.requests) == 1

    def test_empty_payload_round_trips(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=_header()))
        assert backend.get("k") == b""

    @time_machine.travel(1_000_000, tick=False)
    def test_entry_is_live_until_its_expiry_second(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=_header(expiry=1_000_001) + b"v"))
        assert backend.get("k") == b"v"

    @time_machine.travel(1_000_000, tick=False)
    def test_expired_entry_is_a_miss_and_is_not_deleted(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=_header(expiry=1_000_000) + b"v"))

        assert backend.get("k") is None
        assert wire.sent() == [("GET", f"/{_name('k')}")]

    @pytest.mark.parametrize(
        "body",
        [b"", b"CK\x01", _header()[:13], b"XX" + _header()[2:] + b"v", b"CK\x02" + _header()[3:] + b"v"],
        ids=["empty", "short", "one-byte-short", "bad-magic", "bad-version"],
    )
    def test_corrupt_entry_is_a_miss_and_is_not_deleted(self, backend: S3Backend, wire: _Wire, body: bytes) -> None:
        wire.script(_Reply(body=body))

        assert backend.get("k") is None
        assert [method for method, _ in wire.sent()] == ["GET"]

    @pytest.mark.parametrize("reserved,flags", [(1, 0), (0, 1), (0, 0x8000)])
    def test_unknown_transform_is_a_miss_and_is_not_deleted(
        self, backend: S3Backend, wire: _Wire, reserved: int, flags: int
    ) -> None:
        wire.script(_Reply(body=_header(reserved=reserved, flags=flags) + b"v"))

        assert backend.get("k") is None
        assert [method for method, _ in wire.sent()] == ["GET"]

    def test_body_is_checked_against_the_checksum_sent_with_it(self, backend: S3Backend, wire: _Wire) -> None:
        body = _header() + b"value"
        wire.script(
            _Reply(body=body, headers={"x-amz-checksum-crc32": _crc32(body)}),
            _Reply(body=body, headers={"x-amz-checksum-crc32": _crc32(b"other bytes")}),
        )

        assert backend.get("k") == b"value"
        with pytest.raises(BackendError) as exc_info:
            backend.get("k")
        assert exc_info.value.error_type is BackendErrorType.TRANSIENT
        assert isinstance(exc_info.value.original_exception, FlexibleChecksumError)

    def test_body_that_ends_early_is_transient(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=_header(), headers={"Content-Length": "100"}))

        with pytest.raises(BackendError) as exc_info:
            backend.get("k")
        assert exc_info.value.error_type is BackendErrorType.TRANSIENT
        assert isinstance(exc_info.value.original_exception, IncompleteReadError)

    def test_timeout_part_way_through_the_body_is_a_timeout(self, backend: S3Backend, wire: _Wire) -> None:
        class _Stalls:
            def read(self, amt: int | None = None) -> bytes:
                raise urllib3.exceptions.ReadTimeoutError(None, None, "Read timed out.")  # type: ignore[arg-type]

        wire.script(_Reply(headers={"Content-Length": "100"}, raw=_Stalls()))

        with pytest.raises(BackendError) as exc_info:
            backend.get("k")
        assert exc_info.value.error_type is BackendErrorType.TIMEOUT


@pytest.mark.unit
class TestExists:
    def test_reads_only_the_header(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(status=206, body=_header()))

        assert backend.exists("k") is True

        assert wire.sent() == [("GET", f"/{_name('k')}")]
        assert wire.requests[0].headers["Range"] in ("bytes=0-13", b"bytes=0-13")

    def test_store_that_ignores_the_range_still_answers(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=_header() + b"the whole object"))
        assert backend.exists("k") is True

    def test_absent_object(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(status=404, code="NoSuchKey"))
        assert backend.exists("k") is False

    @time_machine.travel(1_000_000, tick=False)
    def test_expired_entry_is_a_miss_and_is_not_deleted(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(status=206, body=_header(expiry=999_999)))

        assert backend.exists("k") is False
        assert [method for method, _ in wire.sent()] == ["GET"]

    def test_empty_object_is_a_miss_in_one_request(self, backend: S3Backend, wire: _Wire) -> None:
        """An empty object has no first byte, so the ranged read is refused with a 416."""
        wire.script(_Reply(status=416, code="InvalidRange"))

        assert backend.exists("k") is False
        assert [method for method, _ in wire.sent()] == ["GET"]

    @pytest.mark.parametrize("body", [b"CK\x01", b"XX" + _header()[2:]], ids=["short", "bad-magic"])
    def test_corrupt_entry_is_a_miss_and_is_not_deleted(self, backend: S3Backend, wire: _Wire, body: bytes) -> None:
        wire.script(_Reply(status=206, body=body))

        assert backend.exists("k") is False
        assert [method for method, _ in wire.sent()] == ["GET"]

    def test_unknown_transform_is_a_miss_and_is_not_deleted(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(status=206, body=_header(flags=1)))

        assert backend.exists("k") is False
        assert len(wire.requests) == 1


@pytest.mark.unit
class TestSet:
    @time_machine.travel(1_000_000, tick=False)
    def test_is_one_put_object_of_header_and_value(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply())

        backend.set("k", b"value", ttl=60)

        assert wire.sent() == [("PUT", f"/{_name('k')}")]
        assert wire.query() == {}  # a plain PutObject: no uploads, no uploadId
        assert _uploaded(wire.requests[0]) == _header(expiry=1_000_060) + b"value"
        assert wire.requests[0].headers["Content-Type"] in ("application/octet-stream", b"application/octet-stream")

    def test_large_value_is_still_one_put_object(self, backend: S3Backend, wire: _Wire) -> None:
        """Past the size at which boto3's transfer manager would switch to a multipart upload."""
        value = bytes(9 * 1024 * 1024)
        wire.script(_Reply())

        backend.set("k", value)

        assert wire.sent() == [("PUT", f"/{_name('k')}")]
        assert wire.query() == {}
        assert len(_uploaded(wire.requests[0])) == 14 + len(value)

    def test_upload_carries_a_crc32_checksum(self, backend: S3Backend, wire: _Wire) -> None:
        """boto3's default. Over HTTPS it is a trailer after an aws-chunked body (docs/backends/s3.md)."""
        wire.script(_Reply())

        backend.set("k", b"value")

        headers = wire.requests[0].headers
        assert headers["X-Amz-Trailer"] in ("x-amz-checksum-crc32", b"x-amz-checksum-crc32")
        assert headers["Content-Encoding"] in ("aws-chunked", b"aws-chunked")

    def test_checksums_are_off_when_the_environment_says_so(self, wire: _Wire, monkeypatch: pytest.MonkeyPatch) -> None:
        """The switch docs/backends/s3.md names for a store that refuses them: a plain body, no checksum asked for."""
        monkeypatch.setenv("AWS_REQUEST_CHECKSUM_CALCULATION", "when_required")
        monkeypatch.setenv("AWS_RESPONSE_CHECKSUM_VALIDATION", "when_required")
        backend = S3Backend(S3BackendConfig(bucket=BUCKET))
        wire.script(_Reply(), _Reply(body=_header() + b"value"))

        backend.set("k", b"value")
        backend.get("k")

        put, get = wire.requests
        assert not {"Content-Encoding", "X-Amz-Trailer", "x-amz-checksum-crc32"} & set(put.headers.keys())
        assert _uploaded(put) == _header() + b"value"
        assert "x-amz-checksum-mode" not in get.headers

    @pytest.mark.parametrize("ttl", [None, 0])
    def test_no_ttl_writes_no_expiry(self, backend: S3Backend, wire: _Wire, ttl: int | None) -> None:
        wire.script(_Reply())
        backend.set("k", b"v", ttl=ttl)
        assert _uploaded(wire.requests[0]) == _header(expiry=0) + b"v"

    @pytest.mark.parametrize("ttl", [-1, 10 * 365 * 24 * 60 * 60 + 1])
    def test_out_of_range_ttl_is_refused_before_any_request(self, backend: S3Backend, wire: _Wire, ttl: int) -> None:
        with pytest.raises(BackendError) as exc_info:
            backend.set("k", b"v", ttl=ttl)

        assert exc_info.value.error_type is BackendErrorType.PERMANENT
        assert wire.requests == []

    @pytest.mark.parametrize("ttl", [None, 0, 1, 3600])
    @pytest.mark.parametrize("value", [b"", b"value", bytes(range(256)) * 4])
    @time_machine.travel(1_700_000_000, tick=False)
    def test_object_is_byte_identical_to_the_file_backend(
        self, backend: S3Backend, wire: _Wire, tmp_path: Path, value: bytes, ttl: int | None
    ) -> None:
        key = "ns:app:func:mod.fn:args:" + "ab" * 32 + ":1s"
        cache_dir = tmp_path / "file-backend"
        FileBackend(FileBackendConfig(cache_dir=cache_dir)).set(key, value, ttl=ttl)
        (written,) = [p for p in cache_dir.iterdir() if p.is_file()]
        wire.script(_Reply())

        backend.set(key, value, ttl=ttl)

        assert _uploaded(wire.requests[0]) == written.read_bytes()
        assert wire.sent() == [("PUT", f"/{written.name}")]


@pytest.mark.unit
class TestDelete:
    def test_is_one_delete_object_and_true(self, backend: S3Backend, wire: _Wire) -> None:
        """S3 answers 204 whether or not the object existed, so True means the request succeeded."""
        wire.script(_Reply(status=204))

        assert backend.delete("k") is True
        assert wire.sent() == [("DELETE", f"/{_name('k')}")]

    @pytest.mark.parametrize("reply", [_Reply(status=404, code="NoSuchKey"), _Reply(status=404)], ids=["NoSuchKey", "bare-404"])
    def test_store_that_answers_404_for_an_absent_object_is_still_true(
        self, backend: S3Backend, wire: _Wire, reply: _Reply
    ) -> None:
        wire.script(reply)
        assert backend.delete("k") is True


@pytest.mark.unit
class TestPrefix:
    def test_prefix_precedes_the_name_verbatim(self, wire: _Wire) -> None:
        backend = S3Backend(S3BackendConfig(bucket=BUCKET, prefix="cachekit/v1-"))
        wire.script(_Reply(status=404, code="NoSuchKey"), _Reply(status=404, code="NoSuchKey"), _Reply(status=204), _Reply())

        backend.get("k")
        backend.exists("k")
        backend.delete("k")
        backend.set("k", b"v")

        assert {path for _, path in wire.sent()} == {f"/cachekit/v1-{_name('k')}"}

    def test_prefix_is_not_a_key_prefix(self, wire: _Wire) -> None:
        """A storage location only: nothing reads it as part of the cache key or the AAD."""
        assert not hasattr(S3Backend(S3BackendConfig(bucket=BUCKET, prefix="p/")), "key_prefix")


_STATUS_CASES = [
    (401, "Unauthorized", BackendErrorType.AUTHENTICATION),
    (403, "AccessDenied", BackendErrorType.AUTHENTICATION),
    (403, "InvalidAccessKeyId", BackendErrorType.AUTHENTICATION),
    (403, "SignatureDoesNotMatch", BackendErrorType.AUTHENTICATION),
    (400, "ExpiredToken", BackendErrorType.AUTHENTICATION),
    (400, "InvalidToken", BackendErrorType.AUTHENTICATION),
    (429, "TooManyRequests", BackendErrorType.TRANSIENT),
    (500, "InternalError", BackendErrorType.TRANSIENT),
    (502, None, BackendErrorType.TRANSIENT),
    (503, "SlowDown", BackendErrorType.TRANSIENT),
    (503, "ServiceUnavailable", BackendErrorType.TRANSIENT),
    (504, None, BackendErrorType.TRANSIENT),
    (408, None, BackendErrorType.TIMEOUT),
    (400, "RequestTimeout", BackendErrorType.TIMEOUT),
    (400, "InvalidRequest", BackendErrorType.PERMANENT),
    (404, "NoSuchBucket", BackendErrorType.PERMANENT),
    (412, "PreconditionFailed", BackendErrorType.PERMANENT),
]
_TRANSPORT_CASES = [
    (ReadTimeoutError(endpoint_url="https://s3"), BackendErrorType.TIMEOUT),
    (ConnectTimeoutError(endpoint_url="https://s3"), BackendErrorType.TIMEOUT),
    (TimeoutError(), BackendErrorType.TIMEOUT),
    (EndpointConnectionError(endpoint_url="https://s3"), BackendErrorType.TRANSIENT),
    (ConnectionClosedError(endpoint_url="https://s3"), BackendErrorType.TRANSIENT),
    (HTTPClientError(error="broken"), BackendErrorType.TRANSIENT),
    (SSLError(endpoint_url="https://s3", error="handshake"), BackendErrorType.TRANSIENT),
    (ConnectionResetError(), BackendErrorType.TRANSIENT),
    (CredentialRetrievalError(provider="container-role", error_msg="no answer"), BackendErrorType.TRANSIENT),
    (NoCredentialsError(), BackendErrorType.AUTHENTICATION),
    (PartialCredentialsError(provider="env", cred_var="AWS_SECRET_ACCESS_KEY"), BackendErrorType.AUTHENTICATION),
    (UnauthorizedSSOTokenError(), BackendErrorType.AUTHENTICATION),
    (ParamValidationError(report="bad parameter"), BackendErrorType.PERMANENT),
    (ValueError("?"), BackendErrorType.UNKNOWN),
]
_OPERATIONS = {
    "get": lambda b: b.get("k"),
    "set": lambda b: b.set("k", b"v", ttl=60),
    "delete": lambda b: b.delete("k"),
    "exists": lambda b: b.exists("k"),
}


@pytest.mark.unit
class TestErrors:
    @pytest.mark.parametrize("operation", _OPERATIONS)
    @pytest.mark.parametrize("status,code,error_type", _STATUS_CASES)
    def test_http_status_mapping(
        self, backend: S3Backend, wire: _Wire, operation: str, status: int, code: str | None, error_type: BackendErrorType
    ) -> None:
        wire.script(_Reply(status=status, code=code))

        with pytest.raises(BackendError) as exc_info:
            _OPERATIONS[operation](backend)

        assert exc_info.value.error_type is error_type
        assert exc_info.value.operation == operation
        assert isinstance(exc_info.value.original_exception, ClientError)
        assert len(wire.requests) == 1  # no retry

    @pytest.mark.parametrize("operation", _OPERATIONS)
    @pytest.mark.parametrize(
        "error,error_type", _TRANSPORT_CASES, ids=[f"{i}-{type(e).__name__}" for i, (e, _) in enumerate(_TRANSPORT_CASES)]
    )
    def test_transport_error_mapping(
        self, backend: S3Backend, wire: _Wire, operation: str, error: Exception, error_type: BackendErrorType
    ) -> None:
        wire.script(_Reply(error=error))

        with pytest.raises(BackendError) as exc_info:
            _OPERATIONS[operation](backend)

        assert exc_info.value.error_type is error_type
        assert exc_info.value.original_exception is error
        assert len(wire.requests) == 1  # no retry

    @pytest.mark.parametrize("read", ["get", "exists"])
    def test_miss_without_list_permission_is_an_authentication_error(self, backend: S3Backend, wire: _Wire, read: str) -> None:
        """S3 answers 403, not 404, for an absent object when the caller lacks s3:ListBucket."""
        wire.script(_Reply(status=403, code="AccessDenied"))

        with pytest.raises(BackendError) as exc_info:
            getattr(backend, read)("k")
        assert exc_info.value.error_type is BackendErrorType.AUTHENTICATION

    @pytest.mark.parametrize("read", ["get", "exists"])
    def test_missing_bucket_is_not_a_miss(self, backend: S3Backend, wire: _Wire, read: str) -> None:
        wire.script(_Reply(status=404, code="NoSuchBucket"))

        with pytest.raises(BackendError) as exc_info:
            getattr(backend, read)("k")
        assert exc_info.value.error_type is BackendErrorType.PERMANENT

    def test_unsatisfiable_range_on_a_whole_read_is_an_error(self, backend: S3Backend, wire: _Wire) -> None:
        """Only the header read asks for a range, so only there does a 416 mean an empty object."""
        wire.script(_Reply(status=416, code="InvalidRange"))

        with pytest.raises(BackendError) as exc_info:
            backend.get("k")
        assert exc_info.value.error_type is BackendErrorType.PERMANENT

    def test_ambient_retry_settings_do_not_reach_the_client(self, wire: _Wire, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("AWS_MAX_ATTEMPTS", "5")
        monkeypatch.setenv("AWS_RETRY_MODE", "adaptive")
        backend = S3Backend(S3BackendConfig(bucket=BUCKET))
        wire.script(_Reply(status=503, code="SlowDown"))

        with pytest.raises(BackendError):
            backend.get("k")
        assert len(wire.requests) == 1

    def test_message_carries_no_bucket_object_or_key(self, backend: S3Backend, wire: _Wire) -> None:
        """S3's error text names the resource and the caller; only the code and status reach str(e)."""
        wire.script(_Reply(status=403, code="AccessDenied"))

        with pytest.raises(BackendError) as exc_info:
            backend.get("tenant-42:secret-key")

        text = str(exc_info.value)
        assert "AccessDenied (HTTP 403)" in text
        for leak in (BUCKET, _name("tenant-42:secret-key"), "tenant-42", "about"):
            assert leak not in text

    def test_error_code_that_is_free_text_stays_out_of_the_message(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(status=400, code=f"denied for {BUCKET}"))

        with pytest.raises(BackendError) as exc_info:
            backend.get("k")
        assert "ClientError (HTTP 400)" in str(exc_info.value)
        assert BUCKET not in str(exc_info.value)

    def test_classifier_defaults(self) -> None:
        error = classify_s3_error(KeyError("x"))
        assert error.error_type is BackendErrorType.UNKNOWN
        assert error.operation is None


@pytest.mark.unit
class TestHealthCheck:
    def test_healthy_is_one_object_listing(self, backend: S3Backend, wire: _Wire) -> None:
        wire.script(_Reply(body=b'<?xml version="1.0"?><ListBucketResult><KeyCount>0</KeyCount></ListBucketResult>'))

        healthy, details = backend.health_check()

        assert healthy is True
        assert details["backend_type"] == "s3"
        assert details["bucket"] == BUCKET
        assert isinstance(details["latency_ms"], float)
        assert "error" not in details
        assert wire.sent() == [("GET", "/")]
        query = wire.query()
        assert (query["list-type"], query["max-keys"], query["prefix"]) == (["2"], ["1"], [""])

    def test_listing_is_scoped_to_the_prefix(self, wire: _Wire) -> None:
        wire.script(_Reply(body=b'<?xml version="1.0"?><ListBucketResult/>'))
        S3Backend(S3BackendConfig(bucket=BUCKET, prefix="p/")).health_check()
        assert wire.query()["prefix"] == ["p/"]

    @pytest.mark.parametrize(
        "reply",
        [
            _Reply(status=403, code="AccessDenied"),  # an identity without s3:ListBucket
            _Reply(status=404, code="NoSuchBucket"),
            _Reply(error=ReadTimeoutError(endpoint_url="https://s3")),
        ],
        ids=["no-list-permission", "no-such-bucket", "timeout"],
    )
    def test_unhealthy_reports_the_error_and_does_not_raise(self, backend: S3Backend, wire: _Wire, reply: _Reply) -> None:
        wire.script(reply)

        healthy, details = backend.health_check()

        assert healthy is False
        assert details["backend_type"] == "s3"
        assert "latency_ms" in details
        assert "operation=health_check" in details["error"]
        assert len(wire.requests) == 1


@pytest.mark.unit
class TestConstruction:
    def test_config_defaults_to_the_environment(self, wire: _Wire, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CACHEKIT_S3_BUCKET", BUCKET)
        monkeypatch.setenv("CACHEKIT_S3_PREFIX", "env/")
        wire.script(_Reply(status=404, code="NoSuchKey"))

        S3Backend().get("k")

        assert wire.sent() == [("GET", f"/env/{_name('k')}")]

    def test_client_sends_each_request_once_within_the_configured_timeout(self, wire: _Wire) -> None:
        client_config = S3Backend(S3BackendConfig(bucket=BUCKET, timeout=2.5))._client.meta.config

        assert client_config.retries == {"total_max_attempts": 1, "mode": "standard"}
        assert (client_config.connect_timeout, client_config.read_timeout) == (2.5, 2.5)

    def test_endpoint_url_and_region_reach_the_client(self, wire: _Wire) -> None:
        backend = S3Backend(S3BackendConfig(bucket=BUCKET, endpoint_url="http://127.0.0.1:9", region="eu-west-2"))
        wire.script(_Reply(status=404, code="NoSuchKey"))

        backend.get("k")

        assert backend._client.meta.region_name == "eu-west-2"
        assert wire.requests[0].url == f"http://127.0.0.1:9/{BUCKET}/{_name('k')}"

    def test_missing_library_names_the_extra(self) -> None:
        """In an interpreter where boto3 cannot load: the imports work, the constructor explains."""
        script = (
            "import sys\n"
            "sys.modules['boto3'] = None\n"
            "sys.modules['botocore'] = None\n"
            "import cachekit, cachekit.backends, cachekit.backends.s3\n"
            "from cachekit.backends.s3 import S3Backend, S3BackendConfig\n"
            "try:\n"
            "    S3Backend(S3BackendConfig(bucket='cache-bucket'))\n"
            "except ImportError as exc:\n"
            "    print(exc)\n"
        )
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=60)  # noqa: S603

        assert result.returncode == 0, result.stderr
        assert "pip install 'cachekit[s3]'" in result.stdout

    def test_missing_credentials_raise_on_the_first_operation(self, wire: _Wire, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("AWS_ACCESS_KEY_ID")
        monkeypatch.delenv("AWS_SECRET_ACCESS_KEY")
        backend = S3Backend(S3BackendConfig(bucket=BUCKET))

        with pytest.raises(BackendError) as exc_info:
            backend.get("k")

        assert exc_info.value.error_type is BackendErrorType.AUTHENTICATION
        assert wire.requests == []

    def test_client_boto3_cannot_build_is_a_backend_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def refuses(config: S3BackendConfig) -> Any:
            raise ValueError("Invalid endpoint")

        monkeypatch.setattr(backend_module, "_build_client", refuses)

        with pytest.raises(BackendError) as exc_info:
            S3Backend(S3BackendConfig(bucket=BUCKET))
        assert exc_info.value.operation == "init"


def _serve(wire: _Wire, vector: dict[str, Any], ranged: bool) -> None:
    body = bytes.fromhex(vector["file_hex"])
    wire.script(_Reply(status=206 if ranged else 200, body=body[:14] if ranged else body))


def _reader_clock(vector: dict[str, Any]) -> contextlib.AbstractContextManager[Any]:
    if "reader_now_unix_seconds" not in vector:
        return contextlib.nullcontext()
    return time_machine.travel(vector["reader_now_unix_seconds"], tick=False)


@pytest.mark.unit
@pytest.mark.parametrize("vector", VECTORS, ids=lambda v: v["name"])
class TestProtocolVectors:
    """The protocol's file-backend vectors, served as objects (tests/unit/protocol/fixtures/file-backend.json)."""

    def test_object_name(self, backend: S3Backend, wire: _Wire, vector: dict[str, Any]) -> None:
        wire.script(_Reply(status=404, code="NoSuchKey"))
        backend.get(vector["key_utf8"])
        assert wire.sent() == [("GET", f"/{vector['filename']}")]

    def test_get(self, backend: S3Backend, wire: _Wire, vector: dict[str, Any]) -> None:
        _serve(wire, vector, ranged=False)

        with _reader_clock(vector):
            result = backend.get(vector["key_utf8"])

        self._check(wire, vector, result, miss=None, hit=bytes.fromhex(vector["payload_hex"]))

    def test_exists(self, backend: S3Backend, wire: _Wire, vector: dict[str, Any]) -> None:
        _serve(wire, vector, ranged=True)

        with _reader_clock(vector):
            result = backend.exists(vector["key_utf8"])

        self._check(wire, vector, result, miss=False, hit=True)

    def test_set_writes_the_vector_bytes(self, backend: S3Backend, wire: _Wire, vector: dict[str, Any]) -> None:
        """A writer never sets the reserved byte or a flag, so only unflagged vectors can be written."""
        if vector["reader_action"] == "miss_preserve":
            pytest.skip("this writer emits no reserved byte or flag")
        expiry = vector["expiry_unix_seconds"]
        wire.script(_Reply())

        with time_machine.travel(expiry - 60 if expiry else 0, tick=False):
            backend.set(vector["key_utf8"], bytes.fromhex(vector["payload_hex"]), ttl=60 if expiry else None)

        assert _uploaded(wire.requests[0]).hex() == vector["file_hex"]

    @staticmethod
    def _check(wire: _Wire, vector: dict[str, Any], result: Any, miss: Any, hit: Any) -> None:
        """Whatever the vector's action, the read is one GET: this backend removes nothing on a read."""
        action = vector["reader_action"]
        assert action in ("return_payload", "miss_preserve", "miss_expired")
        assert result == hit if action == "return_payload" else result is miss
        assert [method for method, _ in wire.sent()] == ["GET"]
