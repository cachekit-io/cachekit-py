from __future__ import annotations

import asyncio
import contextlib
import contextvars
import copy
import functools
import inspect
import io
import logging
import math
import os
import threading
import time
from collections.abc import AsyncIterator, Callable, Hashable, Iterator
from enum import Enum
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar, Union

from cachekit.hash_utils import _WarnThrottle, redact_error_for_log

from .. import invalidation, l1_cache
from .._rust_serializer import HitCounter, HitMemo

# _memo_key, the memo key of a call's arguments or None when the memo (create_cache_wrapper's HitMemo)
# does not take the call, is the extension's memo_key, so the lock-free hit and the slow path that
# memoises compute one key. rust/src/l1_hit.rs documents which calls it takes and the memo's bounds.
from .._rust_serializer import memo_key as _memo_key
from ..backends.base import _WRITE_DEADLINES
from ..backends.errors import BackendError, LocalCapacityError, MissingTenantError, UnsupportedTenantError
from ..cache_handler import (
    BackendCallError,
    CacheHandlerStrategy,
    CacheHit,
    CacheOperationHandler,
    CacheSerializationHandler,
    L2MissProbe,
    StandardCacheHandler,
    TenantResolutionError,
    _set_l2,
    _supports_multi_delete,
    _written_copy_expiry,
    get_backend_provider,
    get_logger,
    handle_decrypt_failure,
    probe_l2_miss,
    redact_cache_key,
    supports_fill_lock,
    supports_key_tracking,
    supports_locking,
    supports_streaming_write,
    supports_swr,
    supports_ttl_inspection,
    warn_ttl_refresh_unsupported,
    write_deadlines_reachable,
)
from ..config.validation import ConfigurationError, hide_secret
from ..interop import (
    InteropError,
    bind_flat_args,
    encode_interop_value,
    ensure_interop_backend_compatible,
    generate_interop_key,
    validate_interop_config,
)
from ..key_generator import CacheKeyGenerator
from ..l1_cache import DEFAULT_L1_TTL_SECONDS, MAX_ENTRY_SHARE, get_l1_cache
from ..object_cache import ObjectCache, ScopedEpochStripes
from ..reliability import BackendErrorClassifier, CircuitBreakerConfig
from ..serializers import SERIALIZER_REGISTRY
from ..serializers.base import SerializationError
from ..serializers.encryption_wrapper import (
    DecryptionAuthenticationError,
    EncryptionWrapper,
    KeyringConfigurationError,
    TenantMismatchError,
)

# Config import removed - using direct DecoratorConfig integration
from .l1_latency import SAMPLE_BITS, L1LatencyReport, sampling_rng
from .orchestrator import FeatureOrchestrator
from .orchestrator import logger as _operation_logger
from .single_flight import AsyncFlights, ThreadFlights
from .stats_context import reset_current_function_stats, set_current_function_stats
from .tenant_context import TenantContextExtractor
from .write_behind import Entry, WriteBehind
from .write_behind import cancel as _cancel_writes

if TYPE_CHECKING:
    from pydantic import SecretStr

    from ..backends.base import BaseBackend, LockableBackend
    from ..serializers.base import SerializerProtocol, VerifiedPayload


def _resolve_lazy_backend() -> BaseBackend:
    """Backend for a decorator that was applied without ``backend=``.

    Consulted at FIRST CALL, not at decoration, so ``set_default_backend()``
    takes effect regardless of whether it ran before or after the module holding
    the decorated function was imported. The result is kept for the
    life of the wrapper and shared by every later call, so it must not capture
    anything request-scoped — the env-resolved Redis backend reads the tenant per
    operation for exactly this reason.
    """
    from ..config.decorator import get_default_backend

    default = get_default_backend()
    return default if default is not None else get_backend_provider().get_backend()


F = TypeVar("F", bound=Callable[..., Any])
_T = TypeVar("_T")

_logger = logging.getLogger(__name__)

# Cap on concurrent L1-only SWR background refreshes per wrapped function.
# Bounds resource usage when many distinct keys go stale together; at capacity
# the refresh is skipped (stale keeps being served) and a later hit retries.
_L1_SWR_MAX_CONCURRENT_REFRESHES = 32

# Why a refresh never ran when its arguments cannot be snapshotted: every call of that shape
# skips it, so the entry is recomputed only in the foreground once it expires.
_NOT_DEEP_COPYABLE = ": arguments not deep-copyable, so refresh-ahead cannot run for this call"

# Keys per multi-key L2 delete in a whole-function invalidation: bounds each server-side
# command, like the Redis registry drain's chunk.
_DELETE_BATCH = 10_000

# Backed-mode (L2) SWR revalidation pool — deliberately separate from the L1
# constant above so the two features can be tuned independently.
_L2_SWR_MAX_CONCURRENT_REFRESHES = 32

# Background refresh_ttl_on_get pool, same bound as the L2 SWR pool.
_TTL_REFRESH_MAX_CONCURRENT = 32
# Lease on the slot and key of a refresh whose event loop has stopped, from admission; the same
# lease length as L2 SWR. A stopped loop runs no timers, so its client timeout never fires and
# this lease is what releases the slot. It is an assumption, not a server bound: a PATCH the
# refresh already sent is assumed answered within it (see _schedule_ttl_refresh).
_TTL_REFRESH_STOPPED_LOOP_HOLD_SECONDS = 30.0
# The same lease, for the same reason, on an SWR refresh (both pools, see _RefreshPool).
_SWR_STOPPED_LOOP_HOLD_SECONDS = 30.0


class _RefreshPool:
    """One decorated function's pool of SWR background refreshes: a cap, plus optional per-key dedup.

    The cap has _schedule_ttl_refresh's two tiers. It is hard on threads and running event loops:
    at most cap holders, counted across threads under the lock. It is best-effort on stopped loops:
    a task whose loop is not running keeps its slot and key for _SWR_STOPPED_LOOP_HOLD_SECONDS from
    admission, and the next acquire after that drops it, calls its on_prune and cancels it on its own
    loop. A finished task that never released (cancelled before it first ran) is dropped at once.

    A holder ends with release, which says whether it still held its slot. A pruned task that runs
    again gets False and must leave its key alone, as a newer refresh may hold it by then.
    """

    def __init__(self, cap: int) -> None:
        self._cap = cap
        self._lock = threading.Lock()
        # slot -> (dedup key, task once bound, admitted at, on_prune)
        self._holders: dict[object, tuple[str | None, asyncio.Task[None] | None, float, Callable[[], None] | None]] = {}
        self._pid = os.getpid()

    def acquire(self, key: str | None = None, on_prune: Callable[[], None] | None = None) -> object | None:
        """Prune, then admit a refresh: a slot for bind and release, or None if key is held or the pool is full."""
        if self._pid != os.getpid():
            # Forked child: the parent's holders never end here, and its lock may be held. A thread
            # racing this swap can lose its new holder: that refresh then settles nothing, and its
            # key waits for its hard TTL.
            self._lock, self._holders, self._pid = threading.Lock(), {}, os.getpid()
        now = time.monotonic()
        pruned: list[tuple[asyncio.Task[None], Callable[[], None] | None]] = []
        with self._lock:
            for slot, (_, task, admitted, prune_cb) in list(self._holders.items()):
                if task is not None and (
                    task.done() or (not task.get_loop().is_running() and now - admitted >= _SWR_STOPPED_LOOP_HOLD_SECONDS)
                ):
                    del self._holders[slot]
                    pruned.append((task, prune_cb))
            slot = None
            if len(self._holders) < self._cap and (key is None or all(held != key for held, *_ in self._holders.values())):
                slot = object()
                self._holders[slot] = (key, None, now, on_prune)
        for task, prune_cb in pruned:
            if prune_cb is not None:
                prune_cb()
            # Its slot is free for reuse now, so the task must not run on if its loop resumes.
            with contextlib.suppress(RuntimeError):  # a closed loop never runs it again
                task.get_loop().call_soon_threadsafe(task.cancel)
        return slot

    def bind(self, slot: object, task: asyncio.Task[None]) -> None:
        """Attach the task admitted under slot: the pool can then prune it, and its strong ref keeps
        a fire-and-forget refresh from being collected mid-flight (asyncio keeps only weak refs)."""
        with self._lock:
            held = self._holders.get(slot)
            if held is not None:  # an eager task may already have finished and released
                self._holders[slot] = (held[0], task, held[2], held[3])

    def holds(self, slot: object) -> bool:
        """Whether slot is still held. A pruned task checks this before a write: its cancellation
        lands only if the code it awaits lets CancelledError through."""
        if self._pid != os.getpid():
            return False
        with self._lock:
            return slot in self._holders

    def release(self, slot: object) -> bool:
        """End a holder. False if it no longer held a slot: pruned, or admitted before a fork."""
        if self._pid != os.getpid():
            return False
        with self._lock:
            return self._holders.pop(slot, None) is not None


def _ttl_refresh_done_callback(task: asyncio.Task, cache_key: str) -> None:
    """Callback for background TTL refresh tasks to handle errors.

    This callback logs errors from fire-and-forget TTL refresh tasks
    instead of letting them be silently dropped.

    Args:
        task: The completed asyncio Task
        cache_key: The cache key being refreshed (for logging context)
    """
    try:
        exc = task.exception()
        if exc is not None:
            _logger.debug("Background TTL refresh failed for %s: %s", redact_cache_key(cache_key), redact_error_for_log(exc))
    except asyncio.CancelledError:
        # Task was cancelled (e.g., during shutdown) - this is expected, don't log
        pass


class _DeferredCopy:
    """Who drops a write-behind miss's L1 copy when it would outlive its write's bound (API-103).

    The writer can land before or after the miss's L1 put, and both run under ``lock``. A put that comes
    second puts the copy already bounded by ``l1_until``; a write that comes second compares ``l1_until``
    with the ``put_until`` the put recorded, and drops a copy that would outlive it.
    """

    __slots__ = ("l1_until", "lock", "put_until")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.put_until: float | None = None  # the expires_at the miss's L1 copy was put with
        self.l1_until: float | None = None  # the write's bound, once it landed with one


class _LockPhase:
    """How far a lock clause got, so its handler can tell where a lock error was raised.

    ``entered``: ``acquire_lock`` yielded, so an error is no longer an acquire failure.
    ``body_exited``: the body left without raising, so only the release can have failed.
    """

    __slots__ = ("body_exited", "entered")

    def __init__(self) -> None:
        self.entered = False
        self.body_exited = False


@contextlib.asynccontextmanager
async def _phased(lock: contextlib.AbstractAsyncContextManager[_T], phase: _LockPhase) -> AsyncIterator[_T]:
    """Enter ``lock`` and record each phase it reaches in ``phase``."""
    async with lock as acquired:
        phase.entered = True
        yield acquired
        phase.body_exited = True


@contextlib.asynccontextmanager
async def _fill_lock(
    backend: LockableBackend, key: str, timeout: float, blocking_timeout: float
) -> AsyncIterator[tuple[bool, bool]]:
    """The miss path's lock: ``(acquired, uncontended)``.

    A backend with ``acquire_fill_lock`` reports whether its first lock attempt won, and releases
    without blocking the caller. Any other lockable backend reports every grant as
    contended, so the caller keeps the post-lock double-check read.
    """
    if supports_fill_lock(backend):
        async with backend.acquire_fill_lock(key, timeout=timeout, blocking_timeout=blocking_timeout) as grant:
            yield grant
    else:
        async with backend.acquire_lock(key, timeout=timeout, blocking_timeout=blocking_timeout) as acquired:
            yield acquired, False


class CacheInfo(NamedTuple):
    """Cache statistics for a decorated function.

    Matches functools.lru_cache API for consistency.

    Note on TTL:
    TTL remaining is NOT exposed here because cache_info() is per-function, but TTL is per-key.
    A single decorated function with variable arguments caches multiple independent keys:
        @cache(ttl=3600)
        def query(user_id: int):
            ...
        query(1)  # cached at T0, expires at T0+3600
        query(2)  # cached at T1, expires at T1+3600
    At time T1+100, what's the "TTL remaining"? Different for each key.
    Tracking all TTLs requires per-key overhead. Use Redis TTL commands directly if needed.

    Examples:
        Create CacheInfo with statistics:

        >>> info = CacheInfo(
        ...     hits=100, misses=20, l1_hits=80, l2_hits=20,
        ...     maxsize=None, currsize=None, l2_avg_latency_ms=2.5,
        ...     last_operation_at=1700000000.0, session_id="test-session"
        ... )
        >>> info.hits
        100
        >>> info.l1_hits + info.l2_hits == info.hits
        True

        Access hit ratio:

        >>> total = info.hits + info.misses
        >>> round(info.hits / total, 2)
        0.83

        Read a decorated function's statistics with ``cache_info()``. With nothing configured, the
        second call is an L1 hit:

        >>> from cachekit import cache
        >>> @cache()
        ... def square(x):
        ...     return x * x
        >>> square(4), square(4)
        (16, 16)
        >>> info = square.cache_info()
        >>> info.hits, info.misses, info.l1_hits, info.l2_hits
        (1, 1, 1, 0)
        >>> info.maxsize is None and info.currsize is None
        True
    """

    hits: int  # Total cache hits (L1 + L2)
    misses: int  # Total cache misses
    l1_hits: int  # L1 (in-memory) hits only
    l2_hits: int  # L2 (backend) hits only
    maxsize: int | None  # Not applicable for external cache (always None)
    currsize: int | None  # Not applicable (always None)
    l2_avg_latency_ms: float  # Average L2 (Redis) latency in milliseconds
    last_operation_at: float | None  # Unix timestamp of last cache operation
    session_id: str | None = None  # Function-specific session ID for correlation


class InvalidationOutcome(Enum):
    """What one exact-key ``invalidate_cache(*args)`` or ``ainvalidate_cache(*args)`` call did in L2.

    Invalidation never raises on a backend failure, so this return value is how a caller learns
    whether the entry is gone from shared L2. On ``@cache``, whole-function invalidation (no arguments
    on a function that takes parameters) reports nothing and returns ``None``; ``@cache.local``
    returns ``NO_L2`` for it, as for every call.

    - ``SUCCEEDED``: the L2 delete of the key returned normally. The entry is no longer in L2; the
      delete does not say whether one was there.
    - ``FAILED``: the L2 delete raised (logged at ERROR), or the backend could not be resolved for the
      call (logged at DEBUG only). The entry may still be served from L2.
    - ``NO_L2``: there is no L2 to delete from: L1-only mode (``backend=None``) or ``@cache.local``.

    Only the key the call derives counts. The pre-0.20.0 key that an invalidation also deletes does
    not change the outcome.

    Examples:
        >>> from cachekit import InvalidationOutcome, cache
        >>> @cache(backend=None)
        ... def square(x: int) -> int:
        ...     return x * x
        >>> square(3)
        9
        >>> square.invalidate_cache(3) is InvalidationOutcome.NO_L2
        True
    """

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NO_L2 = "no_l2"


class _FunctionStats:
    """Tracks cache performance statistics for a single decorated function.

    Thread Safety:
        All methods are safe to call from multiple threads concurrently. L1 hits
        are counted without a lock, by a native atomic counter: one is recorded
        per L1 hit, the decorator's hottest path. Everything else is updated
        under an RLock. Statistics are shared across all threads calling the
        same decorated function.

    Attributes:
        l1_hit_counter: Counts L1 cache hits and stamps the latest (HitCounter)
        _l2_hits: Count of L2 cache hits (Redis)
        _misses: Count of cache misses
        _l2_cumulative_latency_ms: Sum of L2 operation latencies (ms)
        _lock: RLock for thread-safe updates
        _function_identifier: Module and function name for session ID generation
        session_id: Function-specific session identifier (lazily regenerated after clear)

    Examples:
        Track cache hits and misses:

        >>> stats = _FunctionStats("mymodule.myfunc")
        >>> stats.record_l1_hit()
        >>> stats.record_l2_hit(2.5)
        >>> stats.record_miss()
        >>> info = stats.get_info()
        >>> info.hits
        2
        >>> info.l1_hits
        1
        >>> info.l2_hits
        1
        >>> info.misses
        1

        L2 average latency is tracked:

        >>> stats2 = _FunctionStats("test.func")
        >>> stats2.record_l2_hit(2.0)
        >>> stats2.record_l2_hit(4.0)
        >>> stats2.get_info().l2_avg_latency_ms
        3.0

        Clear resets all statistics:

        >>> stats.clear()
        >>> info = stats.get_info()
        >>> info.hits
        0
    """

    def __init__(self, function_identifier: str = "default", l1_enabled: bool = True):
        """Initialize statistics tracker.

        Args:
            function_identifier: Function identifier for session ID generation.
                                Format: "{module}.{function_name}". Defaults to "default".
            l1_enabled: Whether L1 (in-memory) cache is enabled for this function.
                       Used for rate limit classification headers. Defaults to True.
        """
        self._lock = threading.RLock()
        self._misses = 0
        # Reset in place, never replaced: create_cache_wrapper binds its hit method once.
        self.l1_hit_counter = HitCounter()
        self._l2_hits = 0
        self._l2_cumulative_latency_ms = 0.0  # Sum of all L2 latencies
        self._l2_cached_avg_ms = 0.0  # Cached average (recalculated on L2 hit)
        self._last_operation_at: float | None = None  # Unix timestamp of the last locked update
        self._function_identifier = function_identifier  # Store for lazy session ID generation
        self._clear_count = 0  # Incremented on each cache_clear() call
        self.session_id: str | None = None  # Lazy-initialized on first access
        self.l1_enabled = l1_enabled  # Rate limit classification flag

    def record_l1_hit(self):
        """Record an L1 (in-memory) cache hit, on the lock-free counter."""
        self.l1_hit_counter.hit()

    def record_l2_hit(self, latency_ms: float):
        """Record an L2 (Redis) cache hit with latency measurement."""
        with self._lock:
            self._l2_hits += 1
            self._l2_cumulative_latency_ms += latency_ms
            # Recalculate average immediately when new L2 hit recorded
            self._l2_cached_avg_ms = self._l2_cumulative_latency_ms / self._l2_hits
            self._last_operation_at = time.time()

    def record_miss(self):
        """Record a cache miss."""
        with self._lock:
            self._misses += 1
            self._last_operation_at = time.time()

    def _ensure_session_id(self) -> str:
        """Lazily generate session ID if not set.

        Called on first use or after cache_clear(). Generates a new session ID
        by combining current process UUID with function identifier and clear count.

        Returns:
            str: Function-specific session ID with format:
                 "{uuid}:{module}.{func}" (clear_count=0)
                 "{uuid}:{module}.{func}#N" (clear_count>0, where N is the count)

        Note:
            Must be called within self._lock for thread safety.
            Clear count is appended to make session IDs unique after each cache_clear().
        """
        if self.session_id is None:
            from .session import get_session_id

            base_id = f"{get_session_id()}:{self._function_identifier}"
            # Append clear count if cache has been cleared (makes session ID unique)
            if self._clear_count > 0:
                self.session_id = f"{base_id}#{self._clear_count}"
            else:
                self.session_id = base_id
        return self.session_id

    def get_info(self) -> CacheInfo:
        """Get current statistics as CacheInfo."""
        with self._lock:
            # Ensure session ID is initialized (lazy init or post-clear regeneration)
            current_session_id = self._ensure_session_id()
            l1_hits = self.l1_hit_counter.count
            # The later of the last locked update and the last L1 hit, which the counter stamps
            last_operation_at = self._last_operation_at
            last_l1_hit = self.l1_hit_counter.last_hit
            if last_l1_hit is not None and (last_operation_at is None or last_l1_hit > last_operation_at):
                last_operation_at = last_l1_hit

            return CacheInfo(
                hits=l1_hits + self._l2_hits,
                misses=self._misses,
                l1_hits=l1_hits,
                l2_hits=self._l2_hits,
                maxsize=None,  # Not applicable for external cache
                currsize=None,  # Not applicable
                l2_avg_latency_ms=self._l2_cached_avg_ms,
                last_operation_at=last_operation_at,
                session_id=current_session_id,
            )

    def clear(self):
        """Reset all statistics and regenerate session ID.

        When cache is cleared (via cache_clear()), statistics are reset to zero
        and a new session ID is generated. This prevents backend validation errors
        when session counters decrease (which would otherwise appear as a replay attack).

        Session regeneration happens lazily on next cache operation - session_id is
        set to None here, and will be regenerated on next get_info() call with an
        incremented clear count appended (e.g., "{uuid}:{func}#1", "{uuid}:{func}#2", etc.).
        """
        with self._lock:
            self._misses = 0
            self.l1_hit_counter.reset()
            self._l2_hits = 0
            self._l2_cumulative_latency_ms = 0.0
            self._l2_cached_avg_ms = 0.0
            self._last_operation_at = None
            # Increment clear count (makes next session ID unique)
            self._clear_count += 1
            # Clear session ID - will be regenerated with new clear count on next operation
            self.session_id = None

    def _reset_for_new_process(self) -> None:
        """Discard state inherited across fork(): fresh lock, zeroed counters, new session.

        Only called from the post-fork handler while the child is still
        single-threaded. The lock must be replaced, not acquired: a parent
        thread holding it at fork time leaves it permanently locked in the
        child. session_id=None re-derives lazily from the child's own
        process UUID (see decorators.session), so the child never reports
        under the parent's session ID with reset counters — which the
        server's anti-replay validation would reject.
        """
        self._lock = threading.RLock()
        self._misses = 0
        self.l1_hit_counter.reset()
        self._l2_hits = 0
        self._l2_cumulative_latency_ms = 0.0
        self._l2_cached_avg_ms = 0.0
        self._last_operation_at = None
        self._clear_count = 0
        self.session_id = None


# Process-global registry: one _FunctionStats per function identifier.
# Session IDs are derived from process UUID + module.qualname and are thus
# stable across re-decorations — a fresh counter object per decoration
# (factory / per-call patterns) would send counters that go backwards under
# an unchanged session ID, which the server's anti-replay validation rejects
# by silently stripping the session tag. Strong references are deliberate:
# counters must outlive any individual wrapper so a rebuilt wrapper
# continues the same monotonic sequence.
_function_stats_registry: dict[str, _FunctionStats] = {}
_function_stats_registry_lock = threading.Lock()


def _get_function_stats(function_identifier: str, l1_enabled: bool) -> _FunctionStats:
    """Get or create the shared stats tracker for a function identifier.

    Re-decorating the same function reuses the existing tracker. The most
    recent decoration's l1_enabled wins: the flag only feeds the rate-limit
    classification header, and the newest decoration reflects the current
    configuration.
    """
    with _function_stats_registry_lock:
        stats = _function_stats_registry.get(function_identifier)
        if stats is None:
            stats = _FunctionStats(function_identifier=function_identifier, l1_enabled=l1_enabled)
            _function_stats_registry[function_identifier] = stats
        else:
            stats.l1_enabled = l1_enabled
        return stats


def _reset_stats_after_fork() -> None:
    """Reset every registered stats tracker in a newly forked child.

    The child inherits the parent's counters and cached session IDs;
    reporting them would either continue the parent's session from another
    process or reset counters under the parent's session ID — both corrupt
    server-side session telemetry. The child is single-threaded here, so
    wholesale lock replacement is safe.
    """
    global _function_stats_registry_lock
    _function_stats_registry_lock = threading.Lock()
    for stats in _function_stats_registry.values():
        stats._reset_for_new_process()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_reset_stats_after_fork)


