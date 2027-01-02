"""Backend read and write failures on the ``@cache`` path reach the circuit breaker.

The cache handler used to log a backend error and report a miss or a failed store, so the breaker
never saw it: a backend that failed every call left it CLOSED, and every call kept waiting on that
backend. An OPEN breaker, in turn, skipped L1 and the in-process sharing along with L2.

These tests drive real decorated functions, and read the live breaker through ``live_breakers``.
"""

from __future__ import annotations

import asyncio
import gc
import inspect
import threading
import time
import tracemalloc
import weakref
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import fakeredis
import pytest
import redis
import time_machine
from pymemcache.exceptions import MemcacheServerError
from pymemcache.pool import ObjectPool

from cachekit import cache, invalidation
from cachekit.backends.errors import BackendError, BackendErrorType, LocalCapacityError
from cachekit.backends.file import FileBackend, FileBackendConfig
from cachekit.backends.memcached.error_handler import classify_memcached_error
from cachekit.backends.provider import CacheClientProvider
from cachekit.backends.redis import RedisBackend
from cachekit.backends.redis.error_handler import classify_redis_error
from cachekit.backends.redis.provider import PerRequestRedisBackend
from cachekit.cache_handler import BackendCallError, StandardCacheHandler
from cachekit.config.nested import BackpressureConfig, L1CacheConfig
from cachekit.config.nested import CircuitBreakerConfig as NestedCircuitBreakerConfig
from cachekit.l1_cache import get_l1_cache
from cachekit.reliability.circuit_breaker import CircuitBreaker, CircuitBreakerConfig, CircuitState

pytestmark = pytest.mark.unit

_THRESHOLD = CircuitBreakerConfig().failure_threshold
_PROBES = CircuitBreakerConfig().success_threshold
_PAST_TIMEOUT = timedelta(seconds=CircuitBreakerConfig().timeout_seconds + 1)


def _transient(**kwargs: Any) -> BackendError:
    return BackendError("backend unreachable", error_type=BackendErrorType.TRANSIENT, **kwargs)


class _Backend:
    """In-memory backend that fails reads and writes on demand, and counts the requests it gets."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.requests: list[str] = []
        self.get_error: Callable[[], Exception] | None = None
        self.set_error: Callable[[], Exception] | None = None

    def down(self, make_error: Callable[[], Exception] | None = _transient) -> None:
        self.get_error = self.set_error = make_error

    def get(self, key: str) -> bytes | None:
        self.requests.append("get")
        if self.get_error is not None:
            raise self.get_error()
        return self.store.get(key)

    def set(self, key: str, value: bytes, ttl: int | None = None) -> None:
        self.requests.append("set")
        if self.set_error is not None:
            raise self.set_error()
        self.store[key] = bytes(value)

    def delete(self, key: str) -> bool:
        return self.store.pop(key, None) is not None

    def exists(self, key: str) -> bool:
        return key in self.store

    def health_check(self) -> tuple[bool, dict[str, Any]]:
        return True, {}


class _LockingBackend(_Backend):
    """Adds the distributed lock, whose grant always reads as contended: each miss re-reads under it."""

    @asynccontextmanager
    async def acquire_lock(self, key: str, **_: Any) -> AsyncIterator[bool]:
        self.requests.append("lock")
        yield self.grants

    grants = True  # False: every wait for the lock times out


class _SWRBackend(_Backend):
    """Labels every hit stale, so each one schedules a background revalidation."""

    def get_with_freshness(self, key: str) -> tuple[bytes, bool, int | None] | None:
        value = self.get(key)
        return None if value is None else (value, True, None)

    def set(self, key: str, value: bytes, ttl: int | None = None, stale_ttl: int | None = None) -> None:
        super().set(key, value, ttl)


_PATHS = [
    pytest.param(False, _Backend, id="sync"),
    pytest.param(True, _Backend, id="async"),
    pytest.param(True, _LockingBackend, id="async-lock"),
]


def _decorate(
    request: pytest.FixtureRequest, is_async: bool, backend: Any, body: Callable[[Any], Any] | None = None, **kwargs: Any
) -> tuple[Callable[[Any], Any], list[Any]]:
    """A cached function returning ``v:<x>`` (or ``body(x)``), and the arguments it ran with."""
    runs: list[Any] = []

    def sync_body(x: Any) -> Any:
        runs.append(x)
        return f"v:{x}" if body is None else body(x)

    async def async_body(x: Any) -> Any:
        result = sync_body(x)
        return await result if inspect.isawaitable(result) else result

    decorate = cache(ttl=300, namespace=f"bfail-{request.node.name}", backend=backend, **kwargs)
    return decorate(async_body if is_async else sync_body), runs


async def _call(fn: Callable[[Any], Any], x: Any) -> Any:
    result = fn(x)
    return await result if inspect.isawaitable(result) else result


def _outcomes(breaker: CircuitBreaker, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every outcome reported to the breaker."""
    seen: list[str] = []
    for name in ("_on_success", "_on_failure", "release_probe"):
        real = getattr(breaker, name)

        def spy(*args: Any, _name: str = name, _real: Any = real, **kwargs: Any) -> Any:
            result = _real(*args, **kwargs)
            seen.append(_name)  # after: a test that waits for the outcome then reads the breaker's state
            return result

        monkeypatch.setattr(breaker, name, spy)
    return seen


