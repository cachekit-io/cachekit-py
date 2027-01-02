"""Backend error types and classification.

This module defines error hierarchies for backend operations, enabling
the circuit breaker to make correct decisions without
Redis-specific exception handling. cachekit does not retry a failed request.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from ..hash_utils import redact_cache_key


class BackendErrorType(str, Enum):  # noqa: UP042 - StrEnum would change str() of members
    """Error classification for circuit breaker decisions.

    Inherits from str for JSON serialization and string comparisons.
    ``@cache`` counts a failed read or write toward its circuit breaker when the type is TRANSIENT,
    TIMEOUT or UNKNOWN (see ``BackendErrorClassifier``). A standalone ``CircuitBreaker`` counts every
    type, except those listed in ``CircuitBreakerConfig.excluded_error_types``.

    - TRANSIENT: Temporary failure (connection lost, rate limit, server error)
    - PERMANENT: Unfixable error (bad input, client error)
    - TIMEOUT: Operation exceeded time limit
    - AUTHENTICATION: Credential/auth issue, alert operations team
    - UNKNOWN: Unclassified error, log for investigation

    Example:
        >>> error = BackendError("Connection lost", error_type=BackendErrorType.TRANSIENT)
        >>> if error.is_transient:
        ...     # Temporary: the next request may succeed
        ...     pass
    """

    TRANSIENT = "transient"
    PERMANENT = "permanent"
    TIMEOUT = "timeout"
    AUTHENTICATION = "authentication"
    UNKNOWN = "unknown"


class BackendError(Exception):
    """Base exception for all backend operations.

    The error_type field enables the circuit breaker to make
    correct decisions without inspecting exception types. This approach
    works with any backend (Redis, HTTP, DynamoDB, etc.).

    Designed for serializability across network boundaries. Contains only
    simple types (str, enum) and operation context for debugging.

    Attributes:
        message: Human-readable error message
        error_type: Error classification (see BackendErrorType)
        original_exception: The original exception that caused this error (if any)
        operation: The operation that failed (get, set, delete, exists)
        key: The cache key involved in the operation (optional, for debugging).
            Kept raw on the attribute for programmatic access; the formatted
            exception text carries only its redacted digest (CWE-532).

    Example:
        >>> from redis import ConnectionError as RedisConnectionError
        >>> try:
        ...     # Some Redis operation
        ...     pass
        ... except RedisConnectionError as exc:
        ...     raise BackendError(
        ...         "Redis connection failed",
        ...         error_type=BackendErrorType.TRANSIENT,
        ...         original_exception=exc,
        ...         operation="get",
        ...         key="user:123"
        ...     )
    """

    def __init__(
        self,
        message: str,
        error_type: BackendErrorType = BackendErrorType.UNKNOWN,
        original_exception: Optional[Exception] = None,
        operation: str | None = None,
        key: str | None = None,
    ):
        """Initialize BackendError with error classification and context.

        Args:
            message: Human-readable error message
            error_type: Error classification for circuit breaker decisions
            original_exception: The original exception that caused this error
            operation: The operation that failed (get, set, delete, exists)
            key: The cache key involved in the operation
        """
        self.message = message
        self.error_type = error_type
        self.original_exception = original_exception
        self.operation = operation
        self.key = key
        super().__init__(self._format_message())

    def _format_message(self) -> str:
        """Format error message with operation context."""
        parts = [self.message]
        if self.operation:
            parts.append(f"operation={self.operation}")
        if self.key:
            # Redact, don't truncate: cachekit's own sinks never render str(e)
            # (they go through redact_error_for_log), but application code may
            # log it, and cache keys embed caller-supplied tenant/user identifiers
            # (CWE-532). The fixed-length digest keeps that text
            # correlatable with the sinks' own redact_cache_key() output.
            parts.append(f"key={redact_cache_key(self.key)}")
        if self.error_type:
            parts.append(f"type={self.error_type.value}")
        return " | ".join(parts)

    @property
    def is_transient(self) -> bool:
        """Temporary failure; the next request may succeed.

        Example:
            >>> error = BackendError("Temp failure", error_type=BackendErrorType.TRANSIENT)
            >>> if error.is_transient:
            ...     # Temporary: the next request may succeed
            ...     pass
        """
        return self.error_type == BackendErrorType.TRANSIENT

    @property
    def is_permanent(self) -> bool:
        """Unfixable error; repeating the request fails the same way.

        Example:
            >>> error = BackendError("Invalid key", error_type=BackendErrorType.PERMANENT)
            >>> if error.is_permanent:
            ...     # Log and alert
            ...     pass
        """
        return self.error_type == BackendErrorType.PERMANENT

    @property
    def is_timeout(self) -> bool:
        """Operation exceeded its time limit.

        Example:
            >>> error = BackendError("Operation timeout", error_type=BackendErrorType.TIMEOUT)
            >>> if error.is_timeout:
            ...     # Check backend latency and timeout settings
            ...     pass
        """
        return self.error_type == BackendErrorType.TIMEOUT

    @property
    def is_authentication(self) -> bool:
        """Should alert operations team.

        Example:
            >>> error = BackendError("Invalid creds", error_type=BackendErrorType.AUTHENTICATION)
            >>> if error.is_authentication:
            ...     # Alert ops
            ...     pass
        """
        return self.error_type == BackendErrorType.AUTHENTICATION

    def __repr__(self) -> str:
        """Developer-friendly representation."""
        return f"{type(self).__name__}({self.message!r}, error_type={self.error_type.value!r})"


class LocalCapacityError(BackendError):
    """This process ran out of its own connections or permits, so the request was never sent.

    Raised for an exhausted connection pool and for a backpressure rejection. It is load in this
    process, not a fault of the backend, so ``@cache`` never counts it toward the circuit breaker:
    counted, a burst of concurrent calls would switch caching off at peak load with the backend healthy.

    Example:
        >>> error = LocalCapacityError("Request queue full", error_type=BackendErrorType.TRANSIENT)
        >>> isinstance(error, BackendError), error.is_transient
        (True, True)
    """


class CapabilityNotAvailableError(BackendError):
    """Raised when code requires an optional protocol that backend doesn't implement.

    Used for hard requirements that can't be gracefully degraded. For example,
    if code requires distributed locking but the backend doesn't support it.

    Example:
        >>> from cachekit.backends.errors import CapabilityNotAvailableError
        >>> # Usage pattern:
        >>> # if not hasattr(backend, 'acquire_lock'):
        >>> #     raise CapabilityNotAvailableError("Backend doesn't support locking")
    """

    def __init__(self, message: str):
        """Initialize with permanent error classification.

        Args:
            message: Human-readable error message explaining missing capability
        """
        super().__init__(message, error_type=BackendErrorType.PERMANENT)


class UnsupportedTenantError(TypeError):
    """A tenant id of a type a tenant-scoped backend cannot key by: a bug in the caller.

    Deliberately not a ``BackendError``: nothing is wrong with the cache, so ``@cache`` never
    degrades it to an uncached call or counts it against the circuit breaker, which every tenant
    of the function shares. It reaches the caller before the decorated function runs. A
    ``TypeError``, so ``except TypeError`` still catches it.
    """


class MissingTenantError(RuntimeError):
    """A tenant-scoped backend was asked for with no tenant set.

    Deliberately not a ``BackendError``: it says nothing about the cache's health. A ``@cache``
    call that meets it while resolving its backend runs uncached and is not counted against the
    circuit breaker, which every tenant of the function shares. A ``RuntimeError``, so
    ``except RuntimeError`` still catches it.
    """