# Lazy logger initialization to avoid import-time container access
def logger():
    """Get the logger instance lazily."""
    return get_logger()


# An encrypting serializer is refused on a decorator in every mode. EncryptionWrapper binds each ciphertext to its
# cache key, but the handler never passes a key to the serializer it is given, so every store would raise and the
# function would run on every call. Encryption on a decorator is encryption=True / @cache.secure: the handler then
# builds the wrapper itself, behind its tenant-mode and serializer (ENC-2) checks.
_ENCRYPTING_SERIALIZER_REFUSAL = (
    "EncryptionWrapper (or the serializer name 'encrypted') cannot be a cache decorator's serializer: "
    "the decorator never gives it the cache key each ciphertext is bound to, so it would never store an "
    "entry. To encrypt, use @cache.secure(master_key=..., serializer=...) with the inner serializer "
    "(omit serializer= for the default MessagePack); it builds the EncryptionWrapper itself."
)


# The L1 hit-latency timer's draw, chance and clock. Globals, not closure cells: a wrapper's every free variable
# costs its every call, the memoised L1-only hit included, which never times anything. A test can replace them.
# getrandbits(k) == 0 holds with probability 2**-k: one draw, and a cached small int rather than a new float.
# The generator, and how a forked child reseeds it, are l1_latency.sampling_rng's.
_getrandbits = sampling_rng.getrandbits
_perf_counter_ns = time.perf_counter_ns


def _latency_report_of(backend: object) -> L1LatencyReport | None:
    """The L1 hit-latency report a backend sends with its requests (a CachekitIO backend with telemetry on), or None.

    Read statically: a Mock or ``__getattr__`` proxy answers any attribute, and must not be read as one.
    """
    report = inspect.getattr_static(backend, "l1_latency_report", None)
    return report if isinstance(report, L1LatencyReport) else None


def _record_l1_latency(report: L1LatencyReport, timed_from: int) -> None:
    """Record a timed L1 hit that has its value. Telemetry never costs a served hit: the call sits inside the hit's
    ``try``, whose broad handler would read a failure here as a poisoned entry, invalidate it and go to L2, a second
    outcome for one call. So a failure is logged and the hit's duration dropped."""
    try:
        report.record(timed_from, _perf_counter_ns)
    except Exception as e:  # noqa: BLE001 (see the docstring)
        _logger.debug("L1 hit latency not recorded: %s", type(e).__name__)


# What HitMemo.get returns when it cannot answer a call.
_MISS = object()


class _Names:
    """A function's __module__ and __qualname__ as read once: what CacheKeyGenerator.generate_key reads off func.

    Building a key from this rather than the function binds the key to one read of the names, so a
    rename while the key is built cannot give it names other than the ones its memo admission checked.
    """

    def __init__(self, module: Any, qualname: Any) -> None:
        self.__module__ = module
        self.__qualname__ = qualname


def _is_encrypting_serializer(serializer: object) -> bool:
    """An EncryptionWrapper instance (subclasses included) or a registry name that resolves to one."""
    return isinstance(serializer, EncryptionWrapper) or (
        isinstance(serializer, str) and SERIALIZER_REGISTRY.get(serializer) is EncryptionWrapper
    )