def _trip(breaker: CircuitBreaker) -> None:
    for _ in range(breaker.config.failure_threshold):
        breaker.record_failure()
    assert breaker.state == CircuitState.OPEN


def _until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 10
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.001)


@pytest.fixture
def clock():
    with time_machine.travel(1_000_000.0, tick=False) as traveller:
        yield traveller


@pytest.mark.parametrize(("is_async", "backend_cls"), _PATHS)
class TestFailuresCount:
    async def test_dead_backend_opens_the_breaker(self, request, is_async, backend_cls, live_breakers):
        """Each failed read counts once and ends the call's backend requests: no lock, re-read or write."""
        backend = backend_cls()
        backend.down()
        fn, runs = _decorate(request, is_async, backend)
        (breaker,) = live_breakers

        for i in range(_THRESHOLD):
            assert breaker.state == CircuitState.CLOSED
            assert await _call(fn, i) == f"v:{i}"  # never raises
        assert breaker.state == CircuitState.OPEN
        assert backend.requests == ["get"] * _THRESHOLD

        assert await _call(fn, "next") == "v:next"
        assert backend.requests == ["get"] * _THRESHOLD  # the backend is left alone
        assert runs == [*range(_THRESHOLD), "next"]

    async def test_failed_writes_alone_open_the_breaker(self, request, is_async, backend_cls, live_breakers):
        backend = backend_cls()
        backend.set_error = _transient
        fn, _ = _decorate(request, is_async, backend)
        (breaker,) = live_breakers

        for i in range(_THRESHOLD):
            assert await _call(fn, i) == f"v:{i}"
        assert breaker.state == CircuitState.OPEN

        requests = len(backend.requests)
        assert await _call(fn, "next") == "v:next"
        assert len(backend.requests) == requests

    @pytest.mark.parametrize("fails", ["get_error", "set_error"])
    async def test_a_failed_call_records_one_failure_and_no_success(
        self, request, is_async, backend_cls, fails, live_breakers, monkeypatch
    ):
        backend = backend_cls()
        setattr(backend, fails, _transient)
        fn, _ = _decorate(request, is_async, backend)
        seen = _outcomes(live_breakers[0], monkeypatch)

        await _call(fn, 1)
        assert seen == ["_on_failure"]

        backend.down(None)
        await _call(fn, 2)  # the spy is live: a call that worked does record a success
        assert seen == ["_on_failure", "_on_success"]

    @pytest.mark.parametrize("fails", ["get_error", "set_error"])
    async def test_a_failed_call_still_fills_l1(self, request, is_async, backend_cls, fails, live_breakers):
        backend = backend_cls()
        setattr(backend, fails, _transient)
        fn, runs = _decorate(request, is_async, backend)

        assert [await _call(fn, 1) for _ in range(3)] == ["v:1"] * 3
        assert runs == [1]

    async def test_outage_then_recovery(self, request, is_async, backend_cls, live_breakers, clock):
        backend = backend_cls()
        backend.down()
        fn, runs = _decorate(request, is_async, backend, l1_enabled=False)  # so a repeat call is an L2 hit
        (breaker,) = live_breakers
        for i in range(_THRESHOLD):
            await _call(fn, i)
        assert breaker.state == CircuitState.OPEN

        clock.shift(_PAST_TIMEOUT)
        await _call(fn, "still-down")  # the probe fails: another cooldown
        assert breaker.state == CircuitState.OPEN

        backend.down(None)
        clock.shift(_PAST_TIMEOUT)
        for i in range(_PROBES):
            assert await _call(fn, f"probe-{i}") == f"v:probe-{i}"
        assert breaker.state == CircuitState.CLOSED

        ran = len(runs)
        assert await _call(fn, "probe-0") == "v:probe-0"
        assert len(runs) == ran


