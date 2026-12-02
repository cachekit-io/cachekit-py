"""S3 exception classification for backend abstraction.

Maps botocore and transport exceptions to BackendErrorType for the circuit breaker.
"""

from __future__ import annotations

import re
from typing import Any

from cachekit.backends.errors import BackendError, BackendErrorType

# S3 answers these with HTTP 400, so the status alone would read as a caller's mistake.
_CREDENTIAL_CODES = frozenset({"ExpiredToken", "InvalidToken", "TokenRefreshRequired"})

# The shape of an S3 error code. Anything else in the field is the server's free text.
_ERROR_CODE = re.compile(r"[A-Za-z0-9.]{1,64}")


def error_response(exc: Exception) -> tuple[int | None, str | None]:
    """The HTTP status and S3 error code of a botocore ClientError; (None, None) for anything else."""
    response: Any = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return None, None
    status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    code = response.get("Error", {}).get("Code")
    return (status if isinstance(status, int) else None), (code if isinstance(code, str) else None)


def _classify(exc: Exception) -> tuple[BackendErrorType, str]:
    """The error type for exc, and the word that names it in the message."""
    from botocore.exceptions import (
        BotoCoreError,
        ClientError,
        ConnectTimeoutError,
        CredentialRetrievalError,
        FlexibleChecksumError,
        HTTPClientError,
        IncompleteReadError,
        MetadataRetrievalError,
        NoCredentialsError,
        PartialCredentialsError,
        ReadTimeoutError,
        SSOError,
    )
    from botocore.exceptions import ConnectionError as BotoConnectionError

    # Before the connection branches: botocore's ConnectTimeoutError is also its ConnectionError,
    # and its ReadTimeoutError an HTTPClientError.
    if isinstance(exc, (ConnectTimeoutError, ReadTimeoutError, TimeoutError)):
        return BackendErrorType.TIMEOUT, "timeout"
    if isinstance(exc, ClientError):
        status, code = error_response(exc)
        if status in (401, 403) or code in _CREDENTIAL_CODES:
            return BackendErrorType.AUTHENTICATION, "authentication error"
        if status == 408 or code == "RequestTimeout":  # S3 sends RequestTimeout as a 400
            return BackendErrorType.TIMEOUT, "timeout"
        if status == 429 or (status is not None and status >= 500):
            return BackendErrorType.TRANSIENT, "transient error"
        return BackendErrorType.PERMANENT, "permanent error"
    if isinstance(exc, (NoCredentialsError, PartialCredentialsError, SSOError)):
        return BackendErrorType.AUTHENTICATION, "authentication error"
    # A credential provider that did not answer (a container or instance metadata endpoint, a
    # credential process) is not a refused credential. IncompleteReadError: the response body
    # ended early. FlexibleChecksumError: the bytes received do not match the checksum sent with them.
    if isinstance(
        exc,
        (
            HTTPClientError,
            BotoConnectionError,
            IncompleteReadError,
            FlexibleChecksumError,
            CredentialRetrievalError,
            MetadataRetrievalError,
            OSError,
        ),
    ):
        return BackendErrorType.TRANSIENT, "transient error"
    if isinstance(exc, BotoCoreError):
        # What is left is the request never being sendable: a parameter botocore refuses, a
        # configuration it cannot use. The next call fails the same way.
        return BackendErrorType.PERMANENT, "permanent error"
    return BackendErrorType.UNKNOWN, "unknown error"


def classify_s3_error(
    exc: Exception,
    operation: str | None = None,
    key: str | None = None,
) -> BackendError:
    """Classify an S3 exception into BackendError with error_type.

    Args:
        exc: Original exception from boto3, botocore or the HTTP transport.
        operation: Operation that failed (get, set, delete, exists, health_check).
        key: Cache key involved (optional, for debugging).

    Returns:
        BackendError with appropriate error_type classification.

    Examples:
        A 403 is an authentication error:

        >>> from botocore.exceptions import ClientError
        >>> def failure(code: str, status: int) -> ClientError:
        ...     return ClientError({"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, "GetObject")
        >>> classify_s3_error(failure("AccessDenied", 403), operation="get").error_type.value
        'authentication'

        A 503 is transient, and a transport timeout gets its own category:

        >>> classify_s3_error(failure("SlowDown", 503), operation="set").error_type.value
        'transient'
        >>> classify_s3_error(TimeoutError(), operation="get").error_type.value
        'timeout'
    """
    error_type, label = _classify(exc)
    # Only the error code and the HTTP status, or the exception TYPE, go in the message: S3's error
    # text names the bucket, the object and the caller's identity, and the message reaches log
    # sinks via str(e) (CWE-532). Full details stay on original_exception.
    status, code = error_response(exc)
    name = code if code is not None and _ERROR_CODE.fullmatch(code) else type(exc).__name__
    detail = f"{name} (HTTP {status})" if status is not None else name
    return BackendError(
        message=f"S3 {label} during {operation}: {detail}",
        error_type=error_type,
        original_exception=exc,
        operation=operation,
        key=key,
    )