def create_cache_wrapper(
    func: F,
    config: Any = None,  # DecoratorConfig | None (avoid circular import)
    ttl: int | None = None,
    stale_ttl: int | None = None,
    namespace: str | None = None,
    # Serialization & Security
    serializer: Union[str, SerializerProtocol] = "default",  # type: ignore[name-defined]
    integrity_checking: bool = True,
    encryption: bool | None = None,
    tenant_extractor: TenantContextExtractor | None = None,
    single_tenant_mode: bool = False,
    deployment_uuid: str | None = None,
    master_key: str | SecretStr | None = None,
    encryption_fail_closed: bool | None = None,
    # Performance features
    refresh_ttl_on_get: bool = False,
    ttl_refresh_threshold: float = 0.5,
    write_behind: bool = False,
    fast_mode: bool = False,
    l1_enabled: bool = True,
    backend: Any = None,
    # Reliability features
    circuit_breaker: bool = True,
    backpressure: bool = True,
    max_concurrent_requests: int = 100,
    # Monitoring features
    collect_stats: bool = True,
    enable_structured_logging: bool = True,
    # Interop mode (interop/v1): explicit cross-SDK operation name (None = auto mode)
    interop: str | None = None,
    # Last, so existing positional calls keep their bindings
    distributed_lock: bool = True,
) -> F:
    """Create cache wrapper for a function with specified configuration.

    This is the core wrapper factory that creates the actual sync/async
    wrapper functions with all enterprise features configured.

    Args:
        func: Function to wrap with caching
        ttl: Cache time-to-live in seconds (None = no expiration)
        namespace: Cache key namespace prefix
        serializer: Serializer instance or name. Accepts either:
                   - String name: "default" (MessagePack), "arrow" (DataFrames as Arrow IPC)
                   - SerializerProtocol instance: Custom serializer implementing the protocol
                   An EncryptionWrapper instance or the "encrypted" name raises ConfigurationError:
                   encrypt with encryption=True (@cache.secure) and pass the inner serializer here.
        encryption: Tri-state zero-knowledge encryption control (AES-256-GCM), orthogonal
                   to serializer - wraps any serializer whose class declares cross_sdk_compatible=True with encryption.
                   - None (default): no intent stated. Plaintext when no master key is present;
                     ConfigurationError at construction when one is, from master_key= or
                     CACHEKIT_MASTER_KEY (see the activation table in
                     docs/features/zero-knowledge-encryption.md).
                   - True: force encryption ON (key inline or from CACHEKIT_MASTER_KEY).
                   - False: explicit per-function opt-out — never encrypts, even when
                     CACHEKIT_MASTER_KEY is set (issue #128).
        tenant_extractor: Optional tenant ID extractor for multi-tenant encryption.
                         Only used if encryption=True.
                         If None: single-tenant mode (tenant_id "default" unless deployment_uuid /
                         CACHEKIT_DEPLOYMENT_UUID is set).
                         If provided: multi-tenant mode (extracts tenant_id from function args/kwargs).
                         A failed extraction is logged and the result is not written to the cache
                         (no fallback to a shared key).
        single_tenant_mode: Explicitly enable single-tenant mode (requires encryption=True).
                           Mutually exclusive with tenant_extractor. Prevents accidental shared
                           keys in multi-tenant deployments by requiring explicit configuration.
        deployment_uuid: Optional explicit tenant_id override for single-tenant mode (validated
                        UUID). Falls back to CACHEKIT_DEPLOYMENT_UUID, then to the protocol literal
                        "default" — the cross-SDK default, so a py/rs/ts client on one master key
                        share ciphertext with no tenant configured at all.
        encryption_fail_closed: Tri-state tamper-failure policy. None (default) defers to
                        CACHEKIT_ENCRYPTION_FAIL_CLOSED (default False = fail open). True raises
                        DecryptionAuthenticationError to the caller on AES-GCM authentication
                        failure or key-fingerprint mismatch instead of silently recomputing.
        refresh_ttl_on_get: Refresh TTL on cache hit
        ttl_refresh_threshold: Refresh when TTL below this fraction
        write_behind: Return a miss once its value is serialized and in L1, and write L2 from a bounded
                     background writer (decorators/write_behind.py). No effect without a backend.
        fast_mode: Disable monitoring for maximum performance
        l1_enabled: Enable L1 in-memory cache. With encryption=True, L1 stores encrypted bytes
                   (decryption at read time only). Both L1+L2 support any combination with encryption
                   for both performance and security.
        backend: Optional backend (BaseBackend implementation). If None, resolved on first
                 call from set_default_backend() or the DI backend provider (env auto-detection).
                 With nothing configured there, a plaintext non-interop function runs L1-only,
                 as config.backend=None does; encrypted and interop functions still resolve one.
                 Held for the wrapper's lifetime, so it must be safe to share across requests.
        circuit_breaker: Enable circuit breaker for fault tolerance. Its settings come from
                        config.circuit_breaker; without config= the breaker runs its defaults.
        backpressure: Enable backpressure control
        max_concurrent_requests: Max concurrent requests (backpressure)
        collect_stats: Enable statistics collection
        enable_structured_logging: Enable structured logging
        interop: interop/v1 cross-SDK operation name. When set, switches this
                function to canonical {namespace}:{operation}:{args_hash} keys
                and plain-MessagePack values shared byte-identically with
                cachekit-rs / cachekit-ts. Requires namespace; mutually
                exclusive with key= and fast_mode. None (default) = auto mode.
        distributed_lock: Take the backend's distributed lock around an async miss (default True). False
                     skips it: concurrent misses on the event loop running the key's call still share it, but other
                     processes, and every caller on another thread's event loop while that call runs, compute
                     the key. Sync functions never take it.

    Security Note:
        When encryption=True and tenant_extractor is provided: a failed extraction is logged
        and the result is not written to the cache. There is no fallback to a shared key.
        tenant_extractor is NOT a tenancy boundary — cache keys carry no tenant component, so
        two tenants calling with identical arguments address the same entry. Give each tenant
        its own namespace or deployment, or make the tenant id a keyword argument of the cached
        function so it is part of the args hash. See docs/features/zero-knowledge-encryption.md.
    """
    circuit_breaker_config: CircuitBreakerConfig | None = None  # None = reliability defaults
    backpressure_limits: dict[str, int | float] = {}  # empty = BackpressureController's queue_size / timeout defaults
    # L1-only (in-process, no backend) is chosen only by config.backend None, below: one switch for every caller.
    _l1_only_mode = False

    # Handle DecoratorConfig object (Task 5: config simplification)
    # If config is provided, override all parameters with config values
    if config is not None:
        # Import here to avoid circular dependency
        from ..config.decorator import UNSET, DecoratorConfig

        if not isinstance(config, DecoratorConfig):
            raise TypeError(f"config must be DecoratorConfig instance, got {type(config)}")

        # Validate config
        config._validate_config()

        # Override all parameters from DecoratorConfig
        ttl = config.ttl if ttl is None else ttl
        stale_ttl = config.stale_ttl if stale_ttl is None else stale_ttl
        namespace = config.namespace if namespace is None else namespace
        serializer = config.serializer
        integrity_checking = config.integrity_checking
        refresh_ttl_on_get = config.refresh_ttl_on_get
        ttl_refresh_threshold = config.ttl_refresh_threshold
        write_behind = config.write_behind
        distributed_lock = config.distributed_lock
        # config.backend None is an explicit L1-only request; UNSET leaves the backend to resolve at first call.
        if backend is None and config.backend is None:
            _l1_only_mode = True
        elif backend is None and config.backend is not UNSET:
            backend = config.backend

        # L1 cache settings
        l1_enabled = config.l1.enabled
        l1_max_size_mb = config.l1.max_size_mb

        # Circuit breaker settings: the nested knobs configure the live (reliability) breaker
        circuit_breaker = config.circuit_breaker.enabled
        circuit_breaker_config = CircuitBreakerConfig(
            failure_threshold=config.circuit_breaker.failure_threshold,
            success_threshold=config.circuit_breaker.success_threshold,
            timeout_seconds=config.circuit_breaker.recovery_timeout,
            half_open_requests=config.circuit_breaker.half_open_requests,
        )

        # Backpressure settings
        backpressure = config.backpressure.enabled
        max_concurrent_requests = config.backpressure.max_concurrent_requests
        backpressure_limits = {"queue_size": config.backpressure.queue_size, "timeout": config.backpressure.timeout}

        # Monitoring settings
        # Either flag off stops the cache-operation Prometheus series: no collector is built (cache_info() still counts)
        collect_stats = config.monitoring.collect_stats and config.monitoring.enable_prometheus_metrics
        enable_structured_logging = config.monitoring.enable_structured_logging

        # Encryption settings
        encryption = config.encryption.enabled
        tenant_extractor = config.encryption.tenant_extractor  # type: ignore[assignment]
        single_tenant_mode = config.encryption.single_tenant_mode
        deployment_uuid = config.encryption.deployment_uuid
        master_key = hide_secret(config.encryption.master_key)
        encryption_fail_closed = config.encryption.fail_closed

        # Custom key function (escape hatch for complex types)
        custom_key_func = config.key

        # Interop mode (config carries it through DecoratorConfig validation)
        interop = config.interop if interop is None else interop
    else:
        custom_key_func = None
        l1_max_size_mb = None

    # Re-scope custom_key_func for closure
    if "custom_key_func" not in dir():
        custom_key_func = None

    # Fast mode: Disable monitoring overhead, keep performance features
    use_circuit_breaker = circuit_breaker and not fast_mode
    use_backpressure = backpressure and not fast_mode
    use_collect_stats = collect_stats and not fast_mode
    use_enable_structured_logging = enable_structured_logging and not fast_mode

    # Initialize handler components
    # Pre-compute function hash at decoration time
    from ..hash_utils import blake3_hash, function_hash

    func_hash = function_hash(f"{func.__module__}.{func.__qualname__}")

    # Rebind a str namespace to its exact str value before any use. A str
    # subclass renders through its own __format__/__eq__/startswith: a (str, Enum) member
    # formats as "NS.USERS" on Python 3.11+ but "users" on 3.10, which split registry ids and
    # key= keys across versions and could slip a crafted value past the "ck" check below.
    # _legacy_namespace keeps the pre-fix f-string rendering for the registry drain below.
    _legacy_namespace: str | None = None
    if isinstance(namespace, str):
        _legacy_namespace = f"{namespace}"
        namespace = str.__str__(namespace)

    # DecoratorConfig checks this too; a direct create_cache_wrapper call does not go through it.
    if not isinstance(distributed_lock, bool):  # pyright: ignore[reportUnnecessaryIsInstance] — runtime kwarg, untyped
        raise ConfigurationError(f"distributed_lock must be a bool, got {type(distributed_lock).__name__}")

    # INTEROP MODE (interop/v1, protocol spec/interop-mode.md): validate loudly at
    # decoration time. These checks also cover direct create_cache_wrapper callers
    # that bypass DecoratorConfig validation. Rebinds interop to the exact str value it
    # checked; namespace is already exact from the block above.
    _interop_sig: inspect.Signature | None = None
    if interop is not None:
        try:
            interop, namespace = validate_interop_config(interop, namespace, has_custom_key=custom_key_func is not None)
        except InteropError as e:
            raise ConfigurationError(str(e)) from e
        if fast_mode:
            raise ConfigurationError(
                "interop mode and fast_mode are mutually exclusive: fast-mode keys are not the canonical interop/v1 key format."
            )
        if _l1_only_mode:
            raise ConfigurationError(
                "interop mode requires a shared backend (backend=None is L1-only, in-process): "
                "L1-only mode stores raw Python objects, so the cross-SDK value contract "
                "(plain MessagePack, closed data model) would silently not be enforced."
            )
        # Backend known at decoration time -> guard now; lazily-resolved backends
        # are re-checked per call (see the wrappers below).
        ensure_interop_backend_compatible(backend)
        _interop_sig = inspect.signature(func)

    # Key registry id: names this function's server-side tracking set on a KeyTrackableBackend.
    # _registry_hash is also the identity every custom key= key starts with (_resolve_cache_key):
    # changing it re-keys every key= entry, and the golden-vector test pins it.
    # 64-bit hash, not func_hash's 32: a registry collision makes one function's invalidation
    # drain another's keys. namespace=None and namespace="default" write different auto-mode
    # keys, so they get different sets (None -> empty segment). The "ck" namespace is reserved:
    # a key written under it could take the ck:reg: shape and overwrite a tracking set.
    if namespace == "ck" or (namespace or "").startswith("ck:"):
        raise ConfigurationError("namespace 'ck' (and 'ck:*') is reserved for cachekit's key registry")
    _registry_hash = blake3_hash(f"{func.__module__}.{func.__qualname__}", digest_size=8)
    _registry_id = f"ck:reg:{namespace if namespace is not None else ''}:{_registry_hash}"
    # Pre-fix releases named the set with the namespace's f-string rendering. Auto-mode keys
    # did not move, so entries tracked under the old name are still served; the no-args drain
    # empties that set too, or they would outlive invalidate_cache().
    # Interop is skipped: 0.20.0 shipped the registry with interop's exact-str rebind, so no
    # release wrote a non-exact interop set. This drains the set name 0.20.x wrote: remove
    # it only in a major release whose notes declare upgrades from 0.20.x unsupported (the
    # rule get_legacy_cache_key follows).
    _legacy_registry_id = (
        f"ck:reg:{_legacy_namespace}:{_registry_hash}"
        if interop is None and _legacy_namespace is not None and _legacy_namespace != namespace
        else None
    )

    # ENCRYPTION + L1-ONLY (protocol spec/intent-presets.md § L1 Posture rule 3:
    # "secure MUST hold only ciphertext" in L1). Encryption is a serializer layer, and the
    # L1-only ObjectCache path below never serializes — so @cache.secure(backend=None)
    # reported encryption.enabled=True while holding plaintext. Refuse at decoration; a
    # "serialized L1 without L2" mode does not exist and a warning would keep the leak.
    # `encryption` is the pre-resolution tri-state: None is not refused here. With a master
    # key present, None is refused by CacheSerializationHandler instead (no stated intent,
    # L1-only included); with no key, it is plaintext, which L1-only stores correctly.
    _encrypting_serializer = _is_encrypting_serializer(serializer)
    if _l1_only_mode and (encryption or _encrypting_serializer):
        raise ConfigurationError(
            "encryption requires a backend: backend=None is L1-only and stores raw Python "
            "objects, which cannot be ciphertext. Drop backend=None (the backend then "
            "resolves from set_default_backend(), else the one CACHEKIT_* selector set: "
            "CACHEKIT_API_KEY, CACHEKIT_REDIS_URL, CACHEKIT_MEMCACHED_SERVERS, "
            "CACHEKIT_FILE_CACHE_DIR, CACHEKIT_GCS_BUCKET or CACHEKIT_S3_BUCKET, else REDIS_URL / "
            "localhost Redis; see "
            "docs/backends/README.md) or pass one explicitly to keep @cache.secure / "
            "encryption=True."
        )

    # ENCRYPTING SERIALIZER, ANY MODE (why: _ENCRYPTING_SERIALIZER_REFUSAL). Placed after the L1-only check, so
    # backend=None keeps that message, and before the handler is built, so it fires ahead of the handler's own
    # errors (no stated intent, serializer refused under encryption, missing key), none of which names this fix. Except with
    # backend=None, the decorator front end (intent.py) refuses a serializer= keyword earlier still; this check
    # covers config= and direct callers.
    if _encrypting_serializer:
        raise ConfigurationError(_ENCRYPTING_SERIALIZER_REFUSAL)

    # Store backend and handler type for consistent access
    # If explicit backend provided, use it; otherwise get from provider on first use
    _backend = backend if backend is not None else None
    _handler_backend = None  # the backend operation_handler's StandardCacheHandler was built for
    # The report this wrapper times its backed-mode L1 hits into, set wherever _backend is: here for an explicit
    # backend, in _install_cache_handler for one a call resolves, and in invalidate_cache/ainvalidate_cache.
    _l1_latency = None if backend is None else _latency_report_of(backend)

    def _install_cache_handler(resolved: BaseBackend) -> None:
        """Install a StandardCacheHandler for the resolved backend, building it only when that backend changed.

        Its other inputs (features.backpressure, ttl_refresh_threshold) are fixed per decorated
        function, so building one per call was throwaway work on every backed call. Keyed on the
        backend's identity, so a backend first resolved by invalidate_cache() still gets its handler.
        """
        nonlocal _handler_backend, _l1_latency
        if _handler_backend is not resolved:
            _l1_latency = _latency_report_of(resolved)
            operation_handler.set_cache_handler(
                StandardCacheHandler(
                    resolved,
                    backpressure_controller=features.backpressure,
                    ttl_refresh_threshold=ttl_refresh_threshold,
                    raise_failures=True,  # a failed read or write reaches _l2_failed
                )
            )
            _handler_backend = resolved

    def _count_l2_failure(error: Exception, cycle: int, *, holds_slot: bool = True) -> None:
        """Report a failed backend read or write to the circuit breaker, for the admission ``cycle``.

        Only what BackendErrorClassifier counts is a failure. Anything else (an oversized value, a
        rejected credential, an exhausted connection pool) says nothing about the backend's health, so
        the call ends with no outcome and its HALF_OPEN probe slot goes to the next one. holds_slot is
        False for a revalidation's write: its call's stale hit was a success, which spent the slot.
        """
        if features.circuit_breaker is None:
            return
        if BackendErrorClassifier.is_circuit_breaker_failure(error):
            features.circuit_breaker.record_failure(error, cycle=cycle)
        elif holds_slot:
            features.release_probe(cycle)

    def _l2_failed(error: Exception, operation: str, cache_key: str, started: float, cycle: int) -> None:
        """One call's failed L2 read or write: the breaker's outcome for it, the metric and the log line.
        The call records nothing else on the breaker afterwards. ``started`` is a perf_counter reading."""
        if isinstance(error, BackendCallError):
            error = error.error
        _count_l2_failure(error, cycle)
        features.handle_cache_error(
            error=error,
            operation=operation,
            cache_key=cache_key or "unknown",
            namespace=namespace or "default",
            duration_ms=(time.perf_counter() - started) * 1000,
            count_toward_breaker=False,  # counted above
            serializer="rust",
        )

    # ---- Backed-mode stale-while-revalidate (spec/saas-api.md#stale-while-revalidate) ----
    # Past-TTL SWR: the backend keeps serving an entry for a stale-grace window past
    # its fresh TTL and labels the read stale; we return the stale value immediately
    # and re-run the wrapped function in the background. Requires an SWR-capable
    # backend (CachekitIO — the server signals freshness on read).
    _max_total_ttl = 7_776_000  # 90-day TTL range, shared with the stale window (spec); the plan maximum may clamp it

    def _l2_freshness_capable() -> bool:
        """Freshness capability of the backend as RESOLVED so far. The read paths
        call this at call time because provider-backed decorators (no backend=
        argument, e.g. @cache.production with CACHEKIT_API_KEY set) resolve
        _backend on first call. Class-level check: an instance-level
        hasattr reads Mock/proxy objects as capable."""
        return _backend is not None and supports_swr(_backend)

    # Decoration-time snapshot for SWR activation (explicit stale_ttl validation,
    # io()'s swr_by_default): a stale window fails at decoration as documented, so
    # provider-backed decorators get the read-side bound but cannot enable SWR.
    _l2_swr_capable_at_decoration = _l2_freshness_capable()
    _stale_ttl: int | None = None
    if stale_ttl is not None:
        # Type-check BEFORE the zero opt-out test: bool is an int subclass and
        # False == 0 == 0.0, so without this ordering True silently means a
        # 1-second window and False/0.0 silently opt out unvalidated.
        if isinstance(stale_ttl, bool) or not isinstance(stale_ttl, int) or stale_ttl < 0:
            raise ConfigurationError(f"stale_ttl must be a non-negative integer, got {stale_ttl!r}")
        if stale_ttl != 0:  # integer 0 = explicit SWR opt-out
            if ttl is None or ttl <= 0:
                raise ConfigurationError("stale_ttl requires a positive ttl (the stale window starts where freshness ends)")
            if ttl + stale_ttl > _max_total_ttl:
                raise ConfigurationError(f"ttl + stale_ttl must not exceed {_max_total_ttl} seconds (90-day TTL range)")
            if not _l2_swr_capable_at_decoration:
                raise ConfigurationError(
                    "stale_ttl requires an SWR-capable backend (CachekitIO) known at decoration time. "
                    "Other backends have no read-side freshness signal — remove stale_ttl, switch to "
                    "@cache.io, or pass backend=CachekitIOBackend() explicitly."
                )
            _stale_ttl = stale_ttl
    elif (
        config is not None
        and getattr(config, "swr_by_default", False)
        and ttl is not None
        and ttl > 0
        and _l2_swr_capable_at_decoration
    ):
        # Preset default (io()): stale window = ttl, capped so the total stays
        # within the 90-day range. stale_ttl=0 opts out explicitly. A ttl at or
        # above the cap leaves no window headroom -> no default (never negative).
        # Derived from the TTL as the wire sends it (whole seconds, ceiled), so a
        # fractional ttl near the cap cannot round the sum past it into a 400.
        _wire_ttl = math.ceil(ttl)
        _default_window = min(_wire_ttl, _max_total_ttl - _wire_ttl)
        _stale_ttl = _default_window if _default_window > 0 else None

    _l2_swr_active = _stale_ttl is not None

    # Initialize key generator (uses Blake2b + pickle)
    key_generator = CacheKeyGenerator()

    def _l2_scope() -> str:
        """Key prefix the resolved backend applies in THIS context ("" when it applies none)."""
        return getattr(_backend, "key_prefix", None) or ""

    # Initialize serialization handler with encryption layer if requested
    # Serializer defines HOW to serialize (default=msgpack), encryption defines WHETHER to encrypt
    serialization_handler = CacheSerializationHandler(
        serializer_name=serializer,
        encryption=encryption,
        tenant_extractor=tenant_extractor,
        single_tenant_mode=single_tenant_mode,
        deployment_uuid=deployment_uuid,
        master_key=master_key,
        enable_integrity_checking=integrity_checking,
        encryption_fail_closed=encryption_fail_closed,
        interop_mode=interop is not None,
        # The AAD binds the resolved backend's prefix with the cache key; read per call, since
        # _backend may resolve lazily and a tenant-scoped prefix follows the calling context.
        backend_key_prefix=_l2_scope,
    )

    # Create cache handler strategy (initialized with actual Redis client when first used)
    cache_handler_strategy = None

    operation_handler = CacheOperationHandler(serialization_handler, key_generator, cache_handler=cache_handler_strategy)

    # Configuration validation (no CacheConfig object needed - using direct variables)
    # Validate encryption configuration if encryption is enabled
    from ..config import validate_encryption_config

    validate_encryption_config(encryption, master_key=master_key)

    # Note: L1 cache + encryption is supported.
    # L1 stores encrypted bytes (not plaintext), decryption happens at read time only:
    # every L1 hit decrypts, and none crosses the network.

    # Initialize feature orchestrator using EXISTING reliability/monitoring modules
    features = FeatureOrchestrator(
        namespace=namespace or "default",
        circuit_breaker_enabled=use_circuit_breaker,
        circuit_breaker_config=circuit_breaker_config,
        backpressure_enabled=use_backpressure,
        backpressure_config={"max_concurrent": max_concurrent_requests, **backpressure_limits} if use_backpressure else None,
        collect_stats=use_collect_stats,
        enable_structured_logging=use_enable_structured_logging,
    )

    # Corrupt/tampered L2 entries are evicted inside get_cached_value(_async); this hook
    # makes both sync and async paths emit the same cache_get_deserialize metric (#159).
    # The entry is a miss, not a backend failure, so it must not count toward the
    # circuit breaker: a refused plaintext entry during a plaintext→encrypted migration,
    # or a handful planted by a backend writer, would otherwise open it and switch off
    # caching for this function.
    def _on_l2_deserialize_error(error: Exception, key: str) -> None:
        features.handle_cache_error(
            error=error,
            operation="cache_get_deserialize",
            cache_key=key,
            namespace=namespace or "default",
            duration_ms=0.0,
            count_toward_breaker=False,
        )

    operation_handler.on_deserialize_error = _on_l2_deserialize_error

    # Initialize L1 cache if enabled. The per-decorator budget (config.l1.max_size_mb)
    # applies only when this namespace's cache is first created — namespaces share one
    # L1Cache, so give functions with distinct budgets distinct namespaces (issue #163).
    _l1_cache = get_l1_cache(namespace or "default", max_size_mb=l1_max_size_mb) if l1_enabled else None
    # Whether an L1 hit may swap its entry for its verified payload (deserialize_l1). Every other handler's
    # hit decodes exactly as before, at no extra cost.
    _l1_keeps_verified = serialization_handler.keeps_verified_in_l1

    # L1-only mode: use ObjectCache for raw Python object storage (no serialization).
    # This preserves types (tuples, sets, frozensets) that MessagePack would degrade.
    # L1CacheConfig is honored here (#207): max_size_mb bounds bytes (best-effort
    # object-graph estimate, not entry count) and swr_enabled/swr_threshold_ratio/swr_retry_interval
    # drive background refresh via get_with_swr.
    from ..config.nested import L1CacheConfig
    from ..config.singleton import get_settings

    _l1_config: L1CacheConfig = config.l1 if config is not None else L1CacheConfig()
    # max_size_mb=None inherits the global CACHEKIT_L1_MAX_SIZE_MB setting (issue #163),
    # mirroring L1CacheManager's resolution for the L2-backed path.
    _l1_budget_mb: int = _l1_config.max_size_mb if _l1_config.max_size_mb is not None else get_settings().l1_max_size_mb

    # Set by _enter_l1_only(), below: backed wrappers keep these.
    _object_cache: ObjectCache | None = None
    # The lock-free hit of an L1-only function on generated keys (see _enter_l1_only), else None: its
    # memo, the bound HitMemo.get the wrappers call first, and the func.__module__ and func.__qualname__
    # objects its keys are built with. _l1_hit is set last.
    _l1_memo: HitMemo | None = None
    _l1_hit: Callable[[tuple[Any, ...], dict[str, Any], object], Any] | None = None
    _l1_memo_names: tuple[Any, Any] = (None, None)
    _l1_swr_active = False
    # SWR needs a TTL: freshness is measured against ttl * swr_threshold_ratio.
    # With ttl=None entries never go stale, so there is nothing to revalidate.
    _l1_swr_wanted = _l1_config.swr_enabled and ttl is not None and ttl > 0

    # ZERO-CONFIG: with no backend stated, a plaintext non-interop decorator that finds nothing configured
    # at its first call (no set_default_backend(), no non-default backend provider, no CACHEKIT_* selector,
    # no REDIS_URL) runs exactly as backend=None does: _settle_zero_config() switches it to L1-only before
    # that call's first lookup. Encryption and interop cannot run L1-only (refused above), so they keep
    # resolving a backend, localhost Redis included. Redis is never dialled for "no config".
    _zero_config_pending = backend is None and not _l1_only_mode and interop is None and not serialization_handler.encryption

    # Background revalidation machinery — mirrors the L1-only SWR shapes below:
    # per-key in-flight dedup + a bounded slot pool so a burst of distinct stale
    # keys can't spawn unbounded work. Cross-client single-flight rides the
    # backend's async lock as a non-blocking lease (contested = serve stale, no
    # wait, no retry — only 200 with a null lock_id is contested; any lock
    # error abandons the attempt). The lease is best-effort per spec.
    _l2_swr_pool = _RefreshPool(_L2_SWR_MAX_CONCURRENT_REFRESHES)  # keyed by cache key: the in-flight dedup
    _l2_swr_lease_seconds = 30.0  # same server-side lease bound as the miss-path lock

    # One background TTL refresh per key at a time: concurrent hits in the refresh window
    # would each send a billable PATCH until one lands. At most _TTL_REFRESH_MAX_CONCURRENT
    # run at once, so a burst over many keys can't pile up tasks against a slow backend;
    # a hit at capacity skips its refresh (a later hit retries). Stopped loops get a weaker,
    # best-effort bound: see _schedule_ttl_refresh. Also holds the task refs.
    _ttl_refresh_tasks: dict[str, tuple[asyncio.Task[None], float]] = {}  # flight key -> (task, admitted at)
    _ttl_refresh_lock = threading.Lock()  # the map is shared by every thread running an event loop
    _ttl_refresh_pid = os.getpid()  # owner process: a forked child starts with an empty map

    async def _refresh_ttl_if_due(backend: Any, cache_key: str, refresh_to: int, remaining: int | None) -> None:
        if remaining is None:
            remaining = await backend.get_ttl(cache_key)
            if not remaining or remaining >= refresh_to * ttl_refresh_threshold:
                return
        await backend.refresh_ttl(cache_key, refresh_to)

    def _schedule_ttl_refresh(backend: Any, cache_key: str, refresh_to: int, remaining: int | None) -> None:
        """Run _refresh_ttl_if_due as a background task, unless one for this key is running or the pool is full.

        The in-flight identity carries the backend's key_prefix, so a tenant-scoped backend
        refreshes each tenant's entry. The guarantee has two tiers.

        Hard, on running event loops: per decorated function, at most _TTL_REFRESH_MAX_CONCURRENT
        refreshes, and one per flight key, are admitted at once, counted across every thread's
        loop under the lock. A done task is pruned before counting.

        Best-effort, on stopped loops: a loop left stopped (run_until_complete, never closed)
        cannot advance its task, so the task keeps its slot and key for
        _TTL_REFRESH_STOPPED_LOOP_HOLD_SECONDS from admission, then is released and cancelled on
        its own loop; should that loop run again, the task stops at its next await. A PATCH it
        already sent is not recalled, so the bound on PATCHes still at the server assumes each is
        answered within the hold. If the server holds one longer, that key can get one more PATCH
        per expired hold, and the function at most one cap's worth per hold.
        """
        nonlocal _ttl_refresh_tasks, _ttl_refresh_lock, _ttl_refresh_pid
        if _ttl_refresh_pid != os.getpid():
            # Forked child: the parent's tasks never finish here, and its lock may be held.
            _ttl_refresh_tasks, _ttl_refresh_lock, _ttl_refresh_pid = {}, threading.Lock(), os.getpid()
        flight_key = f"{getattr(backend, 'key_prefix', '')}{cache_key}"
        now = time.monotonic()
        with _ttl_refresh_lock:
            for key, (t, admitted) in list(_ttl_refresh_tasks.items()):
                if t.done():
                    del _ttl_refresh_tasks[key]
                elif not t.get_loop().is_running() and now - admitted >= _TTL_REFRESH_STOPPED_LOOP_HOLD_SECONDS:
                    del _ttl_refresh_tasks[key]
                    # Its slot is free for reuse now, so the task must not run on if its loop resumes.
                    with contextlib.suppress(RuntimeError):  # a closed loop never runs it again
                        t.get_loop().call_soon_threadsafe(t.cancel)
            if flight_key in _ttl_refresh_tasks or len(_ttl_refresh_tasks) >= _TTL_REFRESH_MAX_CONCURRENT:
                return
            task = asyncio.get_running_loop().create_task(_refresh_ttl_if_due(backend, cache_key, refresh_to, remaining))
            _ttl_refresh_tasks[flight_key] = (task, now)
        tasks, lock = _ttl_refresh_tasks, _ttl_refresh_lock

        def _done(t: asyncio.Task[None]) -> None:
            with lock:
                if tasks.get(flight_key, (None, 0.0))[0] is t:
                    del tasks[flight_key]
            _ttl_refresh_done_callback(t, cache_key)

        task.add_done_callback(_done)

    # Backed mode's invalidation epochs (ScopedEpochStripes); an L1-only function's ObjectCache keeps its
    # own. Every move of the epochs, the first step of every invalidation (_delete_then_forget), stamps its
    # keys' stripes, or every stripe for the whole function, and the same keys' stripes in the calling L2
    # scope (_l2_scope), or that scope's stripe. A fill reads _stripes.seq before its first source read,
    # the L2 read or the function, and skips each write it makes once a stripe it reads was stamped since:
    # the L2 write if a stamp in its own scope came before the write was sent (checked after the value is
    # serialized; a streamed value serializes inside its stream, so it is checked before the stream
    # starts), the L1 put if any stamp on its key's stripe came before the put. The L2 gate is scoped
    # because L2 is per tenant: another tenant's invalidation deletes none of this one's entries, so it
    # skips this one's L2 write only when the two share a stripe. L1 is not per tenant, so its gate is
    # function-wide. An invalidation moves the epochs again between its L2 deletes and its L1 ones: a read
    # that starts between the first move and the L2 delete can fetch the old entry, and the second move
    # skips its backfill, or the L1 delete after it removes the copy. A counter per key, or per tenant,
    # would outlive its key or tenant; one per function would make every single-key invalidation skip the
    # L2 write of every overlapping fill, which every process then misses. All three arrays are fixed size.
    _stripes = ScopedEpochStripes(_l2_scope)
    _epoch_locks: dict[int, threading.Lock] = {}  # one per process: see invalidation._pid_lock
    # The L2 checks read the stripes without the lock, so one racing a move can miss it and let the
    # write through: that write is one already in flight (see "Writes in flight"). _put_l1 checks under it.
    _moved_in_scope = _stripes.moved_in_scope

    def _move_epochs(cache_keys: list[str] | None) -> None:
        """Stamp these keys' stripes, or every stripe for None, in the calling context's L2 scope
        (_l2_scope): call it only in the context of the invalidation's own L2 deletes. A backed
        function's only: an L1-only one's ObjectCache stamps its own, in its delete and clear."""
        if _object_cache is not None:
            return
        with invalidation._pid_lock(_epoch_locks):
            _stripes.stamp(cache_keys)

    def _put_l1(
        cache_key: str,
        serialized_data: Any,
        l1_ttl: int | None,
        *,
        twin: str | None,
        epoch: int,
        expires_at: float | None = None,
    ) -> None:
        """The only L1 write in this wrapper: put the serialized bytes (str payloads encoded),
        then record the key, and its pre-0.20.0 twin if it has one (_twin_key), in _cached_keys.

        epoch is the _stripes.seq the fill read before its first source read. The put is skipped if a
        move has stamped the key's stripe since. When there is a put, the check, the put and the record
        run under the lock the move takes, and each move comes before the invalidation reads
        _cached_keys or deletes from L1, so that invalidation removes any entry put before it.

        Recording after the put makes "in L1 => in _cached_keys" hold by construction, so a
        whole-function invalidation that trims _cached_keys before evicting L1 cannot miss an
        entry. The key is recorded even when there is nothing to put (L1 disabled, a streamed
        value, a put the epoch skipped): _cached_keys also drives the L2 deletes of process-local
        invalidation, and the L2 write may have landed.

        The twin is recorded in the same _record step: recorded separately, a trim could keep a
        rewritten key and drop its twin, which a later no-args invalidation would then miss.
        """
        if _l1_cache and serialized_data:
            _b = serialized_data.encode("utf-8") if isinstance(serialized_data, str) else serialized_data
            with invalidation._pid_lock(_epoch_locks):
                if not _stripes.moved_since(cache_key, epoch):
                    _l1_cache.put(cache_key, _b, redis_ttl=l1_ttl, expires_at=expires_at)
                _record(cache_key, twin)
        else:
            _record(cache_key, twin)  # no lock: a record alone races nothing the move orders

    def _put_l1_written(cache_key: str, serialized_data: Any, l1_until: float | None, *, twin: str | None, epoch: int) -> None:
        """The writer's own L1 copy of a value it stored (API-103): served until l1_until, the instant its
        write's 2xx bounds it to (``cache_handler._written_copy_expiry``).

        l1_until is timed from the 2xx's receipt, not from this put, so a stall between the two (the hop
        back to the event loop) shortens the copy instead of restarting its bound. None (the backend
        reports no freshness, or the write failed) keeps the stated ttl from the put.
        """
        if l1_until is None:
            _put_l1(cache_key, serialized_data, ttl, twin=twin, epoch=epoch)
        else:
            _put_l1(cache_key, serialized_data, None, twin=twin, epoch=epoch, expires_at=l1_until)

    def _record(cache_key: str, twin: str | None) -> None:
        """Record ``cache_key`` and its ``twin`` (if any) in _cached_keys under the current L2 scope,
        in one step.

        Every open _watch_records() set is told about them BEFORE they are recorded, so a
        concurrent whole-function invalidation cannot drop a record it was not told about.
        Fixed arity and a tuple, not *args and a comprehension: this runs on every L2 hit and miss.
        """
        scope = _l2_scope()
        entries = ((scope, cache_key),) if twin is None else ((scope, cache_key), (scope, twin))
        if _drain_watches:
            for watch in _drain_watches.copy().values():
                watch.update(entries)
        _cached_keys.update(entries)

    def _is_trackable() -> bool:
        """Whether the backend as RESOLVED so far keeps a server-side key registry.

        Asked at call time: provider-backed decorators resolve _backend at first call, and a
        fresh process whose first act is invalidate_cache() must still drain the registry.
        """
        return _backend is not None and supports_key_tracking(_backend)

    def _track_and_record(cache_key: str) -> None:
        """Record a SUCCESSFUL L2 write in the backend's key registry. Never raises.

        Call only after the L2 write returned success, and never inline on an event loop
        (async callers use asyncio.to_thread). A key whose tracking fails stays in
        _cached_keys, and this process's next drain by the same tenant deletes it from there.
        Other processes' drains cannot see it, so the failure is a WARNING — throttled to one per
        _WARN_INTERVAL_SECONDS, carrying the count of failures since the last one.
        """
        if not _is_trackable():
            return
        try:
            _backend.track_key(_registry_id, cache_key)  # type: ignore[union-attr]
        except Exception as e:
            _warn_track_failure(cache_key, e)

    def _warn_track_failure(cache_key: str, e: Exception) -> None:
        """Report a failed key-registry write: _track_and_record's, or one fused with the L2 write (set_tracked)."""
        failures = _track_warn.claim()
        if not failures:
            _logger.debug("Key tracking failed for %s: %s", redact_cache_key(cache_key), redact_error_for_log(e))
            return
        _logger.warning(
            "Key tracking failed in registry %s (failures since the last warning: %d); other processes' "
            "drains miss those keys until their TTL. Latest key %s: %s",
            redact_cache_key(_registry_id),
            failures,
            redact_cache_key(cache_key),
            redact_error_for_log(e),
        )

    async def _track_and_record_async(cache_key: str) -> None:
        """_track_and_record off the event loop, skipping the thread hop when nothing tracks."""
        if _is_trackable():
            await asyncio.to_thread(_track_and_record, cache_key)

    async def _set_l2_async(cache_key: str, serialized_data: bytes) -> tuple[bool, bool, float | None, Exception | None]:
        """An async L2 write: (stored, tracked, l1_until, error), as cache_handler._set_l2. Where the handler
        can (set_tracked_async), the key-registry write rides in the same round trip and thread hop, and
        tracked is True; otherwise the caller tracks a stored key itself (_track_and_record_async). l1_until
        bounds the writer's L1 copy (cache_handler._written_copy_expiry), None where the backend reports no
        freshness."""
        handler = operation_handler.cache_handler
        # Asked first: a backend without a registry never pays for the probe. Custom strategies predate set_tracked_async.
        set_tracked_async = getattr(handler, "set_tracked_async", None) if _is_trackable() else None
        if set_tracked_async is not None:
            try:
                stored = await set_tracked_async(cache_key, serialized_data, ttl, _registry_id, _warn_track_failure)
            except BackendCallError as exc:
                return False, True, None, exc.error
            if stored is not None:
                return stored, True, None, None
        reachable = getattr(handler, "_write_deadlines_reachable", None)  # the async path is not gated: one branch
        seen: list[tuple[float, float]] | None = (
            [] if (write_deadlines_reachable(handler) if reachable is None else reachable) else None
        )
        # Around the handler's own set_async. to_thread copies the context.
        token = None if seen is None else _WRITE_DEADLINES.set(seen)
        error: Exception | None = None
        try:
            stored = await handler.set_async(cache_key, serialized_data, ttl=ttl, stale_ttl=_stale_ttl)  # type: ignore[union-attr]
        except BackendCallError as exc:
            stored, error = False, exc.error
        finally:
            if token is not None:
                _WRITE_DEADLINES.reset(token)
        if seen is None:
            return stored, False, None, error
        return stored, False, _written_copy_expiry(getattr(handler, "backend", None), seen, stored, ttl), error

    def _l1_backfill_ttl(fresh_for: int | None) -> Any:
        """L1 TTL for a backfill from an L2 read, bounded by the server's remaining
        freshness (spec/saas-api.md#remaining-freshness).

        Unbounded, a read near the end of the server's freshness window restarts
        the clock and serves from L1 as fresh past the server's fresh_until.
        fresh_for=None (pre-signal server / no expiry / non-SWR backend) keeps
        legacy behavior; fresh_for=0 makes L1Cache.put skip the entry entirely
        (effective expiry <= now — nothing fresh remains to record).

        The signal may only ever SHORTEN the L1 lifetime: with ttl=None the
        legacy baseline is L1Cache's own default (DEFAULT_L1_TTL_SECONDS), so a
        long server remainder is clamped to it — returning raw fresh_for would
        EXTEND local service up to Fresh-For's 30-day cap and turn the bound into the
        very freshness-extension it exists to prevent (CWE-613: server-side
        DELETE-as-revocation relies on the ≤300s ageout).
        """
        if fresh_for is None:
            return ttl
        return min(DEFAULT_L1_TTL_SECONDS, fresh_for) if ttl is None else min(ttl, fresh_for)

    async def _l2_double_check(
        cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> tuple[CacheHit | None, bool, int | None]:
        """Post-lock L2 double-check read, freshness-aware on a capable backend:
        a hit found after a lock wait gets the same stale-exclusion
        and remaining-freshness bound on its L1 BACKFILL as the primary hit path
        (the entry another client just wrote is usually full-window fresh, but
        an L2 read error on the primary path can land here with the OLD entry
        still live and late in its window). Deliberate asymmetry: a stale hit
        here is served WITHOUT scheduling a revalidation — spec-permitted
        (subsequent stale reads MAY re-trigger), and this path is already a
        double-fault rarity. Returns (cached_result, is_stale, fresh_for);
        miss = (None, False, None), same contract as get_cached_value_async; a failed
        read raises BackendCallError.
        """
        if _l2_freshness_capable():
            hit = await operation_handler.get_cached_value_with_freshness_async(cache_key, args, kwargs)
            return hit if hit is not None else (None, False, None)
        return await operation_handler.get_cached_value_async(cache_key, args=args, kwargs=kwargs), False, None

    def _l1_backfill_from_l2(
        cache_key: str, cached_data: Any, is_stale: bool, fresh_for: int | None, *, twin: str | None, epoch: int
    ) -> None:
        """Backfill L1 from an L2 hit's raw envelope, holding both freshness
        invariants at every call site in lockstep: a stale-labelled hit is never
        recorded (spec: local caches MUST NOT record stale as fresh), and a
        fresh hit's local lifetime is bounded by _l1_backfill_ttl. epoch: see
        _put_l1, read before the L2 read.

        Best-effort: the hit is already decoded, so the one refusal L1Cache.put
        documents — TypeError on a non-bytes envelope from an out-of-contract
        backend — is logged and skipped; every caller sits inside an `except
        Exception` that would otherwise demote the served hit into a recompute on
        each call. Anything else is an L1 bug and propagates.

        A hit that is not backfilled still records its key and twin, in one step as _put_l1
        does: no registry holds a twin, and on a backend without one the key's writer recorded
        the key only in its own process, so a no-args invalidation here reaches them only
        through this record.
        """
        if not (_l1_cache and cache_key and cached_data and not is_stale):
            _record(cache_key, twin)
            return
        try:
            _put_l1(cache_key, cached_data, _l1_backfill_ttl(fresh_for), twin=twin, epoch=epoch)
        except TypeError as exc:
            _record(cache_key, twin)
            logger().warning(f"L1 backfill skipped for {redact_cache_key(cache_key)}: {redact_error_for_log(exc)}")

    def _record_l2_hit_async(size_bytes: int, get_duration_ms: float, cycle: int) -> None:
        """Record the telemetry for an async L2 hit — the uncontended read and
        both post-lock double-check hits share this so a
        thundering-herd hit is never invisible to cache_operations_total /
        cache_info() just because it arrived via the lock's double-check.

        cycle is what features.admit() returned for the call, so a probe of an
        ended HALF_OPEN cycle counts toward no later one.

        size_bytes is the length CacheHit already measured, not a
        recompute from the envelope. CacheHit.size_bytes is set on every hit
        including the mmap fast path, where envelope is None and there are no
        bytes to measure -- so this label never depends on holding the bytes.

        Best-effort, for the same reason _l1_backfill_from_l2 is:
        every call site sits inside an `except Exception` that falls through to
        a recompute, so a throwing metrics collector would silently turn a hit
        already in hand into a full recompute — under exactly the stampede the
        lock exists to absorb. Telemetry never costs a served hit.

        The two clauses are deliberately split rather than narrowed to the
        collector's own error types. Narrowing does NOT fail fast here: an
        unexpected raise would land in the caller's `except Exception`, which
        logs at DEBUG under "Double-check cache failed after lock acquisition"
        and recomputes — quieter than this, misattributed, and a recompute per
        contended hit. So the unexpected case is caught too, and made loud
        instead: ERROR with the exception type named, which is the signal a
        narrow clause was meant to produce.
        """
        try:
            # Local stat first, external collector second: this is pure arithmetic
            # under a lock and cannot realistically refuse, whereas the collector can
            # — and once the hit is served anyway, a collector refusal must not leave
            # cache_info() omitting a hit the caller was handed. Losing the counter to
            # someone else's registry error is the same invisibility this helper exists
            # to remove.
            _stats.record_l2_hit(get_duration_ms)
            features.record_success(cycle)
            if features.collect_stats:
                features.record_cache_operation(
                    operation="get",
                    namespace=namespace or "default",
                    serializer="rust",
                    success=True,
                    duration_ms=get_duration_ms,
                    size_bytes=size_bytes,
                )
        except (ValueError, TypeError) as exc:
            # The collector's documented refusals: duplicated timeseries, a label set
            # that disagrees with the registered metric, a non-numeric observation.
            logger().warning(f"L2 hit telemetry skipped: {redact_error_for_log(exc)}")
        except Exception as exc:
            # Not a collector refusal — a bug in the telemetry stack. Still must not
            # cost the served hit, so surface it at ERROR with its type rather than
            # letting the caller demote this hit into a recompute.
            logger().error(f"L2 hit telemetry failed unexpectedly ({type(exc).__name__}): {redact_error_for_log(exc)}")

    def _warn_refresh(throttle: _WarnThrottle, event: str, cache_key: str, exc: BaseException, reason: str = "") -> None:
        """Log a background refresh that failed or never ran: a throttled WARNING, DEBUG between.

        The caller was already served the cached value and must never see the failure (spec:
        revalidation failure must never surface to callers), so this line is the only signal.
        The function is named by its digest, like the key: a dynamically created function's
        __qualname__ can carry caller data (CWE-532).
        """
        failures = throttle.claim()
        if not failures:
            _logger.debug("%s for %s%s: %s", event, redact_cache_key(cache_key), reason, redact_error_for_log(exc))
            return
        _logger.warning(
            "%s in function %s (%d since the last warning)%s; callers keep the cached value until it expires. Latest key %s: %s",
            event,
            redact_cache_key(function_identifier),
            failures,
            reason,
            redact_cache_key(cache_key),
            redact_error_for_log(exc),
        )

    async def _l2_swr_recompute_store_async(
        slot: object, cache_key: str, call_args: tuple[Any, ...], call_kwargs: dict[str, Any], cycle: int
    ) -> None:
        epoch = _stripes.seq  # before the function reads its source, as a miss reads it
        result = await func(*call_args, **call_kwargs)
        if not _l2_swr_pool.holds(slot):
            # Pruned while its loop was stopped, and func swallowed the cancellation: a newer
            # revalidation may already have stored a later value. Past this check only cachekit
            # code runs, which lets a later prune's cancellation through; a write it has already
            # sent when its loop stops is not recalled.
            return
        serialized_data = operation_handler.serialization_handler.serialize_data(
            result, call_args, call_kwargs, cache_key=cache_key
        )
        if _moved_in_scope(cache_key, epoch):
            return  # invalidated while it ran: the result may predate it, so neither write runs
        stored, tracked, l1_until, error = await _set_l2_async(cache_key, serialized_data)
        if error is not None:
            _count_l2_failure(error, cycle, holds_slot=False)
        # Refresh L1 with the new fresh bytes (mirrors the miss-path store), bounded by the write (API-103).
        _put_l1_written(cache_key, serialized_data, l1_until, twin=_twin_key(call_args, call_kwargs), epoch=epoch)
        if stored and not tracked:
            await _track_and_record_async(cache_key)

    async def _l2_swr_revalidate_async(
        slot: object, cache_key: str, call_args: tuple[Any, ...], call_kwargs: dict[str, Any], cycle: int
    ) -> None:
        """Background revalidation for async functions. Failures never reach the caller, only
        the log (_warn_refresh): the caller already got the stale value; the entry hard-expires
        at evict_at and the next request takes the ordinary synchronous miss path (spec
        degradation). Holds the slot, which also holds the key, until it ends."""
        try:
            if supports_locking(_backend):
                async with _backend.acquire_lock(cache_key, timeout=_l2_swr_lease_seconds, blocking_timeout=None) as got_lease:
                    if not got_lease:
                        return  # another client is revalidating — stale already served
                    await _l2_swr_recompute_store_async(slot, cache_key, call_args, call_kwargs, cycle)
            else:
                await _l2_swr_recompute_store_async(slot, cache_key, call_args, call_kwargs, cycle)
        except Exception as exc:  # noqa: BLE001 — spec: revalidation failure must never surface to callers
            _warn_refresh(_refresh_failed_warn, "SWR revalidation failed", cache_key, exc)
        finally:
            _l2_swr_pool.release(slot)

    def _l2_swr_revalidate_sync(
        slot: object, cache_key: str, call_args: tuple[Any, ...], call_kwargs: dict[str, Any], cycle: int
    ) -> None:
        """Background revalidation for sync functions (daemon thread).

        Per-process single-flight only — the distributed lease API is
        async-only; the lease is a spec SHOULD and duplicate revalidation is benign
        (last-write-wins between fresh values). Add a sync lease if cross-client
        duplicate recomputes ever measurably matter.
        """
        try:
            epoch = _stripes.seq  # as in _l2_swr_recompute_store_async
            result = func(*call_args, **call_kwargs)
            serialized_data = operation_handler.serialization_handler.serialize_data(
                result, call_args, call_kwargs, cache_key=cache_key
            )
            if _moved_in_scope(cache_key, epoch):
                return  # invalidated while it ran: neither write runs
            # No registry_id: the key is tracked below, as before.
            handler = operation_handler.cache_handler
            stored, _, l1_until, error = _set_l2(handler, cache_key, serialized_data, ttl, _stale_ttl, None, _warn_track_failure)
            if error is not None:
                _count_l2_failure(error, cycle, holds_slot=False)
            _put_l1_written(cache_key, serialized_data, l1_until, twin=_twin_key(call_args, call_kwargs), epoch=epoch)
            if stored:
                _track_and_record(cache_key)
        except Exception as exc:  # noqa: BLE001 — spec: revalidation failure must never surface to callers
            _warn_refresh(_refresh_failed_warn, "SWR revalidation failed", cache_key, exc)
        finally:
            _l2_swr_pool.release(slot)

    def _l2_swr_schedule(
        cache_key: str, call_args: tuple[Any, ...], call_kwargs: dict[str, Any], *, is_async: bool, cycle: int
    ) -> None:
        """Kick off background revalidation for a stale hit (at most one per key).

        cycle is what features.admit() returned for the call that read the stale value. That call has
        recorded its own success; a backend write that fails in the revalidation counts under it too.

        Arguments are deep-copied before scheduling (same contract as the L1-only
        SWR path): the cache key was computed from the arguments at call time, and
        the refresh runs later — it must not see mutations the caller makes after
        receiving the stale value, or it would store the new state under the old
        key. Not-copyable arguments skip the refresh (stale keeps being served; a
        later hit retries). Any scheduling failure releases the slot so the key
        never becomes permanently unrevalidatable.
        """
        slot = _l2_swr_pool.acquire(cache_key)
        if slot is None:
            return
        try:
            call_args, call_kwargs = copy.deepcopy((call_args, call_kwargs))
        except Exception as exc:
            _l2_swr_pool.release(slot)
            _warn_refresh(_refresh_skipped_warn, "SWR revalidation skipped", cache_key, exc, _NOT_DEEP_COPYABLE)
            return
        try:
            if is_async:
                task = asyncio.create_task(_l2_swr_revalidate_async(slot, cache_key, call_args, call_kwargs, cycle))
                _l2_swr_pool.bind(slot, task)
            else:
                # Snapshot the caller's context (captured in-request, where e.g. a
                # ContextVarExtractor's tenant var is set) so the daemon thread sees
                # the same contextvars the async path inherits via create_task —
                # without this, encryption tenant extraction fails off-request and
                # the refresh silently no-ops.
                ctx = contextvars.copy_context()
                threading.Thread(
                    target=ctx.run,
                    args=(_l2_swr_revalidate_sync, slot, cache_key, call_args, call_kwargs, cycle),
                    daemon=True,
                    name="cachekit-swr-revalidate",  # no key material (CWE-532)
                ).start()
        except Exception as exc:  # e.g. Thread.start() RuntimeError under resource pressure
            _l2_swr_pool.release(slot)
            _warn_refresh(_refresh_unstarted_warn, "SWR revalidation could not be scheduled", cache_key, exc)

    # Create per-function statistics tracker with lazy session ID generation
    # Session ID format: "{process_uuid}:{module}.{function_name}"
    # Generated lazily on first use or regenerated after cache_clear()
    function_identifier = f"{func.__module__}.{func.__qualname__}"

    # Detect whether the wrapped function accepts parameters.
    # Used to distinguish "invalidate the zero-arg entry" from "invalidate ALL entries".
    _func_has_params = bool(inspect.signature(func).parameters)

    def _interop_cache_key(call_args: tuple[Any, ...], call_kwargs: dict[str, Any]) -> str:
        """Interop/v1 key for this call: {namespace}:{operation}:{args_hash}.

        Raises InteropError on out-of-model arguments — interop keygen never
        degrades to uncached execution (the cross-SDK contract requires loud
        rejection; a value that hashes here and errors on another SDK is a
        silent-consistency bug).
        """
        assert _interop_sig is not None and interop is not None and namespace is not None  # noqa: S101
        flat = bind_flat_args(_interop_sig, call_args, call_kwargs)
        return generate_interop_key(namespace, interop, flat)

    def _uncached_result(result: _T) -> _T:
        """Return ``result`` from a degraded, uncached call, refusing what interop would refuse to store.

        A call whose backend cannot be created, or that the breaker rejects before one was, never
        reaches the store path, where interop raises InteropError on an out-of-model value.
        Without this, that value contract would depend on breaker state. Any other encode failure
        degrades here as it does on the store path, where it never reaches the caller.
        """
        if interop is None:
            return result
        try:
            encode_interop_value(result)
        except InteropError:
            raise
        except Exception as e:
            logger().debug(f"interop value check skipped on an uncached call: {redact_error_for_log(e)}")
        return result

    # The generated key is the only one carrying a serializer code, so it alone has a
    # pre-0.20.0 twin. One flag, read by both functions below, so the twin can never be
    # computed for a key the write path did not generate.
    _generated_key_mode = interop is None and custom_key_func is None and not fast_mode

    def _resolve_cache_key(call_args: tuple[Any, ...], call_kwargs: dict[str, Any]) -> str:
        """Single key derivation shared by the read/write and invalidate paths."""
        # Standard key generation with type-aware handling
        if _generated_key_mode:
            return operation_handler.get_cache_key(func, call_args, call_kwargs, namespace, integrity_checking)
        # Interop: decoration rejects it together with key= or fast_mode, so it never
        # competes with the branches below
        if interop is not None:
            return _interop_cache_key(call_args, call_kwargs)
        # Custom key function (escape hatch for complex types)
        if custom_key_func is not None:
            custom_key = custom_key_func(*call_args, **call_kwargs)
            if not isinstance(custom_key, str):
                raise TypeError(f"key function must return str, got {type(custom_key).__name__}")
            # The function's 16-hex identity goes first, at a fixed width no namespace or key can shift, so
            # two functions whose key functions return the same string never share an entry. First also keeps
            # every key apart from the pre-fix "{namespace}:{key}" keys an earlier release writes, which start
            # with a configured namespace: a crafted argument cannot plant one (unless a plain RedisBackend
            # sharing the database uses namespace t or t:*, which can spell a tenant-scoped key). Generated
            # keys start ns: or func:, so this key never equals one. CachekitIO files it in its default namespace.
            return f"{_registry_hash}-{namespace or 'default'}:{custom_key}"
        # fast_mode: the only mode _generated_key_mode leaves once interop and key= are out.
        # Minimal key construction for fast_mode
        from ..hash_utils import cache_key_hash

        return (namespace or "default") + ":" + func_hash + ":" + cache_key_hash(str(call_args) + str(call_kwargs))

    def _resolve_invalidation_keys(call_args: tuple[Any, ...], call_kwargs: dict[str, Any]) -> list[str]:
        """The key _resolve_cache_key derives, plus its pre-0.20.0 twin on the generated-key path."""
        cache_key = _resolve_cache_key(call_args, call_kwargs)
        if not _generated_key_mode:
            return [cache_key]
        legacy_key = operation_handler.get_legacy_cache_key(func, call_args, call_kwargs, namespace, integrity_checking)
        return [cache_key] if legacy_key == cache_key else [cache_key, legacy_key]

    # Track the cache keys this process wrote or read for this function (for no-args
    # invalidation). Key normalization (hashing of long keys) makes prefix matching
    # unreliable, so actual keys are tracked. Keys written only by other processes are not in
    # this set; on a KeyTrackableBackend the calling tenant's server-side registry reaches
    # them (_drain_all).
    # The set is not bounded: an entry is dropped only by invalidation, never on TTL expiry.
    # Each entry is (L2 key prefix, cache key): a tenant-scoped backend holds one L2 entry
    # per tenant under the same cache key, and an invalidation may delete — and stop
    # tracking — only the calling tenant's.
    _cached_keys: set[tuple[str, str]] = set()

    def _foreign_l1_entry(error: SerializationError) -> bool:
        """Whether an L1 decrypt failure is a keying collision rather than tamper evidence.

        L1 is keyed by the bare cache key, and it holds only this process's own authenticated
        writes and backfills. So the envelope it returns can be another tenant's: one encrypted
        for another tenant, or, behind a key-prefixing backend, one whose AAD binds another
        prefix (a tenant-scoped backend binds each tenant's ``t:{tenant}:``). Either is an L1
        miss, with no auth_tamper and no raise; L2, which may hold this caller's own entry,
        applies the policy.
        """
        return isinstance(error, TenantMismatchError) or (isinstance(error, DecryptionAuthenticationError) and bool(_l2_scope()))

    def _evict(key: str | None) -> None:
        """Another process's invalidation, from the listener thread: evict ``key``, or every key
        this wrapper recorded (``None``), from L1.

        Never trims _cached_keys. The event is tenant-blind and can race a re-record of the same key
        (see _watch_records), so a trim could drop this process's only record of a live L2 entry;
        a record left behind costs one redundant delete later.
        """
        if _l1_cache is None:  # never registered without one
            return
        # Queued write-behind writes of the key (tenant-blind, as the event is) would land after the
        # other process's delete. Not waited out: this is the listener thread, and a send in progress
        # races that delete as a synchronous write would.
        if key is None:
            _cancel_deferred(lambda _entry: True, whole_function=True, wait=False)
        else:
            _cancel_deferred(lambda entry: entry[1] == key, whole_function=False, wait=False)
        if key is not None:
            _l1_cache.invalidate(key)
        else:
            _l1_cache.invalidate_many({cached for _, cached in set(_cached_keys)})
        _forget_flights(None if key is None else [key])  # after the eviction: see invalidate_cache

    # Whether a generated key differs from its pre-0.20.0 twin: only when the serializer code is
    # not the default's. Fixed at decoration, so the default serializer pays nothing per call.
    _records_twin = _generated_key_mode and key_generator.serializer_code(
        serialization_handler.serializer_key_name
    ) != key_generator.serializer_code("default")

    # Shared stats tracker from the process-global registry (session ID lazy-initialized
    # on first use). Re-decoration reuses the same counters — see _get_function_stats.
    _stats = _get_function_stats(function_identifier, l1_enabled)

    def _enter_l1_only() -> None:
        """Set every piece of state L1-only mode derives, in one place: for backend=None at decoration,
        and for a zero-config candidate at its first call (_settle_zero_config)."""
        nonlocal _l1_only_mode, _object_cache, _l1_swr_active, _records_twin, _l1_memo, _l1_hit, _l1_memo_names
        # On generated keys the hit is one call into the extension (HitMemo.get), which reads the memo
        # the cache keeps in step under its lock. The memo holds its callers' arguments in memory, so
        # it is kept only in L1-only mode, where every invalidation runs in this process and drops what
        # it erases. A backed function builds its key on every call: other processes invalidate its L1
        # (_evict), with L1 off nothing else in the process holds a call's data, and an encrypting
        # function must not keep plaintext arguments. Its hit also costs far more than its key.
        # The memo answers only while func.__module__ and func.__qualname__ are the objects read here:
        # the key generator reads them on every call, so renaming the function re-keys it as before.
        # Exact str names only: the key generator formats them, and only an immutable name formats
        # the same way every time it is the same object. __module__ can be any object.
        names = func.__module__, func.__qualname__
        memo = (
            HitMemo(func, _stats.l1_hit_counter, *names)
            if l1_enabled and _generated_key_mode and type(names[0]) is str and type(names[1]) is str
            else None
        )
        # l1_enabled already merges the decorator param with config.l1.enabled (see config handling
        # above): with it False there is no cache at all and the wrappers call the function directly.
        _object_cache = (
            ObjectCache(
                max_entries=None,
                max_size_bytes=_l1_budget_mb * 1024 * 1024,
                swr_threshold_ratio=_l1_config.swr_threshold_ratio,
                swr_retry_interval=_l1_config.swr_retry_interval,
                memo=memo,
                swr=_l1_swr_wanted,  # reads go through get_with_swr exactly when _l1_swr_active
            )
            if l1_enabled
            else None
        )
        _l1_swr_active = _object_cache is not None and _l1_swr_wanted
        _records_twin = False  # L1-only writes no L2 entry, so it has no twin to record
        _l1_only_mode = True
        _l1_memo, _l1_memo_names = memo, names
        _l1_hit = None if memo is None else memo.get

    if _l1_only_mode:
        _enter_l1_only()

    def _twin_key(call_args: tuple[Any, ...], call_kwargs: dict[str, Any]) -> str | None:
        """The call's pre-0.20.0 twin key for the write or L2 hit to record, or None when it has none.

        Recorded, a twin is deleted by a no-args invalidation on either path, counted when its
        delete fails and kept for retry, like any recorded key.
        """
        if not _records_twin:
            return None
        return operation_handler.get_legacy_cache_key(func, call_args, call_kwargs, namespace, integrity_checking)

    # One set per open _watch_records(), keyed by (pid, token): _record adds every entry it
    # records to each, so a whole-function invalidation spares entries re-recorded meanwhile.
    _drain_watches: dict[tuple[int, object], set[tuple[str, str]]] = {}
    # Background-failure WARNING throttles, one per kind, so a frequent kind never hides a rarer one.
    _track_warn = _WarnThrottle()  # key tracking failed
    _refresh_failed_warn = _WarnThrottle()  # a background refresh raised
    _refresh_skipped_warn = _WarnThrottle()  # arguments not deep-copyable: refresh-ahead cannot run
    _refresh_unstarted_warn = _WarnThrottle()  # the refresh thread or task could not be started
    _deferred_write_warn = _WarnThrottle()  # a write-behind L2 write failed

    def _warn_deferred_write(cache_key: str, reason: str) -> None:
        """Log a failed write-behind write: a throttled WARNING, DEBUG between. The caller returned long
        ago with the value in its L1, so this line and the `set` metric are the only signals."""
        failures = _deferred_write_warn.claim()
        if not failures:
            _logger.debug("Deferred L2 write failed for %s: %s", redact_cache_key(cache_key), reason)
            return
        _logger.warning(
            "Deferred L2 write failed in function %s (%d since the last warning); other processes miss the key "
            "until it is written again. Latest key %s: %s",
            redact_cache_key(function_identifier),
            failures,
            redact_cache_key(cache_key),
            reason,
        )

    # write_behind=True: a miss's L2 write leaves the caller's path (decorators/write_behind.py). None when
    # off, so the off path runs exactly as before.
    _write_behind = (
        WriteBehind(lambda entry, exc: _warn_deferred_write(entry[1], redact_error_for_log(exc)), group=_registry_id)
        if write_behind and not _l1_only_mode
        else None
    )

    def _send_deferred(
        cache_key: str, envelope: bytes, twin: str | None, handler: CacheHandlerStrategy, copy: _DeferredCopy, cycle: int
    ) -> None:
        """A write-behind miss write, on the writer's thread in the caller's context: the backend write
        store_result would have made, then what the miss path does after a stored one.

        The key is recorded again after the L2 write, because _invalidate_key relies on every write
        recording after its L2 set; the caller's own record came before it. The call's breaker outcome is
        this write's, under the cycle that admitted the call: the caller recorded none when it handed the
        write over, so a backend that serves reads and fails writes still opens the breaker. The `set`
        metric times the backend write alone, the caller having serialized.
        """
        start = time.perf_counter()
        # Trackable first: a backend without a registry never pays for set_tracked's probe.
        registry_id = _registry_id if _is_trackable() else None
        local_ttl = DEFAULT_L1_TTL_SECONDS if ttl is None else ttl

        def bound_at_receipt(report: tuple[float, float]) -> None:
            # Called from inside the backend's set as the 2xx is read: the copy is bounded before any post-response
            # work in a set override runs, not when the handler call returns.
            received, fresh_until = report
            _drop_copy_outliving_write(cache_key, min(received + local_ttl, fresh_until), copy)

        try:
            stored, tracked, l1_until, error = _set_l2(
                handler, cache_key, envelope, ttl, _stale_ttl, registry_id, _warn_track_failure, on_report=bound_at_receipt
            )
        except BaseException:
            # The write may have had its 2xx before it raised, and its bound is lost with the return: no copy.
            _drop_copy_outliving_write(cache_key, 0.0, copy)
            features.release_probe(cycle)
            raise
        duration_ms = (time.perf_counter() - start) * 1000
        # Stored or not: a write that failed after its 2xx still bounds the copy (_written_copy_expiry).
        _drop_copy_outliving_write(cache_key, l1_until, copy)
        if error is not None:
            _count_l2_failure(error, cycle)
        else:
            features.record_success(cycle)
        if stored:
            get_logger().cache_stored(cache_key, ttl)
            _record(cache_key, twin)
            if not tracked:
                _track_and_record(cache_key)
        else:
            _warn_deferred_write(cache_key, "the backend refused or failed the write (logged above)")
        if features.collect_stats:
            features.record_cache_operation(
                operation="set",
                namespace=namespace or "default",
                success=bool(stored),
                duration_ms=duration_ms,
                serializer="rust",
            )

    def _drop_copy_outliving_write(cache_key: str, l1_until: float | None, copy: _DeferredCopy) -> None:
        """Hold a write-behind copy to the bound of its write's 2xx (API-103), once that write lands.

        A copy the miss already put, for ttl before the bound was known, that would serve past l1_until (the
        server clamped the TTL to the plan maximum, sent 0 or a malformed value, or the put came well after
        the 2xx) is dropped, not re-put: a re-put could replace a newer value, and the next read backfills
        under its own bound. A put still to come reads l1_until and is bounded by it (_put_deferred_copy).
        """
        if l1_until is None or _l1_cache is None:
            return
        with copy.lock:
            # The smallest bound reported so far: a later report (or the final one) can only shorten it.
            l1_until = l1_until if copy.l1_until is None else min(copy.l1_until, l1_until)
            copy.l1_until = l1_until
            put_until = copy.put_until
        # L1 stops serving a copy ttl_buffer_seconds before the expiry it was put with.
        if put_until is not None and put_until - _l1_cache.ttl_buffer_seconds > l1_until:
            _l1_cache.invalidate(cache_key)

    def _put_deferred_copy(cache_key: str, serialized_data: Any, twin: str | None, copy: _DeferredCopy, *, epoch: int) -> None:
        """A deferred miss's L1 put. Under the latch, so it never publishes a copy past a bound its write has
        already landed with: bounded by it when the write came first, else for ttl, and then dropped by
        _drop_copy_outliving_write if the bound turns out shorter."""
        with copy.lock:
            # The exact expiry the copy is put with, recorded in both branches, so any later and shorter report
            # (a second PUT in the same write) still finds the copy and drops it.
            local_until = time.time() + (DEFAULT_L1_TTL_SECONDS if ttl is None else ttl)
            copy.put_until = local_until if copy.l1_until is None else min(local_until, copy.l1_until)
            # The epoch lock nests inside the latch; nothing holding the epoch lock takes a latch.
            _put_l1(cache_key, serialized_data, None, twin=twin, epoch=epoch, expires_at=copy.put_until)

    def _defer_write(cache_key: str, twin: str | None, envelope: bytes, *, copy: _DeferredCopy, cycle: int) -> bool:
        """Hand a miss's serialized value to the writer. False if it refused: the caller writes it now."""
        handler = operation_handler.cache_handler
        assert _write_behind is not None and handler is not None  # noqa: S101 - only on the miss path, write_behind on
        send = functools.partial(_send_deferred, cache_key, envelope, twin, handler, copy, cycle)

        # Discarded unsent (replaced, superseded or cancelled): this value never reaches L2, so its copy must not
        # serve on, whether it was put already or comes later (_put_deferred_copy then puts it bounded at 0).
        # Its call then ends with no backend outcome, so it gives its probe slot back.
        def never_sent() -> None:
            features.release_probe(cycle)
            _drop_copy_outliving_write(cache_key, 0.0, copy)

        return _write_behind.submit((_l2_scope(), cache_key), len(envelope), send, on_drop=never_sent)

    def _cancel_deferred(match: Callable[[Entry], bool], *, whole_function: bool, wait: bool = True) -> None:
        """Before an invalidation's deletes: drop matching queued writes and wait out matching sends.

        Every writer that can hold them, not only this wrapper's: a sibling decoration of this function
        (same registry id) has its own writer, and this wrapper may have none. A whole-function match
        stays within this function's writers; an exact-key match reaches every writer in the process.
        """
        _cancel_writes(match, group=_registry_id if whole_function else None, wait=wait)

    # Per-key suppression alone doesn't bound refresh concurrency: a workload
    # crossing the SWR threshold on many distinct keys at once would spawn one
    # task/thread per key. This pool caps in-flight refreshes per wrapped
    # function; at capacity the refresh is skipped (stale keeps being served)
    # and a later qualifying hit retries. ObjectCache does the per-key dedup.
    _l1_swr_pool = _RefreshPool(_L1_SWR_MAX_CONCURRENT_REFRESHES)

    # In-process single-flight for misses (single_flight): concurrent misses on one key share one
    # call. Keyed by (cache key,) in L1-only mode, and by (L2 scope, tenant, cache key) in backed
    # mode, where it holds the whole trip after the L1 miss, sync and async alike.
    _flights = AsyncFlights()
    _thread_flights = ThreadFlights()
    # Multi-tenant encryption: the cache key carries no tenant, so the backed-mode flight key does.
    _flight_tenant_extractor = serialization_handler.tenant_extractor if serialization_handler.encryption else None

    def _flight_tenant(args: tuple[Any, ...], kwargs: dict[str, Any], cache_key: str) -> str | None:
        """The caller's tenant for a backed-mode flight key under multi-tenant encryption, or None
        when it cannot be extracted: that caller's miss is not shared."""
        assert _flight_tenant_extractor is not None  # noqa: S101 - multi-tenant encryption only
        try:
            return _flight_tenant_extractor.extract(args, kwargs)
        except Exception as e:
            _logger.debug(
                "Tenant not extracted for %s, so its miss is not shared: %s",
                redact_cache_key(cache_key),
                redact_error_for_log(e),
            )
            return None

    def _decode_shared(
        entry: bytes | VerifiedPayload | None, cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any]
    ) -> tuple[bool, Any]:
        """A joined backed-mode caller's own copy of the trip's envelope, or of the L1 entry the re-check
        found (which may be a VerifiedPayload), decoded as an L1 hit would be: every caller gets its own
        object, and the decrypt checks bind to this caller's tenant. It never swaps the L1 entry, so
        bytes go to deserialize_data, which decodes them as deserialize_l1 does without building a
        VerifiedPayload for it to discard.

        (False, None) when there is no entry or it does not decode for this caller, who then takes
        its own trip, unshared: its probe slot went back on joining, so it is admitted afresh.
        """
        if entry is not None:
            try:
                if type(entry) is not bytes:
                    value = operation_handler.serialization_handler.deserialize_l1(entry, cache_key, args, kwargs)[0]
                else:
                    value = operation_handler.serialization_handler.deserialize_data(
                        entry,
                        cache_key,
                        args,
                        kwargs,
                    )
            except KeyringConfigurationError:
                raise  # a LOCAL keyring config fault: see the L1 guard in _sync_call
            except Exception as e:
                _logger.debug(
                    "Shared miss envelope not decoded for %s, taking its own trip: %s",
                    redact_cache_key(cache_key),
                    redact_error_for_log(e),
                )
            else:
                _stats.record_l1_hit()
                return True, value
        return False, None

    def _forget_flights(cache_keys: list[str] | None) -> None:
        """For an invalidation of these keys (all, for None): a read that starts after it never joins
        a miss that started before it."""
        _flights.forget(cache_keys)
        _thread_flights.forget(cache_keys)

    def _delete_then_forget(cache_keys: list[str] | None) -> InvalidationOutcome | None:
        """Delete these keys (all, for None), then forget their calls in flight: a call made before the
        delete ended may have read the old entry. One call, so the forgets run after the delete wherever
        the delete runs, even in a worker an async caller stopped waiting for. An invalidation can be an
        erasure, and the memo holds the arguments it was given: deleting an entry drops its memo slots,
        whatever arguments they were spelled with (ObjectCache, "Lock-free hits").
        The epochs move first (see _stripes); _invalidate_key, _drain_all and _local_invalidate_all
        move them again between their L2 and L1 deletes.
        Returns the current-format key's outcome (see _invalidate_keys); None for all."""
        _move_epochs(cache_keys)
        try:
            if cache_keys is None:
                _drain_all()
                return None
            return _invalidate_keys(cache_keys)
        finally:
            _forget_flights(cache_keys)

    def _l1_only_fill(cache_key: str, call_args: tuple[Any, ...], call_kwargs: dict[str, Any], memo_key: Hashable | None) -> Any:
        """Run the function for an L1-only miss and store its result, memoised under memo_key (see
        _call_key). A miss is a call that runs it. The key is not recorded in _cached_keys: an L1-only
        function has nothing in L2, and its whole-function invalidation clears the cache whole."""
        assert _object_cache is not None  # noqa: S101 - L1-only miss path only
        _stats.record_miss()
        epoch = _object_cache.invalidation_epoch  # before the call: see ObjectCache, "Invalidation epoch"
        result = func(*call_args, **call_kwargs)
        _object_cache.put(cache_key, result, ttl=ttl if ttl is not None else 31536000, memo_key=memo_key, epoch=epoch)
        return result

    async def _l1_only_fill_async(
        cache_key: str, call_args: tuple[Any, ...], call_kwargs: dict[str, Any], memo_key: Hashable | None
    ) -> Any:
        """_l1_only_fill for a coroutine function."""
        assert _object_cache is not None  # noqa: S101 - L1-only miss path only
        _stats.record_miss()
        epoch = _object_cache.invalidation_epoch  # as in _l1_only_fill
        result = await func(*call_args, **call_kwargs)
        _object_cache.put(cache_key, result, ttl=ttl if ttl is not None else 31536000, memo_key=memo_key, epoch=epoch)
        return result

    def _call_key(call_args: tuple[Any, ...], call_kwargs: dict[str, Any]) -> tuple[str, Hashable | None]:
        """A call's cache key, and for an L1-only function with a memo the memo key to memoise its
        entry under, or None.

        A call is memoised only when its key was built with the names the memo answers for (see
        _enter_l1_only). The names are read once and the key is built from that read, so a rename
        racing the call, even one undone before it returns, cannot leave an entry stored under other
        names memoised under these. A memo exists only on generated keys, so this is _resolve_cache_key's
        generated-key branch."""
        if _l1_memo is None:
            return _resolve_cache_key(call_args, call_kwargs), None
        module, qualname = func.__module__, func.__qualname__
        cache_key = operation_handler.get_cache_key(
            _Names(module, qualname),  # pyright: ignore[reportArgumentType] — the key generator reads only the names
            call_args,
            call_kwargs,
            namespace,
            integrity_checking,
        )
        if module is not _l1_memo_names[0] or qualname is not _l1_memo_names[1]:
            return cache_key, None
        return cache_key, _memo_key(call_args, call_kwargs)

    def _l1_swr_acquire(
        cache_key: str, version: int, call_args: tuple[Any, ...], call_kwargs: dict[str, Any]
    ) -> tuple[object, Any, Any] | None:
        """Reserve a refresh slot and snapshot the live arguments.

        The cache key was computed from the arguments as they were at call
        time; the refresh runs later, so it must not see mutations the caller
        makes after receiving the stale value (it would store the new state
        under the old key). Returns the slot and the deep-copied args and
        kwargs, or None when at capacity or the arguments can't be copied — in
        both cases this exact refresh (version) is cancelled so a later call
        retries, and the caller must not schedule a refresh. A refresh pruned
        from a stopped loop is cancelled the same way.
        """
        assert _object_cache is not None  # noqa: S101 - only called when scheduling a refresh
        slot = _l1_swr_pool.acquire(on_prune=functools.partial(_object_cache.cancel_refresh, cache_key, version))
        if slot is None:
            _object_cache.cancel_refresh(cache_key, version)
            return None
        try:
            snapshot_args, snapshot_kwargs = copy.deepcopy((call_args, call_kwargs))
        except Exception as exc:
            _l1_swr_pool.release(slot)
            _object_cache.cancel_refresh(cache_key, version)
            _warn_refresh(_refresh_skipped_warn, "L1-only SWR refresh skipped", cache_key, exc, _NOT_DEEP_COPYABLE)
            return None
        return slot, snapshot_args, snapshot_kwargs

    def _l1_swr_task_done(task: asyncio.Task[None], cache_key: str) -> None:
        if task.cancelled():  # e.g. loop shutdown: nothing failed
            return
        exc = task.exception()
        if exc is not None:
            _warn_refresh(_refresh_failed_warn, "L1-only SWR refresh failed", cache_key, exc)

    async def _l1_swr_refresh_async(
        slot: object, cache_key: str, version: int, call_args: tuple[Any, ...], call_kwargs: dict[str, Any]
    ) -> None:
        """Background SWR refresh for async functions in L1-only mode.

        Only ever scheduled with the slot from _l1_swr_acquire; releases it. It settles
        the key only if it still held the slot: once pruned from a stopped loop, it may resume
        after a newer refresh of the same entry, which shares its version, has taken the key.
        """
        assert _object_cache is not None and ttl is not None  # noqa: S101 - _l1_swr_active guarantees both
        try:
            result = await func(*call_args, **call_kwargs)
        except BaseException:
            # CancelledError included: an upstream can raise it, and on 3.10 it cannot be told
            # apart from cancelling this task. Backing off after a real cancellation only delays
            # the next refresh by one interval; the held value is still served.
            if _l1_swr_pool.release(slot):
                _object_cache.fail_refresh(cache_key, version)  # retry after swr_retry_interval
            raise  # logged by _l1_swr_task_done
        if _l1_swr_pool.release(slot):
            _object_cache.complete_refresh(cache_key, version, result, ttl=ttl)

    def _l1_swr_refresh_sync(
        slot: object, cache_key: str, version: int, call_args: tuple[Any, ...], call_kwargs: dict[str, Any]
    ) -> None:
        """Background SWR refresh for sync functions in L1-only mode (runs on a daemon thread).

        Only ever scheduled with the slot from _l1_swr_acquire; releases it.
        """
        assert _object_cache is not None and ttl is not None  # noqa: S101 - _l1_swr_active guarantees both
        try:
            try:
                result = func(*call_args, **call_kwargs)
            except Exception as exc:
                _object_cache.fail_refresh(cache_key, version)  # retry after swr_retry_interval
                _warn_refresh(_refresh_failed_warn, "L1-only SWR refresh failed", cache_key, exc)
                return
            _object_cache.complete_refresh(cache_key, version, result, ttl=ttl)
        finally:
            _l1_swr_pool.release(slot)

    # L1-only mode: debug log if backend would have been available
    # Helps developers understand that Redis config is being intentionally ignored
    if _l1_only_mode:
        redis_url = os.environ.get("REDIS_URL") or os.environ.get("CACHEKIT_REDIS_URL")
        if redis_url:
            # Truncate URL to avoid logging credentials
            safe_url = redis_url.split("@")[-1] if "@" in redis_url else redis_url[:30]
            _logger.debug(
                "L1-only mode: %s using in-memory cache only (backend=None explicit), ignoring available Redis at %s",
                function_identifier,
                safe_url,
            )

    _zero_config_locks: dict[int, threading.Lock] = {}  # one per process: see invalidation._pid_lock

    def _nothing_configured() -> bool:
        """No backend configured anywhere, so a zero-config candidate runs L1-only.

        Only DefaultBackendProvider can report that: any other registered provider is configuration (an
        application's dependency injection, the test suite), and get_backend() takes no arguments to ask
        it. An error here counts as configured, so it is raised again where the backend is built, inside
        the call's client_creation guard, and handled there as it is for any configured backend.
        """
        from ..backends.provider import DefaultBackendProvider
        from ..config.decorator import get_default_backend

        try:
            if get_default_backend() is not None:
                return False
            provider = get_backend_provider()
            return type(provider) is DefaultBackendProvider and not provider._is_configured()
        except Exception as e:  # whatever a provider's construction raises: failing toward a backend is the safe side
            _logger.debug(
                "Zero-config check failed for %s; resolving a backend instead: %s", function_identifier, redact_error_for_log(e)
            )
            return False

    def _settle_zero_config() -> None:
        """Decide once whether this zero-config candidate runs L1-only, before its first call's lookup or
        its first invalidation. The answer holds for the wrapper's life, as a resolved backend does."""
        nonlocal _zero_config_pending
        with invalidation._pid_lock(_zero_config_locks):
            if not _zero_config_pending:
                return
            if _nothing_configured():
                _enter_l1_only()
                # DEBUG, not WARNING: no config is a supported setup. Still traceable when a deployment
                # that lost its REDIS_URL quietly caches per process.
                _logger.debug(
                    "Zero-config: %s caches L1-only, in process (no set_default_backend(), backend provider, "
                    "CACHEKIT_* selector or REDIS_URL)",
                    function_identifier,
                )
            elif _l1_cache is not None:
                invalidation.register(_registry_id, _evict)  # deferred from decoration: see the register below
            # Last: a caller that reads it False without the lock then reads the state set above.
            _zero_config_pending = False

    def _sync_call(args: tuple[Any, ...], kwargs: dict[str, Any], timed_from: int | None) -> Any:  # noqa: PLR0912
        """sync_wrapper's call past its lock-free hit. ``timed_from`` is the clock reading the call started at when
        it is timed, else None: a backed-mode L1 hit records its duration in the step that produces its value
        (spec/saas-api.md#l1-hit-latency), so a timed hit allocates nothing and adds no frame."""
        # The stats context is set below the backed L1 hit: its only reader is the CachekitIO request, and
        # nothing above it reaches the backend. None until then, so a call that ends earlier resets nothing.
        token = None

        try:
            # Key generation - needed for both L1-only and L1+L2 modes
            try:
                cache_key, memo_key = _call_key(args, kwargs)
            except Exception as e:
                if interop is not None:
                    # Interop/v1: out-of-model arguments MUST be rejected with an
                    # error — never silently degrade to uncached execution.
                    raise
                # Key generation failed - execute function without caching
                features.handle_cache_error(
                    error=e,
                    operation="key_generation",
                    cache_key="<generation_failed>",
                    namespace=namespace or "default",
                    duration_ms=0.0,
                    count_toward_breaker=False,  # pre-admission, never reached the backend
                )
                return func(*args, **kwargs)

            if _zero_config_pending:
                _settle_zero_config()

            # L1-ONLY MODE: Store raw Python objects (no serialization).
            # Preserves types (tuples, sets, frozensets) that MessagePack would degrade.
            if _l1_only_mode and _object_cache is None:
                # L1 disabled in L1-only mode -> no cache anywhere; call through
                return func(*args, **kwargs)
            if _l1_only_mode and _object_cache:
                if _l1_swr_active and ttl is not None:
                    found, cached_value, needs_refresh, version = _object_cache.get_with_swr(cache_key, ttl, memo_key)
                else:
                    found, cached_value = _object_cache.get(cache_key, memo_key)
                    needs_refresh, version = False, 0
                if found:
                    _stats.record_l1_hit()
                    # SWR: serve the stale value now, refresh on a daemon thread (sync functions have no
                    # event loop to schedule a task on). Not in a child forked without at-fork hooks: a
                    # thread started there can hang in Thread.start(). The refreshing marker get_with_swr
                    # set stays, so no later hit asks again; it goes with the entry, and the first read
                    # after expiry recomputes it.
                    if needs_refresh and not l1_cache._forked_without_hooks():
                        snapshot = _l1_swr_acquire(cache_key, version, args, kwargs)
                        if snapshot is not None:
                            slot, refresh_args, refresh_kwargs = snapshot
                            try:
                                threading.Thread(
                                    target=_l1_swr_refresh_sync,
                                    args=(slot, cache_key, version, refresh_args, refresh_kwargs),
                                    name="cachekit-swr-refresh",  # no function or key metadata (CWE-532)
                                    daemon=True,
                                ).start()
                            except RuntimeError as exc:
                                # Thread couldn't start (resource pressure) — release
                                # the slot and this exact refresh so a later call retries
                                _l1_swr_pool.release(slot)
                                _object_cache.cancel_refresh(cache_key, version)
                                _warn_refresh(
                                    _refresh_unstarted_warn, "L1-only SWR refresh could not be started", cache_key, exc
                                )
                    return cached_value

                # Cache miss: run the function once for every concurrent miss on this key. A caller
                # that joins gets the same object, as a later hit does, and counts as a hit.
                result, joined = _thread_flights.run(
                    (cache_key,),
                    functools.partial(_l1_only_fill, cache_key, args, kwargs, memo_key),
                    functools.partial(_object_cache.peek, cache_key),
                )
                if joined:
                    _stats.record_l1_hit()
                return result

            # L1+L2 MODE: Original behavior with backend initialization

            # Tenant scope, before the breaker check and outside every degrade try: an
            # unsupported tenant id type is a caller bug, so its UnsupportedTenantError reaches the
            # caller before the function runs, whatever the breaker state, and never counts a failure
            # on the breaker every tenant of this function shares. "" until the backend is resolved;
            # the first call checks right after resolving it, below.
            _l2_scope()

            nonlocal _backend

            # Interop fail-closed guard (CWE-636): a key-prefixing backend would make
            # this SDK read/write a key other SDKs cannot see. Re-checked on every call
            # because the backend is lazily resolved and a prefix could appear
            # dynamically. It runs before the L1 lookup, because an L1 hit returns early
            # and must not skip it. ensure_interop_backend_compatible(None)
            # is a no-op, so until the backend is resolved an interop call skips L1 and
            # is checked right after resolution, below.
            interop_checked = False
            if interop is not None and _backend is not None:
                ensure_interop_backend_compatible(_backend)
                interop_checked = True

            # Guard clause: L1 cache check first - early return eliminates network latency.
            # It runs before the breaker's admission check and records no breaker outcome:
            # the breaker tracks backend health, and an L1 hit never reaches the backend,
            # so it is served whatever the breaker state. It waits for the backend:
            # an encrypted entry's AAD binds the backend's key prefix, which is unknown until
            # then, so an entry another wrapper wrote here would read as tampered.
            if _l1_cache and cache_key and _backend is not None and (interop is None or interop_checked):
                l1_start = time.perf_counter()
                l1_found, l1_bytes = _l1_cache.get(cache_key)
                if l1_found and l1_bytes:
                    # L1 cache hit - deserialize bytes
                    try:
                        if _l1_keeps_verified:
                            l1_value, l1_kept = operation_handler.serialization_handler.deserialize_l1(
                                l1_bytes, cache_key, args, kwargs
                            )
                            if l1_kept is not None:  # verified and kept: later hits skip its integrity check (deserialize_l1)
                                _l1_cache.shrink_if_held(cache_key, l1_bytes, l1_kept)
                        else:  # as before; a swapped entry fails: SuspiciousCacheEntryError if encrypted, else a corrupt frame
                            l1_value = operation_handler.serialization_handler.deserialize_data(
                                l1_bytes,
                                cache_key,
                                args,
                                kwargs,
                            )
                        l1_duration_ms = (time.perf_counter() - l1_start) * 1000  # L1 get plus deserialize

                        # Record L1 cache hit metrics
                        if features.collect_stats:
                            features.record_cache_operation(
                                operation="get",
                                namespace=namespace or "default",
                                serializer="l1_memory",
                                success=True,
                                duration_ms=l1_duration_ms,
                                size_bytes=len(l1_bytes),
                            )

                        # The callee's own guard, checked here first: at the default WARNING level the hit
                        # skips building seven kwargs for a record nobody writes.
                        if _operation_logger.isEnabledFor(logging.INFO):
                            features.log_cache_operation(
                                operation="l1_get",
                                key=cache_key,
                                namespace=namespace or "default",
                                serializer="l1_memory",
                                duration_ms=l1_duration_ms,
                                hit=True,
                                ttl=ttl,
                            )

                        # Record L1 hit for cache_info()
                        _stats.record_l1_hit()
                        if timed_from is not None and _l1_latency is not None:
                            _record_l1_latency(_l1_latency, timed_from)
                        return l1_value
                    except TenantResolutionError:
                        # No tenant in the caller's context: nothing to decrypt as, and nothing wrong
                        # with the entry, which stays. The L2 read below misses for the same reason.
                        logger().debug(f"L1 read skipped for {redact_cache_key(cache_key)}: caller's tenant unresolved")
                    except SerializationError as e:
                        # Poisoned L1 must not outlive remediation of the durable L2 copy —
                        # invalidate BEFORE the policy decision (a fail-closed raise would
                        # otherwise keep re-raising from stale process-local L1 after the
                        # operator fixes L2). L2 remains the retained evidence.
                        _l1_cache.invalidate(cache_key)
                        if not _foreign_l1_entry(e):
                            # Explicit local re-raise, as in async_wrapper's L1 guard: it keeps a
                            # fail-closed tamper raise ahead of any `except Exception` later added
                            # to this inner try. It cannot stop a broad handler wrapped around this
                            # read path from outside; test_fail_closed_invalidates_poisoned_l1_before_raising
                            # pins that the raise reaches the caller.
                            try:
                                # Single policy point (cachekit-py#170): metric + fail policy.
                                handle_decrypt_failure(
                                    e, tier="l1", cache_key=cache_key, fail_closed=serialization_handler.encryption_fail_closed
                                )
                            except DecryptionAuthenticationError:
                                raise
                        # Fail open, or an L1 keying collision (_foreign_l1_entry): fall through to L2
                    except KeyringConfigurationError:
                        # LOCAL keyring config fault — not a poisoned L1 entry, so
                        # neither the invalidate nor the "deserialization failed"
                        # message below is true, and swallowing it here degrades a
                        # misconfigured keyring into a silent L2 fall-through. Same
                        # re-raise as the L2 sites in cache_handler.py.
                        raise
                    except Exception as e:
                        # L1 deserialization failed - invalidate and continue to L2
                        logger().warning(
                            f"L1 cache deserialization failed for {redact_cache_key(cache_key)}: {redact_error_for_log(e)}"
                        )
                        _l1_cache.invalidate(cache_key)

            # The circuit breaker rejected this call (OPEN, or HALF_OPEN with its probe budget
            # spent): it skips L2 and keeps L1 and the sharing below (_backed_miss_sync), so an
            # outage does not take them away. A rejection is never recorded as a failure: recorded,
            # every rejected call would push the OPEN window forward and reopen HALF_OPEN, so the
            # breaker never recovers.
            # The stats context first: every backend request from here on carries this function's stats.
            token = set_current_function_stats(_stats)
            probe_cycle = features.admit()  # None when rejected; 0 is an admission too
            if probe_cycle is None:
                _log_breaker_rejection(cache_key)
                if _backend is None:  # no key prefix yet, so nothing can be stored or shared under it
                    return _uncached_result(func(*args, **kwargs))

            try:
                if _backend is None:
                    _backend = _resolve_lazy_backend()
                    _l2_scope()  # first call: the tenant check above ran before the backend existed

                _install_cache_handler(_backend)
            except UnsupportedTenantError:
                # From the first-call check above, or from a provider that checks the tenant while
                # building the backend (RedisBackendProvider.get_backend): a caller bug, not a
                # client failure, so never degraded or counted.
                raise
            except Exception as e:
                # Guard clause: Client creation failed - early return with fallback
                no_outcome = isinstance(e, (MissingTenantError, LocalCapacityError))
                if no_outcome:
                    # No tenant to build a backend for (RedisBackendProvider.get_backend), or no free
                    # connection in this process's pool: says nothing about backend health, and every
                    # tenant of the function shares this breaker.
                    features.release_probe(probe_cycle)
                features.handle_cache_error(
                    error=e,
                    operation="client_creation",
                    count_toward_breaker=not no_outcome,
                    cycle=probe_cycle,
                    cache_key=cache_key or "unknown",
                    namespace=namespace or "default",
                    duration_ms=0.0,
                    serializer="rust",
                )
                return _uncached_result(func(*args, **kwargs))

            # First interop call: the check above had no backend to check (see there).
            if interop is not None and not interop_checked:
                ensure_interop_backend_compatible(_backend)

            # Not for a rejected call: starting the listener connects to the backend.
            if _l1_cache and probe_cycle is not None and invalidation.listener_start_due(_backend):
                invalidation.start_listener(_backend)
            twin_key = _twin_key(args, kwargs)  # after the L1 lookup: an L1 hit records nothing

            return _sync_shared_miss(cache_key, args, kwargs, probe_cycle, twin_key)

        finally:
            # The one reset, as in async_wrapper: every exit past the set restores the caller's context
            # here, an interrupt included, which no `except Exception` above sees. A token resets once:
            # a second reset raises RuntimeError, so no path may also reset by hand.
            if token is not None:
                reset_current_function_stats(token)

    def _sync_shared_miss(
        cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any], probe_cycle: int | None, twin_key: str | None
    ) -> Any:
        """_sync_call's backed miss: every concurrent miss on this key in this process shares one trip
        (single_flight), on the async path's terms (see _async_call). The flight key carries the backend's
        key prefix and, in multi-tenant encryption, the caller's tenant; a caller whose tenant cannot be
        extracted shares nothing. A joined caller makes no backend request, records no backend outcome,
        hands its HALF_OPEN probe slot straight back and decodes its own copy of the trip's envelope.
        Kept out of _sync_call, so a call that ends there (an L1 hit, a breaker rejection) never pays
        for the closures below.
        """
        tenant = "" if _flight_tenant_extractor is None else _flight_tenant(args, kwargs, cache_key)
        if tenant is None:
            return _backed_miss_sync(cache_key, args, kwargs, probe_cycle, twin_key)[0]
        slot_returned = False

        def _return_probe_slot() -> None:
            nonlocal slot_returned
            if not slot_returned:
                slot_returned = True
                features.release_probe(probe_cycle)

        def _start_trip() -> tuple[Any, bytes | None]:
            if slot_returned:  # joined a call that was interrupted under it: its slot went back
                return _own_trip_sync(cache_key, args, kwargs, twin_key)
            return _backed_miss_sync(cache_key, args, kwargs, probe_cycle, twin_key)

        (result, envelope), joined = _thread_flights.run(
            (_l2_scope(), tenant, cache_key),
            _start_trip,
            functools.partial(_peek_l1, cache_key) if _l1_cache else _found_nothing,
            _return_probe_slot,
        )
        if not joined:
            return result
        _return_probe_slot()  # a value the re-check found is shared without a join
        decoded, value = _decode_shared(envelope, cache_key, args, kwargs)
        return value if decoded else _own_trip_sync(cache_key, args, kwargs, twin_key)[0]

    def _peek_l1(cache_key: str) -> tuple[bool, tuple[None, bytes | VerifiedPayload | None]]:
        """The sync backed flight's re-check (ThreadFlights.run): the L1 entry a trip that settled since
        the caller's own L1 lookup left (its envelope, or the VerifiedPayload a hit swapped in), for a joined
        caller to decode. Never an L2 read: it runs under the flight map's lock."""
        assert _l1_cache is not None  # noqa: S101 - passed only with L1 on
        entry = _l1_cache.peek(cache_key)
        return bool(entry), (None, entry)

    def _found_nothing() -> tuple[bool, tuple[None, None]]:
        """The re-check with L1 off: no entry to peek."""
        return False, (None, None)

    def _own_trip_sync(
        cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any], twin_key: str | None
    ) -> tuple[Any, bytes | None]:
        """_own_trip for a sync function."""
        cycle = features.admit()
        if cycle is None:
            _log_breaker_rejection(cache_key)
        return _backed_miss_sync(cache_key, args, kwargs, cycle, twin_key)

    def _fill_l1_only(
        cache_key: str,
        result: Any,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        twin_key: str | None,
        epoch: int,
        *,
        streams: bool = False,
    ) -> bytes | None:
        """A miss's store when the call makes no L2 write: serialize, put in L1, and return the envelope
        for the callers sharing the trip. Serialization errors behave as on the store path: a value
        interop refuses and a keyring fault raise, anything else is logged and the value is not cached.

        streams: the store path would stream this value to the backend, which never holds it whole in
        memory. It is serialized the same way here, and given up once it passes the largest entry L1 takes
        (L1 on or off), so an outage does not make a worker buffer a value of any size."""
        started = time.perf_counter()
        envelope: bytes | None = None
        try:
            if streams:
                l1_bytes = _l1_budget_mb * 1024 * 1024 if _l1_cache is None else _l1_cache.max_memory_bytes
                sink = io.BytesIO()
                serialization_handler.write_serialized_to(sink, result, int(l1_bytes * MAX_ENTRY_SHARE))
                envelope = sink.getvalue()
            else:
                envelope = serialization_handler.serialize_data(result, args, kwargs, cache_key=cache_key)
            _put_l1(cache_key, envelope, ttl, twin=twin_key, epoch=epoch)
        except (InteropError, KeyringConfigurationError):
            raise
        except Exception as e:
            features.handle_cache_error(
                error=e,
                operation="cache_set",
                cache_key=cache_key or "unknown",
                namespace=namespace or "default",
                duration_ms=(time.perf_counter() - started) * 1000,
                count_toward_breaker=False,  # the backend was not involved
                serializer="rust",
            )
        return envelope

    def _miss_without_l2_sync(
        cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any], twin_key: str | None, epoch: int
    ) -> tuple[Any, bytes | None]:
        """The rest of a sync trip that makes no more backend requests: the breaker rejected the call, or
        its L2 read failed. Runs the function and fills L1. It holds no probe slot and records no breaker
        outcome."""
        _stats.record_miss()
        result = func(*args, **kwargs)
        streams = (
            _stale_ttl is None
            and serialization_handler.supports_streaming_write()
            and _backend is not None
            and supports_streaming_write(_backend)
        )
        return result, _fill_l1_only(cache_key, result, args, kwargs, twin_key, epoch, streams=streams)

    async def _miss_without_l2_async(
        cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any], twin_key: str | None, epoch: int
    ) -> tuple[Any, bytes | None]:
        """_miss_without_l2_sync for an async function: no distributed lock either, which is a backend request."""
        _stats.record_miss()
        result = await func(*args, **kwargs)
        return result, _fill_l1_only(cache_key, result, args, kwargs, twin_key, epoch)

    def _backed_miss_sync(
        cache_key: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        probe_cycle: int | None,
        twin_key: str | None,
    ) -> tuple[Any, bytes | None]:
        """One sync backed-mode trip after an L1 miss: L2 read, function, write. No distributed lock:
        the backend lock protocol is async-only.

        Returns the value and its serialized envelope, as _backed_miss_async does, so a caller that
        shared this trip can decode its own copy. The envelope is None when there is none: a hit read
        through the mmap fast path, a value the store produced no bytes for (the serializer rejected
        it, or it was streamed to the backend). probe_cycle is None when the breaker rejected the
        call: the trip then skips L2, as it does after a failed L2 read, and still fills L1 and
        shares its envelope (_miss_without_l2_sync). It records one breaker outcome at most: its
        failed read, or else its write. Runs once per concurrent miss on a key in this process
        (_thread_flights, in _sync_shared_miss).
        An invalidation during the trip makes it write nothing (see _stripes; the check is store_result(epochs=)).
        """
        epoch = _stripes.seq  # before the L2 read (see _stripes)
        if probe_cycle is None:
            return _miss_without_l2_sync(cache_key, args, kwargs, twin_key, epoch)
        read_failed = False
        # Try to get cached value with optional TTL refresh
        start_time = time.perf_counter()
        try:
            refresh_ttl = ttl if refresh_ttl_on_get and ttl else None

            # Use operation handler for all cache access (uses backend internally).
            # A freshness-capable backend (CachekitIO) always takes the freshness
            # read — not just when SWR is configured — so every hit carries the
            # server's staleness label; a stale hit is served
            # immediately and (with SWR active) revalidated on a background daemon
            # thread below. The freshness path drops refresh_ttl, which is a
            # documented no-op on the sync path anyway (StandardCacheHandler.get),
            # and skips the mmap fast path (CachekitIO is not buffer-readable).
            _sync_l2_stale = False
            _sync_l2_fresh_for: int | None = None
            if _l2_freshness_capable():
                _fresh_hit = operation_handler.get_cached_value_with_freshness(cache_key, args, kwargs)
                cached_result = _fresh_hit[0] if _fresh_hit is not None else None
                _sync_l2_stale = _fresh_hit[1] if _fresh_hit is not None else False
                _sync_l2_fresh_for = _fresh_hit[2] if _fresh_hit is not None else None
            else:
                cached_result = operation_handler.get_cached_value(cache_key, refresh_ttl, args, kwargs)

            duration = time.perf_counter() - start_time

            if cached_result is not None:
                # Cache hit: envelope is None on the mmap fast path; size_bytes is set on every path
                result, cached_data, size_bytes = cached_result.value, cached_result.envelope, cached_result.size_bytes
                features.record_success(probe_cycle)

                # Record cache hit with structured logging
                features.log_cache_operation(
                    operation="get",
                    key=cache_key,
                    namespace=namespace or "default",
                    serializer="rust",
                    duration_ms=duration * 1000,
                    hit=True,
                    ttl=ttl,
                )

                # Also record statistics if enabled
                if features.collect_stats:
                    features.record_cache_operation(
                        operation="get",
                        namespace=namespace or "default",
                        serializer="rust",
                        success=True,
                        duration_ms=duration * 1000,
                        size_bytes=size_bytes,
                    )

                # Backfill L1 with the L2 envelope for subsequent fast access — stale-exclusion
                # + remaining-freshness bound, as on the async path.
                _l1_backfill_from_l2(cache_key, cached_data, _sync_l2_stale, _sync_l2_fresh_for, twin=twin_key, epoch=epoch)

                # Record L2 hit with latency for cache_info()
                duration_ms = duration * 1000
                _stats.record_l2_hit(duration_ms)

                # SWR: stale hit — serve now, revalidate on a daemon thread.
                # Gated on _l2_swr_active: without a configured stale window this
                # decorator serves the mixed-reader hit but owns no revalidation.
                # Not in a child forked without at-fork hooks, where a thread can hang in
                # Thread.start(): stale is served until it hard-expires, then a miss recomputes.
                if _sync_l2_stale and _l2_swr_active and not l1_cache._forked_without_hooks():
                    _l2_swr_schedule(cache_key, args, kwargs, is_async=False, cycle=probe_cycle)

                return result, cached_data
        except (DecryptionAuthenticationError, KeyringConfigurationError):
            # Both propagate from get_cached_value* and must reach the caller: a
            # fail-closed tamper failure (raised only when encryption.fail_closed=True;
            # the metric and error log were recorded there), and a LOCAL keyring config
            # fault (same contract as the L1 guard in _sync_call). The generic clause below
            # would log either as a cache error, count it on the breaker, and recompute
            # uncached on every call.
            raise
        except Exception as e:
            read_failed = True
            _l2_failed(e, "cache_get", cache_key, start_time, probe_cycle)
        if read_failed:
            # No write to a backend that just failed this call. Outside the handler above, so an exception
            # of the function's does not carry the read's as its __context__.
            return _miss_without_l2_sync(cache_key, args, kwargs, twin_key, epoch)

        # CACHE MISS - Execute function and cache result. No distributed lock (the backend lock
        # protocol is async-only), so across processes nothing dedups this run; within this one,
        # concurrent misses on the key share this trip (_sync_shared_miss).
        # Record miss for cache_info()
        _stats.record_miss()

        # Execute the original function. Its exception is not a backend failure, so it is
        # never counted, and the function never reruns for it: rerunning it for a BackendError
        # it raised would repeat its side effects. An admitted HALF_OPEN probe does hand its
        # slot to the next call instead of holding it until the cycle expires. probe_cycle
        # confines that to a slot this call took: a call admitted while CLOSED, or by an
        # ended cycle, gives the current cycle nothing back.
        try:
            result = func(*args, **kwargs)
        except Exception:
            features.release_probe(probe_cycle)
            raise

        # Serialize and cache the result. The `set` sample times serialization plus the store,
        # the same span as the async write: store_result serializes, and the clock stops when it
        # returns, before the L1 put and the key-registry write.
        envelope: bytes | None = None  # stays None if the store produced no bytes: nothing to share
        set_start = time.perf_counter()
        try:
            # Store using operation handler (pass args/kwargs for tenant extraction)
            # Returns serialized bytes for L1 cache storage
            # With write-behind, store_result hands the serialized bytes to the writer instead of writing
            # them, and the L1 put below follows the hand-off as it follows a write: an invalidation
            # landing between the two leaves the same state either way.
            # Asked once, before the write: a backend without a registry never pays for set_tracked's probe.
            trackable = _is_trackable()
            deferred_copy = None if _write_behind is None else _DeferredCopy()
            outcome = operation_handler.store_result(
                cache_key,
                result,
                ttl,
                args,
                kwargs,
                stale_ttl=_stale_ttl,
                defer=None
                if deferred_copy is None
                else functools.partial(_defer_write, cache_key, twin_key, copy=deferred_copy, cycle=probe_cycle),
                registry_id=_registry_id if trackable else None,
                on_track_error=_warn_track_failure,
                # Checked at the write point, after serialization (a streamed value: before its stream starts):
                # an invalidation in this scope since the L2 read means the result may predate it, so nothing
                # is written (see _stripes).
                epochs=_stripes,
                epoch=epoch,
            )
            envelope = outcome.envelope
            if outcome.skipped:
                # The callers that joined this trip still get its envelope. The L2 read succeeded, so the
                # breaker records a success.
                features.record_success(probe_cycle)
                return result, envelope
            set_duration_ms = (time.perf_counter() - set_start) * 1000

            # Also store in L1 cache for fast subsequent access (using serialized bytes), bounded by the
            # write's Fresh-For (API-103). A deferred write has none yet: _send_deferred bounds that copy.
            if outcome.deferred and deferred_copy is not None:
                _put_deferred_copy(cache_key, outcome.envelope, twin_key, deferred_copy, epoch=epoch)
            else:
                # None on every backend but CachekitIO: the stated ttl, without the helper's frame (gated miss path).
                l1_until = outcome.l1_until
                if l1_until is None:
                    _put_l1(cache_key, outcome.envelope, ttl, twin=twin_key, epoch=epoch)
                else:
                    _put_l1_written(cache_key, outcome.envelope, l1_until, twin=twin_key, epoch=epoch)
            if outcome.stored and trackable and not outcome.tracked:
                _track_and_record(cache_key)

            if outcome.error is not None:
                _l2_failed(outcome.error, "cache_set", cache_key, set_start, probe_cycle)
                return result, envelope
            if outcome.deferred:
                return result, envelope  # the write's outcome and `set` sample come when it lands (_send_deferred)
            features.record_success(probe_cycle)

            if features.collect_stats:
                features.record_cache_operation(
                    operation="set",
                    namespace=namespace or "default",
                    success=True,
                    duration_ms=set_duration_ms,
                    serializer="rust",
                )

        except (InteropError, KeyringConfigurationError):
            # Interop/v1 data-model rejection (spec-mandated; matches cachekit-ts),
            # or a LOCAL keyring config fault, which a cold key first hits on this
            # write (see the L2 read): fail loud, never "computed but silently
            # never cached".
            raise
        except Exception as e:
            # Caching failed but function succeeded - return result anyway
            _l2_failed(e, "cache_set", cache_key, set_start, probe_cycle)

        return result, envelope

    @functools.wraps(func)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        # A memoised L1-only hit is one call into the extension: memo key, memo lookup, liveness,
        # deadline and hit count, with no lock and no stats context, as nothing it runs reads that
        # context (ObjectCache, "Lock-free hits"). It runs first: a _bypass_cache call is never
        # memoised, so it misses. This wrapper stays small because CPython sets up a function's whole
        # frame on every call, and _sync_call's costs more than this hit.
        if _l1_hit is not None:
            value = _l1_hit(args, kwargs, _MISS)
            if value is not _MISS:
                return value
        # _bypass_cache: call through, uncached
        if kwargs and "_bypass_cache" in kwargs:
            del kwargs["_bypass_cache"]
            return func(*args, **kwargs)
        # The L1 hit-latency draw, before the call's outcome is known (spec API-81). Only a backed-mode L1 hit whose
        # backend keeps a report adds its duration; any other outcome discards it. A memoised hit, above, is L1-only
        # mode, which has no backend to report to.
        return _sync_call(args, kwargs, None if _getrandbits(SAMPLE_BITS) else _perf_counter_ns())

    async def _async_call(args: tuple[Any, ...], kwargs: dict[str, Any], timed_from: int | None) -> Any:
        """async_wrapper's call past its lock-free hit; ``timed_from`` as in ``_sync_call``."""
        token = None  # the stats context is set below the backed L1 hit, as in _sync_call

        try:
            # Get cache key early for consistent usage - note this may fail for complex types
            try:
                cache_key, memo_key = _call_key(args, kwargs)
            except Exception as e:
                if interop is not None:
                    # Interop/v1: out-of-model arguments MUST be rejected with an
                    # error — never silently degrade to uncached execution.
                    raise
                # If key generation fails, execute function without caching - RETURN EARLY
                # This handles unhashable types gracefully
                features.handle_cache_error(
                    error=e,
                    operation="key_generation",
                    cache_key="<generation_failed>",
                    namespace=namespace or "default",
                    duration_ms=0.0,
                    count_toward_breaker=False,  # pre-admission, never reached the backend
                )
                return await func(*args, **kwargs)

            if _zero_config_pending:
                _settle_zero_config()

            # L1-ONLY MODE: Store raw Python objects (no serialization).
            # Preserves types (tuples, sets, frozensets) that MessagePack would degrade.
            if _l1_only_mode and _object_cache is None:
                # L1 disabled in L1-only mode -> no cache anywhere; call through
                # (outer finally resets stats context)
                return await func(*args, **kwargs)
            if _l1_only_mode and _object_cache:
                if _l1_swr_active and ttl is not None:
                    found, cached_value, needs_refresh, version = _object_cache.get_with_swr(cache_key, ttl, memo_key)
                else:
                    found, cached_value = _object_cache.get(cache_key, memo_key)
                    needs_refresh, version = False, 0
                if found:
                    _stats.record_l1_hit()
                    if needs_refresh:
                        # SWR: serve the stale value now, refresh in the background
                        # without blocking the caller
                        snapshot = _l1_swr_acquire(cache_key, version, args, kwargs)
                        if snapshot is not None:
                            slot, refresh_args, refresh_kwargs = snapshot
                            refresh_task = asyncio.create_task(
                                _l1_swr_refresh_async(slot, cache_key, version, refresh_args, refresh_kwargs)
                            )
                            _l1_swr_pool.bind(slot, refresh_task)
                            refresh_task.add_done_callback(functools.partial(_l1_swr_task_done, cache_key=cache_key))
                    return cached_value

                # Cache miss: run the function once for every concurrent miss on this key, as the
                # sync wrapper does.
                result, joined = await _flights.run(
                    (cache_key,), functools.partial(_l1_only_fill_async, cache_key, args, kwargs, memo_key)
                )
                if joined:
                    _stats.record_l1_hit()
                return result

            # L1+L2 MODE: Original behavior with backend initialization
            # Tenant scope, before the breaker check: see sync_wrapper. "" until the
            # backend is resolved; the first call checks right after resolving it, below. The
            # outer finally resets the stats context.
            _l2_scope()

            nonlocal _backend

            # Interop fail-closed guard (CWE-636): see sync_wrapper. Checked before
            # the L1 lookup once the backend is resolved; until then an interop call
            # skips L1 and is checked right after resolution, below, so backend
            # resolution stays behind admission. The raise propagates;
            # the outer finally resets the stats context.
            interop_checked = False
            if interop is not None and _backend is not None:
                ensure_interop_backend_compatible(_backend)
                interop_checked = True

            # Guard clause: L1 cache check first - early return eliminates network latency.
            # Before admission and recording no breaker outcome, and only once the backend is
            # resolved, as in sync_wrapper.
            if _l1_cache and cache_key and _backend is not None and (interop is None or interop_checked):
                l1_start = time.perf_counter()
                l1_found, l1_bytes = _l1_cache.get(cache_key)
                if l1_found and l1_bytes:
                    # L1 cache hit - deserialize bytes
                    try:
                        if _l1_keeps_verified:  # as in sync_wrapper
                            l1_value, l1_kept = operation_handler.serialization_handler.deserialize_l1(
                                l1_bytes, cache_key, args, kwargs
                            )
                            if l1_kept is not None:
                                _l1_cache.shrink_if_held(cache_key, l1_bytes, l1_kept)
                        else:
                            l1_value = operation_handler.serialization_handler.deserialize_data(
                                l1_bytes,
                                cache_key,
                                args,
                                kwargs,
                            )
                        l1_duration_ms = (time.perf_counter() - l1_start) * 1000  # L1 get plus deserialize

                        # Record L1 cache hit metrics (same labels as the sync L1 hit)
                        if features.collect_stats:
                            features.record_cache_operation(
                                operation="get",
                                namespace=namespace or "default",
                                serializer="l1_memory",
                                success=True,
                                duration_ms=l1_duration_ms,
                                size_bytes=len(l1_bytes),
                            )

                        # Record L1 hit for cache_info()
                        _stats.record_l1_hit()
                        if timed_from is not None and _l1_latency is not None:
                            _record_l1_latency(_l1_latency, timed_from)

                        return l1_value
                    except TenantResolutionError:
                        # Caller's tenant unresolved: the entry stays — see the sync L1 guard above.
                        logger().debug(f"L1 read skipped for {redact_cache_key(cache_key)}: caller's tenant unresolved")
                    except SerializationError as e:
                        # Poisoned L1 must not outlive remediation of the durable L2 copy —
                        # invalidate BEFORE the policy decision (a fail-closed raise would
                        # otherwise keep re-raising from stale process-local L1 after the
                        # operator fixes L2). L2 remains the retained evidence.
                        _l1_cache.invalidate(cache_key)
                        # Single policy point (cachekit-py#170): metric + fail policy.
                        # Explicit local re-raise mirrors the sync L1/L2 fail-closed
                        # guards and the async lock-path guard: a fail-closed tamper raise
                        # must reach the caller, never be demoted to a fail-open recompute
                        # (defense-in-depth). The clause keeps it ahead of any
                        # `except Exception` later added to this inner try; it cannot stop a
                        # broad handler wrapped around this read path from outside, which
                        # test_async_fail_closed_invalidates_poisoned_l1_before_raising catches.
                        if not _foreign_l1_entry(e):
                            try:
                                handle_decrypt_failure(
                                    e, tier="l1", cache_key=cache_key, fail_closed=serialization_handler.encryption_fail_closed
                                )
                            except DecryptionAuthenticationError:
                                raise
                        # Fail open, or an L1 keying collision (_foreign_l1_entry): fall through to L2
                    except KeyringConfigurationError:
                        # LOCAL keyring config fault — see the sync L1 guard above.
                        raise
                    except Exception as e:
                        # L1 deserialization failed - invalidate and continue to L2
                        logger().warning(
                            f"L1 cache deserialization failed for {redact_cache_key(cache_key)}: {redact_error_for_log(e)}"
                        )
                        _l1_cache.invalidate(cache_key)

            # The circuit breaker rejected this call (OPEN, or HALF_OPEN with its probe budget
            # spent): it skips L2 only, as in _sync_call, and is not recorded as a failure.
            # The stats context first, as in _sync_call; the outer finally resets it.
            token = set_current_function_stats(_stats)
            probe_cycle = features.admit()  # None when rejected; 0 is an admission too
            if probe_cycle is None:
                _log_breaker_rejection(cache_key)
                if _backend is None:
                    return _uncached_result(await func(*args, **kwargs))

            # Initialize backend only when needed (lazy init for performance)
            if _backend is None:
                try:
                    _backend = _resolve_lazy_backend()
                except UnsupportedTenantError:
                    raise  # a caller bug, not a client failure: see sync_wrapper
                except Exception as e:
                    # If Redis connection fails, execute function without caching - RETURN EARLY
                    # This prevents the decorator from breaking the application
                    no_outcome = isinstance(e, (MissingTenantError, LocalCapacityError))
                    if no_outcome:
                        features.release_probe(probe_cycle)  # not a backend outcome: see sync_wrapper
                    features.handle_cache_error(
                        error=e,
                        operation="client_creation",
                        count_toward_breaker=not no_outcome,
                        cycle=probe_cycle,
                        cache_key=cache_key or "unknown",
                        namespace=namespace or "default",
                        duration_ms=0.0,
                    )
                    return _uncached_result(await func(*args, **kwargs))
                _l2_scope()  # first call: the tenant check above ran before the backend existed

            # First interop call: the check above had no backend to check (see there).
            if interop is not None and not interop_checked:
                ensure_interop_backend_compatible(_backend)

            # Not for a rejected call: starting the listener connects to the backend.
            if _l1_cache and probe_cycle is not None and invalidation.listener_start_due(_backend):
                # Connects and subscribes: in an executor thread, and not awaited, so this call never
                # waits on it. start_listener never raises; concurrent starts give way to the first.
                asyncio.get_running_loop().run_in_executor(None, invalidation.start_listener, _backend)
            twin_key = _twin_key(args, kwargs)  # after the L1 lookup: an L1 hit records nothing

            _install_cache_handler(_backend)

            # Every concurrent miss on this key in this process shares one trip (single_flight). The
            # identity carries the backend's per-context key prefix and, in multi-tenant encryption,
            # the caller's tenant: callers never share another prefix's or tenant's trip, value or
            # exception. A caller whose tenant cannot be extracted shares nothing. The join comes
            # after admission and backend resolution: a joined caller makes no backend request,
            # records no backend outcome, hands its HALF_OPEN probe slot straight back and decodes
            # its own copy of the trip's envelope (_decode_shared). The sync path does the same
            # (_sync_shared_miss).
            tenant = "" if _flight_tenant_extractor is None else _flight_tenant(args, kwargs, cache_key)
            if tenant is None:
                return (await _backed_miss_async(cache_key, args, kwargs, probe_cycle, twin_key))[0]
            admitted_cycle, slot_returned = probe_cycle, False

            def _return_probe_slot() -> None:
                nonlocal slot_returned
                if not slot_returned:
                    slot_returned = True
                    features.release_probe(admitted_cycle)

            async def _start_trip() -> tuple[Any, bytes | None]:
                if slot_returned:  # joined a trip that was cancelled under it: its slot went back
                    return await _own_trip(cache_key, args, kwargs, twin_key)
                return await _backed_miss_async(cache_key, args, kwargs, admitted_cycle, twin_key)

            (result, envelope), joined = await _flights.run((_l2_scope(), tenant, cache_key), _start_trip, _return_probe_slot)
            if not joined:
                return result
            decoded, value = _decode_shared(envelope, cache_key, args, kwargs)
            return value if decoded else (await _own_trip(cache_key, args, kwargs, twin_key))[0]
        finally:
            # ALWAYS reset a set stats context, even on exception
            if token is not None:
                reset_current_function_stats(token)

    @functools.wraps(func)
    async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
        # The lock-free hit, as in sync_wrapper.
        if _l1_hit is not None:
            value = _l1_hit(args, kwargs, _MISS)
            if value is not _MISS:
                return value
        # _bypass_cache: call through, uncached
        if kwargs and "_bypass_cache" in kwargs:
            del kwargs["_bypass_cache"]
            return await func(*args, **kwargs)
        # As in sync_wrapper. The clock is read here, in this coroutine's first step, not at its creation.
        return await _async_call(args, kwargs, None if _getrandbits(SAMPLE_BITS) else _perf_counter_ns())

    def _log_breaker_rejection(cache_key: str) -> None:
        """Log a call the circuit breaker rejected. Never recorded as a failure: a rejection is not one."""
        features.log_cache_operation(
            operation="circuit_breaker_open",
            key=cache_key,
            namespace=namespace or "default",
            serializer="rust",
            error="Circuit breaker rejected the request",
            error_type="CircuitBreakerOpen",
        )

    async def _own_trip(
        cache_key: str, args: tuple[Any, ...], kwargs: dict[str, Any], twin_key: str | None
    ) -> tuple[Any, bytes | None]:
        """An unshared trip for a caller that holds no probe slot: admitted afresh, or run without L2
        when the breaker rejects it, as the first admission does."""
        cycle = features.admit()
        if cycle is None:
            _log_breaker_rejection(cache_key)
        return await _backed_miss_async(cache_key, args, kwargs, cycle, twin_key)

    async def _backed_miss_async(
        cache_key: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        probe_cycle: int | None,
        twin_key: str | None,
    ) -> tuple[Any, bytes | None]:
        """One async backed-mode trip after an L1 miss: L2 read, distributed lock, function, write.

        Returns the value and its serialized envelope (None when there is none: a failed
        serialization, or a lock release that failed after the locked work finished; the async L2
        read has no mmap fast path), so a caller that shared this trip can decode its own copy. Runs
        once per concurrent miss on a key in this process (_flights, in _async_call). An invalidation
        during the trip makes it write nothing (see _stripes). A rejected call (probe_cycle None) and a
        failed L2 read make no further backend request, the lock included (_miss_without_l2_async).
        """
        assert _backend is not None  # noqa: S101 - async_wrapper resolves it before any trip
        epoch = _stripes.seq  # before the L2 read, as in _backed_miss_sync
        if probe_cycle is None:
            return await _miss_without_l2_async(cache_key, args, kwargs, twin_key, epoch)
        read_failed = False
        # Try to get from Redis cache (always measure time for L2 latency tracking)
        start_time = time.perf_counter()

        # An entry that does not decode reads as a miss too; the probe tells the two apart, so the
        # post-lock double-check is skipped only after a clean miss.
        _l2_read = L2MissProbe()
        try:
            # Route through the operation handler so corrupt/tampered entries inherit
            # eviction + the cache_get_deserialize metric instead of persisting (#159),
            # and fail-closed tamper errors propagate. A freshness-capable
            # backend (CachekitIO) always takes the freshness read — not just when SWR
            # is configured — so every hit carries the server's staleness label and
            # remaining-freshness bound: a stale hit is never
            # backfilled to L1, and a fresh hit's backfill can't outlive fresh_until.
            _l2_is_stale = False
            _l2_fresh_for: int | None = None
            with probe_l2_miss(_l2_read):
                if _l2_freshness_capable():
                    _fresh_hit = await operation_handler.get_cached_value_with_freshness_async(cache_key, args, kwargs)
                    cached_result = _fresh_hit[0] if _fresh_hit is not None else None
                    _l2_is_stale = _fresh_hit[1] if _fresh_hit is not None else False
                    _l2_fresh_for = _fresh_hit[2] if _fresh_hit is not None else None
                else:
                    cached_result = await operation_handler.get_cached_value_async(cache_key, args=args, kwargs=kwargs)

            if cached_result is not None:
                # Cache hit: envelope is the raw serialized bytes for L1 backfill
                result, cached_data = cached_result.value, cached_result.envelope

                # Record cache hit (always compute for L2 latency stats)
                get_duration_ms = (time.perf_counter() - start_time) * 1000
                _record_l2_hit_async(cached_result.size_bytes, get_duration_ms, probe_cycle)

                # Update L1 cache with the L2 value (serialized bytes) for subsequent
                # fast access — stale-exclusion + remaining-freshness bound.
                _l1_backfill_from_l2(cache_key, cached_data, _l2_is_stale, _l2_fresh_for, twin=twin_key, epoch=epoch)

                # TTL refresh, never on the caller's path. Decide from the
                # hit's X-CacheKit-Fresh-For: GET /ttl counts to evict_at, so under SWR
                # it only drops below the threshold after fresh_until, when the PATCH
                # 409s. A stale hit can't be renewed. A fresh-labelled 0 is an unhinted
                # tier copy (saas-api.md), so it falls back to GET /ttl like no header.
                if refresh_ttl_on_get and ttl and supports_ttl_inspection(_backend):
                    _fresh_for = _l2_fresh_for or None
                    if not _l2_is_stale and (_fresh_for is None or _fresh_for < ttl * ttl_refresh_threshold):
                        _schedule_ttl_refresh(_backend, cache_key, ttl, _fresh_for)
                elif refresh_ttl_on_get and ttl:
                    # Backend can't inspect TTL: warn once instead of silently ignoring
                    # the opted-in flag. Still degrades gracefully.
                    warn_ttl_refresh_unsupported(_backend)

                # SWR: stale hit — value already in hand; revalidate in the
                # background so no request pays the recompute at a TTL boundary.
                # Gated on _l2_swr_active (not just the read gate above): a
                # decorator without a configured stale window serves a
                # stale-labelled mixed-reader hit but owns no revalidation.
                if _l2_is_stale and _l2_swr_active:
                    _l2_swr_schedule(cache_key, args, kwargs, is_async=True, cycle=probe_cycle)

                return result, cached_data

        except (DecryptionAuthenticationError, KeyringConfigurationError):
            # Fail-closed tamper failure propagated from get_cached_value_async —
            # the tamper metric, error log, evidence retention, and fail policy all
            # fired inside handle_decrypt_failure (cachekit-py#170) — or a
            # LOCAL keyring config fault (see the sync L2 read). Either must reach
            # the caller: the generic clause below would demote it to a fail-open
            # "record and recompute".
            raise
        except Exception as e:
            read_failed = True
            _l2_failed(e, "cache_get", cache_key, start_time, probe_cycle)
        if read_failed:
            return await _miss_without_l2_async(cache_key, args, kwargs, twin_key, epoch)  # as in _backed_miss_sync

        # CACHE MISS - Use distributed lock to prevent thundering herd
        # This ensures only one request executes the function while others wait.
        # LockableBackend protocol contract: pass the bare cache_key. Each backend
        # owns its internal lock-namespace derivation (Redis: ``<key>:lock``; SaaS:
        # ``POST /v1/cache/{key}/lock``). Appending here would make the SaaS lock
        # address a different key from the cached entry.
        lock_timeout = 30.0  # Lock expires after 30 seconds to prevent deadlock
        blocking_timeout = 5.0  # Wait up to 5 seconds to acquire lock

        # Check if backend supports distributed locking
        if distributed_lock and supports_locking(_backend):
            func_error: Exception | None = None
            recheck_failed = False  # the double-check read failed: no write for this call either
            lock_phase = _LockPhase()
            try:
                # Use backend's async lock protocol
                async with _phased(
                    _fill_lock(_backend, cache_key, lock_timeout, blocking_timeout),
                    lock_phase,
                ) as (lock_acquired, lock_uncontended):
                    if not lock_acquired:
                        # Lock timeout - double-check cache before giving up
                        # Another request may have populated it while we waited
                        logger().warning(
                            f"Failed to acquire lock for {redact_cache_key(cache_key)} after {blocking_timeout}s, checking cache"
                        )
                        _dc_start = time.perf_counter()
                        try:
                            # Routed through the operation handler: corrupt entries evict (#159),
                            # stale hits skip L1, fresh backfill bounded by fresh_for.
                            cached_result, _dc_stale, _dc_fresh_for = await _l2_double_check(cache_key, args, kwargs)
                            if cached_result is not None:
                                # Cache was populated while waiting - use it
                                result, cached_data = cached_result.value, cached_result.envelope
                                _dc_duration_ms = (time.perf_counter() - _dc_start) * 1000
                                _record_l2_hit_async(cached_result.size_bytes, _dc_duration_ms, probe_cycle)
                                _l1_backfill_from_l2(
                                    cache_key, cached_data, _dc_stale, _dc_fresh_for, twin=twin_key, epoch=epoch
                                )
                                return result, cached_data
                        except (DecryptionAuthenticationError, KeyringConfigurationError):
                            # Same as the lock-acquired double-check below.
                            raise
                        except Exception as e:
                            # Cache check failed - fall through to execute function
                            recheck_failed = True
                            _l2_failed(e, "cache_get", cache_key, _dc_start, probe_cycle)
                            logger().warning(
                                f"Cache check after lock timeout failed for {redact_cache_key(cache_key)}, "
                                f"executing without lock: {redact_error_for_log(e)}"
                            )

                    elif not (lock_uncontended and _l2_read.clean_miss):
                        # Lock acquired after a wait, or after a primary read whose entry did not
                        # decode - double-check cache: another request may have populated it. Skipped after a clean miss and an uncontended
                        # grant: this caller never waited behind another holder, so
                        # the read would almost always miss again, and be billed as one. A fill
                        # that completed between our read and our lock request is recomputed;
                        # last write wins.
                        # Routed through the operation handler: corrupt entries evict (#159),
                        # stale hits skip L1, fresh backfill bounded by fresh_for.
                        _dc_start = time.perf_counter()
                        try:
                            cached_result, _dc_stale, _dc_fresh_for = await _l2_double_check(cache_key, args, kwargs)
                            if cached_result is not None:
                                # Another request filled the cache while we waited
                                result, cached_data = cached_result.value, cached_result.envelope
                                _dc_duration_ms = (time.perf_counter() - _dc_start) * 1000
                                _record_l2_hit_async(cached_result.size_bytes, _dc_duration_ms, probe_cycle)
                                _l1_backfill_from_l2(
                                    cache_key, cached_data, _dc_stale, _dc_fresh_for, twin=twin_key, epoch=epoch
                                )
                                return result, cached_data
                        except (DecryptionAuthenticationError, KeyringConfigurationError):
                            # Fail-closed tamper raise from get_cached_value_async
                            # (cachekit-py#170) or a LOCAL keyring config fault (see
                            # the sync L2 read) — must not be demoted to a recompute
                            # by the generic clause below. The lock clause's
                            # `except Exception` then delivers a KeyringConfigurationError:
                            # re-raised as is from a finally-only lock, and unwrapped
                            # through original_exception from a Redis lock's BackendError.
                            raise
                        except Exception as e:
                            # If double-check fails, continue to execute function
                            recheck_failed = True
                            _l2_failed(e, "cache_get", cache_key, _dc_start, probe_cycle)
                            _logger.debug(
                                "Double-check cache failed after lock acquisition for %s: %s",
                                redact_cache_key(cache_key),
                                redact_error_for_log(e),
                            )

                    # Execute the original function (with or without lock). Its exception
                    # is held here, outside the lock's error handling, and re-raised once
                    # the lock is released: a Redis lock wraps whatever leaves its body in
                    # a BackendError, and the clause below would take a function's own
                    # BackendError for a lock failure and run the function again.
                    # A miss is a call that runs the function: a double-check hit above returned
                    # before here, so it is never counted as one.
                    _stats.record_miss()
                    try:
                        result = await func(*args, **kwargs)
                    except Exception as e:
                        if not recheck_failed:  # that read's failure was this call's outcome
                            features.release_probe(probe_cycle)  # not a backend outcome (see the sync wrapper)
                        func_error = e
                    else:
                        if recheck_failed:
                            return result, _fill_l1_only(cache_key, result, args, kwargs, twin_key, epoch)
                        # Serialize and cache the result
                        serialized_data = None  # stays None if serialization fails: no envelope to share
                        # `set` times serialization plus the store, as the sync write does: not the
                        # lock wait, the double-check read or the function, nor the L1 put after it.
                        set_start = time.perf_counter()
                        try:
                            serialized_data = operation_handler.serialization_handler.serialize_data(
                                result, args, kwargs, cache_key=cache_key
                            )
                            if _moved_in_scope(cache_key, epoch):
                                features.record_success(probe_cycle)  # writes nothing: see _backed_miss_sync
                                return result, serialized_data

                            # Store in Redis with TTL
                            stored, tracked, l1_until, error = await _set_l2_async(cache_key, serialized_data)
                            set_duration_ms = (time.perf_counter() - set_start) * 1000

                            # Also store in L1 cache for fast subsequent access (using serialized bytes),
                            # bounded by the write's Fresh-For (API-103)
                            _put_l1_written(cache_key, serialized_data, l1_until, twin=twin_key, epoch=epoch)
                            if stored and not tracked:
                                await _track_and_record_async(cache_key)

                            if error is not None:
                                _l2_failed(error, "cache_set", cache_key, set_start, probe_cycle)
                                return result, serialized_data
                            features.record_success(probe_cycle)

                            if features.collect_stats:
                                features.record_cache_operation(
                                    operation="set",
                                    namespace=namespace or "default",
                                    success=True,
                                    duration_ms=set_duration_ms,
                                    serializer="rust",
                                )

                        except (InteropError, KeyringConfigurationError):
                            # Interop/v1 data-model rejection (spec-mandated), or a LOCAL
                            # keyring config fault (see the sync write): fail loud. It
                            # leaves through the lock clause below as the double-check's does.
                            raise
                        except Exception as e:
                            # Caching failed but function succeeded - return result anyway
                            _l2_failed(e, "cache_set", cache_key, set_start, probe_cycle)

                        return result, serialized_data

            except DecryptionAuthenticationError:
                # Fail-closed tamper failure from the lock double-check reads — must
                # propagate to the caller, never demote to "lock failed, execute
                # without lock". (The generic clause below would also re-raise it,
                # but only as a side effect of the BackendError check; this clause
                # makes the security dependency explicit.)
                raise
            except Exception as e:
                # The function's exceptions never get here (held in func_error above).
                # What does is told apart by where it was raised (lock_phase), not by its
                # type: a Redis lock wraps whatever leaves its body in a BackendError.
                if func_error is not None:
                    # The lock failed while releasing after the function raised. The
                    # function's exception wins and is raised below, outside this handler:
                    # raised in here, it would take the release error as its __context__.
                    logger().warning(
                        f"Lock release failed for {redact_cache_key(cache_key)} after the function raised; "
                        f"the lock may be held until its timeout: {redact_error_for_log(e)}"
                    )
                elif lock_phase.body_exited:
                    # The body returned `result` (its every normal exit without a func_error
                    # is a `return result, envelope`) and only the release failed. Keep it: running
                    # the function again here would run it twice. Its envelope went with the
                    # body's return value, so a caller sharing this trip takes its own.
                    logger().warning(
                        f"Lock release failed for {redact_cache_key(cache_key)}; "
                        f"the lock may be held until its timeout: {redact_error_for_log(e)}"
                    )
                    return result, None  # pyright: ignore[reportPossiblyUnboundVariable]
                elif lock_phase.entered:
                    # A cache error the body re-raised on purpose: fail-closed
                    # DecryptionAuthenticationError, InteropError, KeyringConfigurationError.
                    # A finally-only lock lets it out as is; a Redis lock wraps it in a
                    # BackendError, so unwrap and re-raise the original.
                    if (
                        isinstance(e, BackendError)
                        and e.original_exception
                        and not isinstance(e.original_exception, BackendError)
                    ):
                        raise e.original_exception from e
                    raise
                elif not isinstance(e, BackendError):
                    raise
                else:
                    # Acquiring the lock failed - execute without lock (the lock is best effort)
                    logger().warning(
                        f"Lock operation failed for {redact_cache_key(cache_key)}, executing without lock: {redact_error_for_log(e)}"
                    )
                    # Fall through to execute without locking

            if func_error is not None:
                # The function's own exception, unchanged and never recorded (as before).
                raise func_error

        # Execute without locking (opted out, the backend doesn't support it, or the lock failed)
        if distributed_lock and not supports_locking(_backend):
            logger().debug(
                f"Backend doesn't support locking for {redact_cache_key(cache_key)}, executing without thundering herd protection"
            )

        # The function's exception propagates unrecorded, as on the lock path (see the sync wrapper).
        _stats.record_miss()
        try:
            result = await func(*args, **kwargs)
        except Exception:
            features.release_probe(probe_cycle)
            raise

        # Serialize and cache the result
        serialized_data = None
        set_start = time.perf_counter()  # `set` times serialization plus the store (see the locked write)
        try:
            serialized_data = operation_handler.serialization_handler.serialize_data(result, args, kwargs, cache_key=cache_key)
            if _moved_in_scope(cache_key, epoch):
                features.record_success(probe_cycle)  # writes nothing: see _backed_miss_sync
                return result, serialized_data

            # Write-behind (unlocked path only: the locked path's write must land inside its lock, or
            # waiters re-read before L2 holds the value and recompute). A refusal writes here, as without it.
            deferred_copy = None if _write_behind is None else _DeferredCopy()
            deferred = deferred_copy is not None and _defer_write(
                cache_key, twin_key, serialized_data, copy=deferred_copy, cycle=probe_cycle
            )
            stored = tracked = False  # a deferred write is not stored yet: the writer tracks it once it lands
            l1_until = error = None
            if not deferred:
                stored, tracked, l1_until, error = await _set_l2_async(cache_key, serialized_data)
            set_duration_ms = (time.perf_counter() - set_start) * 1000

            # Also store in L1 cache for fast subsequent access (using serialized bytes), bounded by the
            # write's Fresh-For (API-103). A deferred write has none yet: _send_deferred bounds that copy.
            if deferred and deferred_copy is not None:
                _put_deferred_copy(cache_key, serialized_data, twin_key, deferred_copy, epoch=epoch)
            else:
                _put_l1_written(cache_key, serialized_data, l1_until, twin=twin_key, epoch=epoch)
            if stored and not tracked:
                await _track_and_record_async(cache_key)

            if error is not None:
                _l2_failed(error, "cache_set", cache_key, set_start, probe_cycle)
                return result, serialized_data
            if deferred:
                return result, serialized_data  # the write's outcome and `set` sample come when it lands (_send_deferred)
            features.record_success(probe_cycle)

            if features.collect_stats:
                features.record_cache_operation(
                    operation="set",
                    namespace=namespace or "default",
                    success=True,
                    duration_ms=set_duration_ms,
                    serializer="rust",
                )

        except (InteropError, KeyringConfigurationError):
            # Interop/v1 data-model rejection (spec-mandated), or a LOCAL
            # keyring config fault (see the sync write): fail loud.
            raise
        except Exception as e:
            # Caching failed but function succeeded - return result anyway
            _l2_failed(e, "cache_set", cache_key, set_start, probe_cycle)

        return result, serialized_data

    @contextlib.contextmanager
    def _watch_records() -> Iterator[set[tuple[str, str]]]:
        """Yield a set that collects every entry _record records until the block exits.

        A whole-function invalidation trims _cached_keys after its L2 deletes. A concurrent
        miss can rewrite a key in between, and _record's re-record of an already-present key
        changes nothing, so without this set the trim drops the only local record of the new
        value. _record adds to the set BEFORE it records: re-adding any trimmed key found in
        the set afterwards therefore covers a record that races the trim itself.
        """
        pid = os.getpid()
        for stale in [o for o in _drain_watches.copy() if o[0] != pid]:
            _drain_watches.pop(stale, None)  # a forked child's inherited, orphaned watches
        owner, watch = (pid, object()), set[tuple[str, str]]()
        # Under the lock _put_l1 records under: a backfill that put before this either recorded before the
        # watch opened, so the snapshot after it holds the key, or records into the watch.
        with invalidation._pid_lock(_epoch_locks):
            _drain_watches[owner] = watch
        try:
            yield watch
        finally:
            _drain_watches.pop(owner, None)

    def _delete_l2(keys: list[str]) -> tuple[set[str], Union[str, None]]:
        """L2-delete ``keys``: return those not confirmed deleted, and the redacted error of a
        multi-key call that fell back (rendered, so no traceback outlives it). Never raises.

        One multi-key call on a backend that has one. If that call raises as a whole, every
        key's outcome is unknown, so the batch falls back to per-key deletes: one bad batch
        cannot abort the sweep, and each key still gets its own verdict.
        """
        batch_error: Union[str, None] = None
        if _supports_multi_delete(_backend):
            try:
                return _backend._delete_many(keys), None
            except Exception as e:
                batch_error = redact_error_for_log(e)
        failed: set[str] = set()
        for key in keys:
            try:
                _backend.delete(key)  # type: ignore[union-attr]
            except Exception as e:
                _logger.debug("Failed to delete L2 key %s: %s", redact_cache_key(key), redact_error_for_log(e))
                failed.add(key)  # keep key tracked for retry
        return failed, batch_error

    def _local_invalidate_all() -> None:
        """Invalidate every key THIS process knows (_cached_keys): L2 delete, then trim, then L1.

        The whole-function path for backends without a key registry, and the fallback when a
        drain fails. Keys go to L2 in batches of at most _DELETE_BATCH: one multi-key call per
        batch where the backend supports it (the backend may split it; Memcached sends per
        server, 1,000 keys a send), else one call per key. L1 is evicted once every L2
        delete has run: evicting it first would let an L2-hit backfill landing in between
        re-cache the old value in L1. A key whose delete failed, or that was re-recorded
        while this runs, stays in _cached_keys for the next attempt. Keys other processes
        wrote and this one never saw stay in L2 until their TTL. Another tenant's entry keeps
        its L2 value and stays tracked; only its L1 copy is evicted, because L1 is not
        tenant-scoped. An L1-only function records no keys (_l1_only_fill); its ObjectCache is
        cleared whole.

        Failed deletes are logged once per call with their count: the call never raises, so
        this record is the caller's only signal, and a per-key record would flood during an
        outage.
        """
        scope = _l2_scope()
        failed = 0
        fallbacks, last_fallback = 0, ""
        has_l2 = _backend is not None and not _l1_only_mode
        with _watch_records() as watch:
            snap = list(_cached_keys)  # snapshot: other threads add while this runs
            for start in range(0, len(snap), _DELETE_BATCH):
                batch = snap[start : start + _DELETE_BATCH]
                # Another tenant's L2 entry is not the caller's to delete: it stays tracked.
                mine = [key for entry_scope, key in batch if entry_scope == scope]
                undeleted, batch_error = _delete_l2(mine) if has_l2 and mine else (set(), None)
                failed += len(undeleted)
                if batch_error is not None:
                    fallbacks, last_fallback = fallbacks + 1, batch_error
                for entry in batch:
                    entry_scope, key = entry
                    if entry_scope == scope and key not in undeleted:
                        _cached_keys.discard(entry)
                        if entry in watch:  # rewritten meanwhile: its new value may still be in L2
                            _cached_keys.add(entry)
            if _object_cache is None and _l1_cache:
                # After every L2 delete and trim: the second move, then L1, every tenant's copy (see _stripes).
                _move_then_evict({key for _, key in snap}, watch)
            if _object_cache:
                # An L1-only function records no keys (_l1_only_fill), so its cache goes whole: L1 is
                # not tenant-scoped, and it has nothing in L2.
                _object_cache.clear()
        if fallbacks:
            # Once per call, like the ERROR below. A backend whose multi-key delete always fails
            # (e.g. an ACL that denies UNLINK) otherwise silently pays one round trip per key.
            _logger.warning(
                "Multi-key L2 delete failed for %d batch(es); deleted those keys one by one. Latest error: %s",
                fallbacks,
                last_fallback,
            )
        if failed:
            # ERROR, as for a single key: every failed entry may still be served from L2.
            _logger.error("Failed to delete %d L2 key(s); they stay tracked for the next invalidate_cache()", failed)

    def _drain_all() -> None:
        """Whole-function invalidation. Sync; ainvalidate_cache runs it via asyncio.to_thread.

        On a KeyTrackableBackend, drain the server-side registry: every key ANY process wrote
        for this function is deleted from L2, plus the keys this process knows that the
        registry missed. The backend scopes the registry and its keys to the calling tenant,
        and only the calling tenant's _cached_keys entries go to the drain; other tenants'
        entries are handled as in _local_invalidate_all(). Any failure falls back to
        _local_invalidate_all().

        The trim keeps every entry _record records while the drain is in flight. Such an entry
        may carry a value written after the drain unlinked it, and if that write's track_key
        failed, this process's record is the only thing left that can reach it: it stays in
        _cached_keys for the next drain.

        A drain that returned is announced once, whatever the legacy set's drain did; the local
        fallback is never announced: peers evicting their L1 would re-read the L2 entries it
        could not reach.
        """
        # The calling tenant's write-behind writes: dropped if queued, waited out if being sent, so no
        # write made before this call lands after its deletes.
        scope = _l2_scope()
        _cancel_deferred(lambda entry: entry[0] == scope, whole_function=True)
        if not _is_trackable():
            _local_invalidate_all()
            return
        drained = False
        with _watch_records() as watch:  # opened before the snapshot: later records are watched
            evict: set[str] = set()
            try:
                snap = set(_cached_keys)  # this process's view, taken before the drain
                mine = {entry for entry in snap if entry[0] == scope}
                deleted = _backend.drain_tracked(_registry_id, {key for _, key in mine})  # type: ignore[union-attr]
                if _legacy_registry_id is not None:
                    # Its own try: the primary drain already deleted keys that other wrappers
                    # may hold in the shared L1, so its result must still be applied below.
                    # A failed legacy drain leaves its members in the old set for the next one.
                    try:
                        deleted |= _backend.drain_tracked(_legacy_registry_id, ())  # type: ignore[union-attr]
                    except Exception as e:
                        _logger.warning("Legacy key registry drain failed: %s", redact_error_for_log(e))
                # Trim BEFORE evicting: _put_l1 puts then records, so a concurrent write can
                # never leave an L1 entry whose key is no longer in _cached_keys.
                trim = mine - watch
                _cached_keys.difference_update(trim)
                _cached_keys.update(trim & watch)  # recorded while the trim ran
                evict = deleted | {key for _, key in snap}
                drained = True
            except Exception as e:
                # The drain may have deleted on the server before it raised, so the fallback's L1
                # deletes are not the last: the move and the eviction of what was recorded since the
                # drain began, below, still run.
                _logger.warning("Key registry drain failed, invalidating local keys only: %s", redact_error_for_log(e))
                _local_invalidate_all()
            if _l1_cache:
                _move_then_evict(evict, watch)
        if drained:
            invalidation.publish(_backend, _registry_id, None)

    def _move_then_evict(evict: set[str], watch: set[tuple[str, str]]) -> None:
        """A whole-function invalidation's second move (see _stripes), then its L1 deletes: evict, and
        every key recorded since watch opened. A backfill that ran before the move recorded its key under
        the lock the move takes, so the copy taken after the move holds it; one after the move is skipped.
        The copy is one C-level step, as other threads' _record calls add to watch meanwhile."""
        assert _l1_cache is not None  # noqa: S101 - called only with L1 on
        _move_epochs(None)
        watched = watch.copy()
        _l1_cache.invalidate_many(evict | {key for _, key in watched})

    def _invalidate_key(cache_key: str) -> InvalidationOutcome:
        """Single-key invalidation: untrack, L2 delete, then L1. Sync; ainvalidate_cache runs it
        via asyncio.to_thread, like _drain_all. SUCCEEDED only when the L2 delete returned normally;
        FAILED also when the backend could not be resolved (_backend still None).

        Untrack BEFORE the delete: every write path calls _put_l1, which re-tracks the key, after
        its L2 set, so a concurrent write landing after the delete can never be left in L2 untracked.
        A write-behind write records the key again once it lands (_send_deferred), so the same holds.
        A delete that does not return normally, whatever it raises, re-tracks the key, so a later
        no-args invalidate_cache() retries it.

        First of all, the key's write-behind write is dropped if queued and waited out if being sent:
        the delete is then ordered behind every write made before this call.
        """
        entry = (_l2_scope(), cache_key)
        _cancel_deferred(entry.__eq__, whole_function=False)
        _cached_keys.discard(entry)
        outcome = InvalidationOutcome.NO_L2 if _l1_only_mode else InvalidationOutcome.FAILED
        try:
            if _backend and not _l1_only_mode:
                try:
                    _backend.delete(cache_key)
                    outcome = InvalidationOutcome.SUCCEEDED
                except Exception as e:
                    # ERROR: a failed delete keeps serving stale data (for interop, to OTHER SDKs too).
                    _logger.error("Failed to delete L2 key %s: %s", redact_cache_key(cache_key), redact_error_for_log(e))
                finally:
                    # finally, not except: a BaseException (gevent Timeout, KeyboardInterrupt) must re-track too.
                    if outcome is not InvalidationOutcome.SUCCEEDED:
                        _cached_keys.add(entry)
        finally:
            if _object_cache:
                _object_cache.delete(cache_key)
            elif _l1_cache:
                _move_epochs([cache_key])  # again, between the L2 delete and the L1 one: see _delete_then_forget
                _l1_cache.invalidate(cache_key)
        return outcome

    def _invalidate_keys(cache_keys: list[str]) -> InvalidationOutcome:
        """_invalidate_key per key: each logs its own failure, so one never skips the next. Returns
        the first (current-format) key's outcome, for the same reason it alone gates the announcement.

        Announced once, for the first (current-format) key and only if its L2 delete returned
        normally: L1 only ever holds current-format keys, and a peer evicting after a failed
        delete would re-read the entry it left. The pre-0.20.0 twin's delete neither adds nor
        gates the announcement. A key= function's key embeds caller identifiers, so its event
        names the whole function instead.
        """
        outcome = _invalidate_key(cache_keys[0])
        for twin in cache_keys[1:]:
            _invalidate_key(twin)
        if outcome is InvalidationOutcome.SUCCEEDED and _is_trackable():
            invalidation.publish(_backend, _registry_id, None if custom_key_func is not None else cache_keys[0])
        return outcome

    def _ready_to_invalidate() -> None:
        """What every invalidation does first: settle a zero-config function, resolve a backed function's
        lazy backend, and apply the interop guard reads and writes apply."""
        nonlocal _backend, _l1_latency

        if _zero_config_pending:
            _settle_zero_config()

        # L1-ONLY MODE: Skip backend lookup entirely
        # This fixes the sentinel problem: when backend=None is explicitly passed,
        # we should NOT try to get a backend from the provider
        if not _l1_only_mode and _backend is None:
            try:
                _backend = _resolve_lazy_backend()
                _l1_latency = _latency_report_of(_backend)  # no handler is installed here (see _install_cache_handler)
            except Exception as e:
                # If backend creation fails, can't invalidate L2
                _logger.debug("Failed to get backend for invalidation: %s", redact_error_for_log(e))

        # Same interop guard as reads and writes: a key-prefixing backend would delete
        # {prefix}{key} and leave the bare entry other SDKs read in place.
        if interop is not None:
            ensure_interop_backend_compatible(_backend)

    def invalidate_cache(*args: Any, **kwargs: Any) -> InvalidationOutcome | None:
        """Delete the entry for these arguments from L1 and L2; with no arguments on a function that
        takes parameters, every entry of the function. Never raises on a backend failure.

        Returns the call's InvalidationOutcome for one entry, and None for every entry.
        """
        _ready_to_invalidate()

        # Fix #59: When called with no args on a parameterized function,
        # invalidate ALL cached entries for this function.
        # Without this, it generates a key for zero-arg call (never cached) → no-op.
        # Calls in flight and memoised arguments are forgotten after the deletes (_delete_then_forget):
        # a read that starts after this returns must not join a miss that started before it, and a
        # call made during the deletes may have memoised its arguments again.
        if not args and not kwargs and _func_has_params:
            return _delete_then_forget(None)

        # Single-key invalidation (specific args provided, or zero-param function).
        # Same derivation as the write path, plus the pre-0.20.0 twin.
        cache_keys = _resolve_invalidation_keys(args, kwargs)
        return _delete_then_forget(cache_keys)

    async def ainvalidate_cache(*args: Any, **kwargs: Any) -> InvalidationOutcome | None:
        """Async invalidate_cache: the same deletes, run off the event loop, and the same return value."""
        _ready_to_invalidate()

        # Fix #59: When called with no args on a parameterized function,
        # invalidate ALL cached entries for this function.
        if not args and not kwargs and _func_has_params:
            # Off the event loop: every L2 call in here is a sync Redis/backend round-trip. The worker
            # forgets the calls in flight after its deletes even if this caller is cancelled while it runs.
            return await asyncio.to_thread(_delete_then_forget, None)

        # Single-key invalidation (specific args provided, or zero-param function).
        # Same derivation as the write path, plus the pre-0.20.0 twin. The
        # sync deletes run off the loop; never a backend's delete_async. The Redis provider caches one
        # async client per provider, whose pool stays bound to the first event loop that used it
        # (asyncio.run per job).
        cache_keys = _resolve_invalidation_keys(args, kwargs)
        return await asyncio.to_thread(_delete_then_forget, cache_keys)

    def check_health() -> dict[str, Any]:
        """Check health status of this cached function's infrastructure."""
        return features.check_health()

    async def acheck_health() -> dict[str, Any]:
        """Async version of check_health."""
        return features.check_health()

    def get_health_status() -> dict[str, Any]:
        """Get current health status for this decorator instance."""
        return features.get_health_status()

    # Add cache_info, cache_clear, and __wrapped__ attributes (stdlib pattern)
    def cache_info() -> CacheInfo:
        """Get cache statistics (matches functools.lru_cache API).

        Returns hit/miss statistics for the decorated function.

        Threading behavior:
            Statistics are tracked per function identity (``module.qualname``),
            shared across all threads and all decorator applications. Every
            count is exact: L1 hits are counted on a native atomic counter and
            everything else under an RLock. A read or ``cache_clear()`` that
            races L1 hits is not a snapshot of one instant: such a hit can show
            in ``l1_hits`` and not in ``last_operation_at``, or the other way
            round. Re-applying a decorator to the same
            function reuses the existing counters rather than resetting them —
            the session ID is stable across re-decorations, and counters that
            reset under an unchanged session ID would trip the server's
            anti-replay validation. Consequently, decorating the same function
            twice (even with different options) reports combined statistics
            from one shared tracker.

        Fork behavior:
            A forked child process starts with zeroed counters and derives a
            new session ID from its own process UUID; the parent's statistics
            are unaffected.

        Returns:
            CacheInfo: Named tuple of nine fields; see ``CacheInfo`` for them and an example.
        """
        return _stats.get_info()

    def cache_clear() -> None:
        """Clear cache statistics and invalidate cached entries.

        An L1-only function loses every entry, in every context: on a function without parameters, a
        key= that reads its context can file the one call under many keys. A backed function loses what
        invalidate_cache() with no arguments deletes: every entry when it takes parameters, and without
        parameters the calling context's key and its pre-0.20.0 twin, in L2 too.
        """
        _stats.clear()
        if _zero_config_pending:
            _settle_zero_config()
        # In L1-only mode, invalidation is synchronous (no backend I/O needed), so cache_clear() works
        # for both sync and async functions.
        if _l1_only_mode:
            _delete_then_forget(None)
            return
        if inspect.iscoroutinefunction(func):
            raise TypeError(
                "cache_clear() cannot clear cache for async functions with a backend. Use 'await fn.ainvalidate_cache()' instead."
            )
        invalidate_cache()

    # Other processes' invalidations reach this function's L1 through the process's listener. Only a
    # backed wrapper with an L1 registers: in L1-only mode nothing is shared, so nothing is announced.
    # Registered weakly: the wrapper's _cachekit_evict attribute is what keeps _evict alive. A zero-config
    # candidate registers once _settle_zero_config() finds it backed.
    if _l1_cache is not None and not _l1_only_mode and not _zero_config_pending:
        invalidation.register(_registry_id, _evict)

    if inspect.iscoroutinefunction(func):
        async_wrapper._cachekit_evict = _evict  # type: ignore[attr-defined]
        async_wrapper.invalidate_cache = ainvalidate_cache  # type: ignore[attr-defined]
        async_wrapper.ainvalidate_cache = ainvalidate_cache  # async version  # type: ignore[attr-defined]
        async_wrapper.check_health = acheck_health  # async version  # type: ignore[attr-defined]
        async_wrapper.get_health_status = get_health_status  # type: ignore[attr-defined]
        async_wrapper.cache_info = cache_info  # type: ignore[attr-defined]
        async_wrapper.cache_clear = cache_clear  # type: ignore[attr-defined]
        async_wrapper.__wrapped__ = func  # type: ignore[attr-defined]
        return async_wrapper  # type: ignore[return-value]
    else:
        sync_wrapper._cachekit_evict = _evict  # type: ignore[attr-defined]
        sync_wrapper.invalidate_cache = invalidate_cache  # type: ignore[attr-defined]
        sync_wrapper.check_health = check_health  # type: ignore[attr-defined]
        sync_wrapper.get_health_status = get_health_status  # type: ignore[attr-defined]
        sync_wrapper.cache_info = cache_info  # type: ignore[attr-defined]
        sync_wrapper.cache_clear = cache_clear  # type: ignore[attr-defined]
        sync_wrapper.__wrapped__ = func  # type: ignore[attr-defined]
        return sync_wrapper  # type: ignore[return-value]