@pytest.mark.parametrize(("is_async", "backend_cls"), _PATHS)
class TestFailuresThatDoNotCount:
    @pytest.mark.parametrize(
        "make_error",
        [
            lambda: BackendError("value too large", error_type=BackendErrorType.PERMANENT),
            lambda: BackendError("bad credentials", error_type=BackendErrorType.AUTHENTICATION),
            lambda: LocalCapacityError("pool exhausted", error_type=BackendErrorType.TRANSIENT),
            lambda: RuntimeError("a backend that breaks the BackendError contract"),
        ],
        ids=["permanent", "authentication", "local-capacity", "not-a-backend-error"],
    )
    @pytest.mark.parametrize("fails", ["get_error", "set_error"])
    async def test_breaker_stays_closed(self, request, is_async, backend_cls, fails, make_error, live_breakers, monkeypatch):
        backend = backend_cls()
        setattr(backend, fails, make_error)
        fn, _ = _decorate(request, is_async, backend)
        (breaker,) = live_breakers
        seen = _outcomes(breaker, monkeypatch)

        for i in range(_THRESHOLD + 1):
            assert await _call(fn, i) == f"v:{i}"  # never raises
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)
        assert "_on_success" not in seen
        if fails == "get_error":
            assert backend.requests == ["get"] * (_THRESHOLD + 1)  # no write after a failed read, counted or not

    async def test_probe_gives_its_slot_back(self, request, is_async, backend_cls, live_breakers, clock):
        """Held, the slots would reject every call until the HALF_OPEN cycle expired."""
        backend = backend_cls()
        backend.set_error = lambda: BackendError("value too large", error_type=BackendErrorType.PERMANENT)
        fn, _ = _decorate(request, is_async, backend, l1_enabled=False)
        (breaker,) = live_breakers
        _trip(breaker)

        clock.shift(_PAST_TIMEOUT)
        for i in range(_PROBES + 2):
            await _call(fn, i)
        assert backend.requests.count("set") == _PROBES + 2  # every one was admitted
        assert breaker.state == CircuitState.HALF_OPEN

        backend.down(None)
        for i in range(_PROBES):
            await _call(fn, f"ok-{i}")
        assert breaker.state == CircuitState.CLOSED


class TestRealLocalFailures:
    """The same rule, with the error each component really raises."""

    @pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
    async def test_oversized_values(self, request, tmp_path, is_async, live_breakers):
        backend = FileBackend(FileBackendConfig(cache_dir=tmp_path, max_size_mb=2, max_value_mb=1))
        fn, _ = _decorate(request, is_async, backend, body=lambda x: bytes([x]) + _incompressible(), l1_enabled=False)
        (breaker,) = live_breakers

        for i in range(_THRESHOLD + 1):
            assert len(await _call(fn, i)) > 1024 * 1024
        assert not [p for p in tmp_path.rglob("*") if p.is_file() and p.stat().st_size > 1024]  # all were refused
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)

    @pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
    @pytest.mark.parametrize("blocking", [True, False], ids=["blocking-pool", "plain-pool"])
    @pytest.mark.parametrize("tenant_scoped", [True, False], ids=["tenant-scoped", "redis-backend"])
    async def test_exhausted_redis_pool(self, request, is_async, blocking, tenant_scoped, live_breakers, caplog):
        kwargs: dict[str, Any] = {"timeout": 0.01} if blocking else {}
        pool = (redis.BlockingConnectionPool if blocking else redis.ConnectionPool)(max_connections=1, **kwargs)
        if blocking:
            pool.pool.get()  # the one slot is checked out
        else:
            pool._created_connections = 1
        client = redis.Redis(connection_pool=pool)
        backend = PerRequestRedisBackend(client, "t") if tenant_scoped else RedisBackend(client_provider=_Provider(client))
        fn, _ = _decorate(request, is_async, backend)
        (breaker,) = live_breakers

        for i in range(_THRESHOLD + 1):
            assert await _call(fn, i) == f"v:{i}"
        assert "LocalCapacityError(transient)" in caplog.text
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)

    def test_exhausted_memcached_pool(self):
        pool = ObjectPool(lambda: SimpleNamespace(), max_size=1)
        pool.get()
        with pytest.raises(RuntimeError) as raised:
            pool.get()
        error = classify_memcached_error(raised.value, "get", "k")
        assert isinstance(error, LocalCapacityError)
        assert error.error_type is BackendErrorType.TRANSIENT

    @pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
    async def test_value_over_memcacheds_item_limit(self, request, is_async, live_breakers):
        backend = _Backend()
        backend.set_error = lambda: classify_memcached_error(MemcacheServerError(b"object too large for cache"), "set", "k")
        fn, _ = _decorate(request, is_async, backend)
        (breaker,) = live_breakers
        for i in range(_THRESHOLD + 1):
            await _call(fn, i)
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)

    def test_a_server_out_of_clients_is_a_backend_failure(self):
        """Redis refusing a connection at its own maxclients is not this process's pool."""
        error = classify_redis_error(redis.ConnectionError("max number of clients reached"))
        assert not isinstance(error, LocalCapacityError)

    def test_backpressure_rejection(self, request, live_breakers):
        """Calls turned away while other calls hold every permit say nothing about the backend."""
        gate = threading.Event()
        backend = _Backend()
        entered: list[str] = []
        real_get = backend.get

        def held_get(key: str) -> bytes | None:
            entered.append(key)
            gate.wait(10)
            return real_get(key)

        backend.get = held_get  # type: ignore[method-assign]
        fn, _ = _decorate(
            request, False, backend, backpressure=BackpressureConfig(max_concurrent_requests=1, queue_size=1, timeout=0.01)
        )
        (breaker,) = live_breakers
        with ThreadPoolExecutor(1) as pool:
            holder = pool.submit(fn, "holder")
            _until(lambda: bool(entered))
            for i in range(_THRESHOLD + 1):
                assert fn(i) == f"v:{i}"
            gate.set()
            assert holder.result(10) == "v:holder"
        assert len(entered) == 1  # the rest never reached the backend
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)


class _Provider(CacheClientProvider):
    def __init__(self, client: redis.Redis) -> None:
        self.client = client

    def get_sync_client(self) -> redis.Redis:
        return self.client

    async def get_async_client(self) -> Any:
        raise NotImplementedError


def _incompressible() -> bytes:
    import random

    return random.Random(0).randbytes(1024 * 1024 + 1)


@pytest.mark.parametrize(("is_async", "backend_cls"), _PATHS)
class TestOpenSkipsOnlyL2:
    @pytest.mark.parametrize("state", [CircuitState.OPEN, CircuitState.HALF_OPEN])
    async def test_sequential_calls_run_once(self, request, is_async, backend_cls, state, live_breakers, clock):
        backend = backend_cls()
        fn, runs = _decorate(request, is_async, backend)
        (breaker,) = live_breakers
        _trip(breaker)
        if state is CircuitState.HALF_OPEN:  # with its probe budget spent
            clock.shift(_PAST_TIMEOUT)
            for _ in range(breaker.config.half_open_requests):
                assert breaker.should_attempt_call()

        assert [await _call(fn, 1) for _ in range(10)] == ["v:1"] * 10
        assert runs == [1]
        assert backend.requests == []
        assert breaker.state is state

    @pytest.mark.parametrize("l1_enabled", [True, False], ids=["l1", "no-l1"])
    async def test_concurrent_calls_run_once(self, request, is_async, backend_cls, l1_enabled, live_breakers, monkeypatch):
        backend = backend_cls()
        runs: list[int] = []
        arrived = threading.Semaphore(0)
        fn: Callable[[int], Any]
        decorate = cache(ttl=300, namespace=f"bfail-{request.node.name}", backend=backend, l1_enabled=l1_enabled)

        if is_async:

            @decorate
            async def fn(x: int) -> dict[str, int]:
                runs.append(x)
                await asyncio.sleep(0.05)
                return {"x": x}

            (breaker,) = live_breakers
            _trip(breaker)
            results = await asyncio.gather(*(fn(1) for _ in range(10)))
        else:
            admit = CircuitBreaker.admit

            def counted(self: CircuitBreaker) -> int | None:
                arrived.release()
                return admit(self)

            monkeypatch.setattr(CircuitBreaker, "admit", counted)

            @decorate
            def fn(x: int) -> dict[str, int]:
                runs.append(x)
                for _ in range(10):  # every caller has been past the breaker
                    assert arrived.acquire(timeout=10)
                time.sleep(0.05)
                return {"x": x}

            (breaker,) = live_breakers
            _trip(breaker)
            with ThreadPoolExecutor(10) as pool:
                results = list(pool.map(fn, [1] * 10))

        assert results == [{"x": 1}] * 10
        assert runs == [1]
        assert len({id(r) for r in results}) == 10  # each caller decodes its own copy
        assert backend.requests == []
        assert breaker.state == CircuitState.OPEN

    async def test_invalidation_during_the_run_keeps_the_value_out_of_l1(self, request, is_async, backend_cls, live_breakers):
        def invalidate_once(x: int) -> Any:
            if len(runs) == 1:
                done = fn.invalidate_cache(x)  # type: ignore[attr-defined]
                return _after(done, f"v:{x}") if is_async else f"v:{x}"
            return f"v:{x}"

        async def _after(done: Any, value: str) -> str:
            await done
            return value

        fn, runs = _decorate(request, is_async, backend_cls(), body=invalidate_once)
        _trip(live_breakers[0])

        for _ in range(3):
            assert await _call(fn, 1) == "v:1"
        assert runs == [1, 1]  # the first run's value may predate the invalidation; the second's is cached

    async def test_functions_exception_propagates_with_no_backend_context(self, request, is_async, backend_cls, live_breakers):
        def fail(x: int) -> str:
            raise ValueError(x)

        backend = backend_cls()
        backend.down()
        fn, runs = _decorate(request, is_async, backend, body=fail)
        with pytest.raises(ValueError) as raised:
            await _call(fn, 1)
        assert raised.value.__context__ is None
        assert runs == [1]


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
class TestRealBackends:
    """The calls each shipped backend is really read and written through."""

    @pytest.mark.parametrize("fails", ["GET", "SET"])
    async def test_tenant_scoped_redis(self, request, is_async, fails, live_breakers, monkeypatch):
        """Its write and its key-registry entry go in one pipeline."""
        client = fakeredis.FakeRedis()
        sent: list[str] = []

        def send(real: Callable[..., Any], command: str) -> Callable[..., Any]:
            def sending(*args: Any, **kwargs: Any) -> Any:
                sent.append(command)
                if command == fails:
                    raise redis.ConnectionError("connection lost")
                return real(*args, **kwargs)

            return sending

        monkeypatch.setattr(client, "get", send(client.get, "GET"))
        monkeypatch.setattr(client, "pipeline", send(client.pipeline, "SET"))
        fn, _ = _decorate(request, is_async, PerRequestRedisBackend(client, "t"), distributed_lock=False)
        (breaker,) = live_breakers
        seen = _outcomes(breaker, monkeypatch)

        for i in range(_THRESHOLD + 1):
            assert await _call(fn, i) == f"v:{i}"
        assert sent == (["GET"] if fails == "GET" else ["GET", "SET"]) * _THRESHOLD
        assert seen == ["_on_failure"] * _THRESHOLD
        assert breaker.state == CircuitState.OPEN

    @pytest.mark.parametrize("fails", ["get_error", "set_error"])
    @pytest.mark.parametrize("make_error", [_transient, RuntimeError], ids=["backend-error", "not-a-backend-error"])
    async def test_freshness_reads(self, request, is_async, fails, make_error, live_breakers):
        """A stale-while-revalidate backend (CacheKit Cloud) is read through get_with_freshness."""
        backend = _SWRBackend()
        setattr(backend, fails, make_error)
        fn, _ = _decorate(request, is_async, backend, stale_ttl=300)
        (breaker,) = live_breakers
        for i in range(_THRESHOLD):
            assert await _call(fn, i) == f"v:{i}"
        assert backend.requests == (["get"] if fails == "get_error" else ["get", "set"]) * _THRESHOLD
        assert breaker.state == (CircuitState.OPEN if make_error is _transient else CircuitState.CLOSED)

    async def test_streamed_write(self, request, tmp_path, is_async, live_breakers, monkeypatch):
        """A sync Arrow write streams to the File backend and stays out of L1. OPEN, there is nowhere to stream
        it, so L1 takes it."""
        pa = pytest.importorskip("pyarrow")
        monkeypatch.setattr(FileBackend, "set_streaming", _raise_transient)
        monkeypatch.setattr(FileBackend, "set", _raise_transient)
        backend = FileBackend(FileBackendConfig(cache_dir=tmp_path))
        fn, runs = _decorate(request, is_async, backend, body=lambda x: pa.table({"x": [x]}), serializer="arrow")
        (breaker,) = live_breakers
        for i in range(_THRESHOLD):
            await _call(fn, i)
        assert breaker.state == CircuitState.OPEN

        runs.clear()
        for _ in range(2):
            await _call(fn, "x")
        assert runs == ["x"]

    async def test_refusals_from_a_healthy_redis(self, request, is_async, live_breakers):
        """A hand-built RedisBackend types what Redis refuses (OOM, WRONGTYPE) as the tenant-scoped one does."""
        client = fakeredis.FakeRedis()
        fn, runs = _decorate(request, is_async, RedisBackend(client_provider=_Provider(client)), l1_enabled=False)
        (breaker,) = live_breakers
        await _call(fn, "warm")

        def full(*_: Any, **__: Any) -> None:
            raise redis.exceptions.OutOfMemoryError("OOM command not allowed when used memory > 'maxmemory'")

        client.set = client.setex = full  # type: ignore[method-assign]
        for i in range(_THRESHOLD + 1):
            await _call(fn, i)
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)
        runs.clear()
        assert await _call(fn, "warm") == "v:warm"
        assert runs == []  # reads still work, so the warm key is still a hit

    @pytest.mark.parametrize("tenant_scoped", [True, False], ids=["tenant-scoped", "redis-backend"])
    async def test_key_redis_cannot_encode(self, request, is_async, tenant_scoped, live_breakers):
        """A lone surrogate is valid JSON input, so request text used as a key can hold one."""
        client = fakeredis.FakeRedis()
        backend = PerRequestRedisBackend(client, "t") if tenant_scoped else RedisBackend(client_provider=_Provider(client))
        fn, _ = _decorate(request, is_async, backend, key=lambda x: x)
        (breaker,) = live_breakers
        for i in range(_THRESHOLD + 1):
            x = f"\ud800{i}"
            assert await _call(fn, x) == f"v:{x}"
        assert (breaker.state, breaker.failure_count) == (CircuitState.CLOSED, 0)

    async def test_failure_leaves_the_callers_exception_alone(self, request, is_async):
        """A cached fallback called while handling another exception must not erase that one's traceback."""
        backend = _Backend()
        backend.down()
        fn, _ = _decorate(request, is_async, backend)
        try:
            int("not a number")
        except ValueError as exc:
            await _call(fn, 1)
            assert exc.__traceback__ is not None

    async def test_concurrent_streamed_values_share_one_run(self, request, tmp_path, is_async, live_breakers):
        pa = pytest.importorskip("pyarrow")
        calls = threading.Barrier(1 if is_async else 10)

        def body(x: int) -> Any:
            time.sleep(0.05)
            return pa.table({"x": [x]})

        fn, runs = _decorate(
            request, is_async, FileBackend(FileBackendConfig(cache_dir=tmp_path)), body=body, serializer="arrow"
        )
        _trip(live_breakers[0])
        if is_async:
            await asyncio.gather(*(fn(1) for _ in range(10)))
        else:

            def call() -> Any:
                calls.wait(10)
                return fn(1)

            with ThreadPoolExecutor(10) as pool:
                for future in [pool.submit(call) for _ in range(10)]:
                    future.result(10)
        assert runs == [1]

    @pytest.mark.parametrize("l1_enabled", [True, False], ids=["l1", "no-l1"])
    async def test_large_streamed_value_is_not_buffered_whole(self, request, tmp_path, is_async, l1_enabled, live_breakers):
        """Streaming exists to keep a large value out of memory. OPEN, it is given up past L1's largest entry."""
        if is_async:
            pytest.skip("an async write never streams: it is buffered whatever the breaker state")
        pa = pytest.importorskip("pyarrow")
        data = _incompressible()
        table = pa.table({"x": pa.array([data[i : i + 1024] for i in range(0, 1024 * 1024, 1024)])})
        fn, runs = _decorate(
            request,
            is_async,
            FileBackend(FileBackendConfig(cache_dir=tmp_path)),
            body=lambda x: table,
            serializer="arrow",
            l1=L1CacheConfig(enabled=l1_enabled, max_size_mb=1),  # so an entry holds at most 128 KiB
        )
        _trip(live_breakers[0])
        fn(0)  # imports and one-time state
        tracemalloc.start()
        try:
            assert fn(1) is table
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        assert peak < 512 * 1024
        assert runs == [0, 1]

    async def test_no_breaker(self, request, is_async):
        """With the breaker off, a failed read still ends the call's backend requests and fills L1."""
        backend = _Backend()
        backend.down()
        knobs = NestedCircuitBreakerConfig(enabled=False)
        fn, runs = _decorate(request, is_async, backend, circuit_breaker=knobs)
        for i in range(_THRESHOLD + 1):
            assert [await _call(fn, i) for _ in range(2)] == [f"v:{i}"] * 2
        assert backend.requests == ["get"] * (_THRESHOLD + 1)
        assert len(runs) == _THRESHOLD + 1


def _raise_transient(*_: Any, **__: Any) -> None:
    raise _transient()


class TestOpenWithOtherFeatures:
    @pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
    async def test_encrypted_value_goes_to_l1_as_ciphertext(self, is_async, live_breakers):
        runs: list[int] = []

        def body(x: int) -> str:
            runs.append(x)
            return "plaintext-marker"

        async def async_body(x: int) -> str:
            return body(x)

        namespace = f"bfail-secure-{is_async}"
        fn = cache.secure(
            master_key="a" * 64,  # pragma: allowlist secret
            single_tenant_mode=True,
            deployment_uuid="6ba7b810-9dad-11d1-80b4-00c04fd430c8",
            ttl=300,
            namespace=namespace,
            backend=_Backend(),
        )(async_body if is_async else body)
        _trip(live_breakers[0])

        assert [await _call(fn, 1) for _ in range(2)] == ["plaintext-marker"] * 2
        assert runs == [1]
        entries = [bytes(entry.value) for entry in get_l1_cache(namespace)._state.cache.values()]
        assert entries
        assert all(b"plaintext-marker" not in entry for entry in entries)

    @pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
    async def test_rejected_call_starts_no_invalidation_listener(self, request, is_async, live_breakers, monkeypatch):
        """Starting it connects to the backend, on the caller's path for a sync call."""
        started: list[Any] = []
        monkeypatch.setattr(invalidation, "listener_start_due", lambda _: True)
        monkeypatch.setattr(invalidation, "start_listener", started.append)
        backend = _Backend()
        fn, _ = _decorate(request, is_async, backend)
        _trip(live_breakers[0])
        await _call(fn, 1)
        assert started == []


class TestDoubleCheck:
    """An async miss re-reads L2 under the lock. That read failing ends the call's L2 use too."""

    @pytest.mark.parametrize("raises", [False, True], ids=["returns", "raises"])
    @pytest.mark.parametrize("grants", [True, False], ids=["lock-granted", "lock-timed-out"])
    async def test_failed_re_read_counts_once_and_writes_nothing(self, request, raises, grants, live_breakers, monkeypatch):
        backend = _LockingBackend()
        backend.grants = grants
        real_get = backend.get

        def get(key: str) -> bytes | None:
            if backend.requests:
                backend.get_error = _transient
            return real_get(key)

        backend.get = get  # type: ignore[method-assign]

        def body(x: int) -> str:
            if raises:
                raise ValueError(x)
            return "v"

        fn, runs = _decorate(request, True, backend, body=body)
        seen = _outcomes(live_breakers[0], monkeypatch)
        if raises:
            with pytest.raises(ValueError):
                await fn(1)
        else:
            assert [await fn(1), await fn(1)] == ["v", "v"]  # the second from L1
        assert runs == [1]
        assert backend.requests == ["get", "lock", "get"]
        assert seen == ["_on_failure"]


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
class TestWriteBehind:
    """A deferred write reports its call's outcome when it lands, under the cycle that admitted the call."""

    async def test_failed_deferred_writes_open_the_breaker(self, request, is_async, live_breakers, monkeypatch):
        backend = _Backend()
        backend.set_error = _transient
        fn, _ = _decorate(request, is_async, backend, write_behind=True)
        (breaker,) = live_breakers
        seen = _outcomes(breaker, monkeypatch)

        for i in range(_THRESHOLD):
            assert await _call(fn, i) == f"v:{i}"
        _until(lambda: len(seen) == _THRESHOLD)
        assert seen == ["_on_failure"] * _THRESHOLD
        assert breaker.state == CircuitState.OPEN

    async def test_landed_writes_close_it(self, request, is_async, live_breakers, clock):
        fn, _ = _decorate(request, is_async, _Backend(), write_behind=True)
        (breaker,) = live_breakers
        _trip(breaker)
        clock.shift(_PAST_TIMEOUT)
        for i in range(_PROBES):
            await _call(fn, i)
        _until(lambda: breaker.state == CircuitState.CLOSED)

    async def test_late_failure_leaves_a_later_cycle_alone(self, request, is_async, live_breakers, clock, monkeypatch):
        backend, gate = _Backend(), threading.Event()
        sending = threading.Event()

        def held_set(key: str, value: bytes, ttl: int | None = None) -> None:
            sending.set()
            gate.wait(10)
            raise _transient()

        backend.set = held_set  # type: ignore[method-assign]
        fn, _ = _decorate(request, is_async, backend, write_behind=True)
        (breaker,) = live_breakers
        seen = _outcomes(breaker, monkeypatch)
        await _call(fn, 1)  # admitted while CLOSED
        assert await asyncio.to_thread(sending.wait, 10)

        _trip(breaker)
        clock.shift(_PAST_TIMEOUT)
        assert breaker.should_attempt_call()
        seen.clear()
        gate.set()
        _until(lambda: seen == ["_on_failure"])
        assert breaker.state == CircuitState.HALF_OPEN

    async def test_discarded_write_gives_its_slot_back(self, request, is_async, live_breakers, clock, monkeypatch):
        backend, gate, sending = _Backend(), threading.Event(), threading.Semaphore(0)

        def held_set(key: str, value: bytes, ttl: int | None = None) -> None:
            sending.release()
            gate.wait(10)

        backend.set = held_set  # type: ignore[method-assign]
        monkeypatch.setattr("cachekit.decorators.write_behind.MAX_WORKERS", 1)
        knobs = NestedCircuitBreakerConfig(half_open_requests=5)
        fn, _ = _decorate(request, is_async, backend, write_behind=True, circuit_breaker=knobs)
        (breaker,) = live_breakers
        _trip(breaker)
        clock.shift(_PAST_TIMEOUT)
        try:
            await _call(fn, "sending")
            assert await asyncio.to_thread(sending.acquire, True, 10)
            await _call(fn, "queued")
            assert breaker._half_open_total_attempts == 2
            done = fn.invalidate_cache("queued")  # type: ignore[attr-defined]
            if is_async:
                await done
            assert breaker._half_open_total_attempts == 1
        finally:
            gate.set()


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
async def test_failed_revalidation_write_counts(request, is_async, live_breakers):
    """The stale hit is a success; the background write that follows it fails on its own."""
    backend = _SWRBackend()
    fn, _ = _decorate(request, is_async, backend, stale_ttl=300, l1_enabled=False)
    (breaker,) = live_breakers
    await _call(fn, 1)
    backend.set_error = _transient

    assert await _call(fn, 1) == "v:1"
    for _ in range(1000):
        if breaker.failure_count:
            break
        await asyncio.sleep(0.005)
    assert breaker.failure_count == 1


@pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
async def test_refused_revalidation_write_returns_no_slot(request, is_async, live_breakers, clock, monkeypatch):
    """The stale hit's success spent the slot. Returned as well, it would admit probes past the cycle's budget."""
    backend, refused = _SWRBackend(), threading.Event()
    fn, _ = _decorate(request, is_async, backend, stale_ttl=300, l1_enabled=False)
    (breaker,) = live_breakers
    await _call(fn, 1)

    def refuse() -> BackendError:
        refused.set()
        return BackendError("value too large", error_type=BackendErrorType.PERMANENT)

    backend.set_error = refuse
    _trip(breaker)
    clock.shift(_PAST_TIMEOUT)
    seen = _outcomes(breaker, monkeypatch)
    threads = set(threading.enumerate())
    tasks = asyncio.all_tasks()
    assert await _call(fn, 1) == "v:1"
    if is_async:
        await asyncio.gather(*(asyncio.all_tasks() - tasks))
    else:
        for thread in set(threading.enumerate()) - threads:
            if thread.name == "cachekit-swr-revalidate":
                thread.join(10)
    assert await asyncio.to_thread(refused.wait, 10)
    assert seen == ["_on_success"]
    assert breaker._half_open_total_attempts == 1


@pytest.mark.parametrize(("is_async", "backend_cls"), _PATHS)
@pytest.mark.parametrize("fails", ["get_error", "set_error"])
async def test_a_failure_leaves_no_reference_cycle(request, is_async, backend_cls, fails, live_breakers):
    """The error's traceback runs through frames that hold the payload: a cycle would keep it until the GC runs."""
    errors: list[weakref.ref[BackendError]] = []

    def make_error() -> BackendError:
        try:
            raise ConnectionError("refused")
        except ConnectionError as cause:
            error = _transient(original_exception=cause)
            error.__cause__ = cause
        errors.append(weakref.ref(error))
        return error

    backend = backend_cls()
    setattr(backend, fails, make_error)
    fn, _ = _decorate(request, is_async, backend)
    gc.collect()
    gc.disable()
    try:
        await _call(fn, 1)
        assert len(errors) == 1
        for _ in range(200):  # the executor thread that ran the request may hold its error a moment longer
            if errors[0]() is None:
                break
            await asyncio.sleep(0.005)
        assert errors[0]() is None
    finally:
        gc.enable()


class TestStandardCacheHandler:
    """Used on its own, the handler keeps degrading: only the decorator asks it to raise."""

    def test_degrades_by_default(self):
        backend = _Backend()
        backend.down()
        handler = StandardCacheHandler(backend)
        assert handler.get("k") is None
        assert handler.set("k", b"v", 60) is False

    def test_raises_the_failure_when_asked(self):
        backend = _Backend()
        backend.down()
        handler = StandardCacheHandler(backend, raise_failures=True)
        for call in (lambda: handler.get("k"), lambda: handler.set("k", b"v", 60)):
            with pytest.raises(BackendCallError) as raised:
                call()
            assert isinstance(raised.value.error, BackendError)
