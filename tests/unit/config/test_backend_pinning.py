"""When a function without an explicit backend settles on one: at its first cached call, and only there.

An invalidation before that call uses the backend resolved at that moment without keeping it.
"""

from __future__ import annotations

import asyncio
import inspect
import itertools
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import MagicMock

import pytest

from cachekit import cache
from cachekit.backends.provider import BackendProviderInterface
from cachekit.config.decorator import set_default_backend
from cachekit.decorators.wrapper import InvalidationOutcome
from cachekit.di import DIContainer

_names = itertools.count()


class _DictBackend:
    """A backend over a dict. ``on_delete`` runs at the start of each delete or drain."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.fail_deletes = False
        self.on_delete: Callable[[], None] | None = None

    def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    def set(self, key: str, value: bytes, ttl: int | None = None, stale_ttl: int | None = None) -> None:
        self.store[key] = value

    def delete(self, key: str) -> bool:
        if self.on_delete is not None:
            self.on_delete()
        if self.fail_deletes:
            raise ConnectionError("down")
        self.deleted.append(key)
        return self.store.pop(key, None) is not None

    def exists(self, key: str) -> bool:
        return key in self.store

    def health_check(self) -> tuple[bool, dict[str, Any]]:
        return True, {}


class _TrackedBackend(_DictBackend):
    """A _DictBackend with a server-side key registry, as the tenant-scoped Redis backend keeps."""

    def __init__(self) -> None:
        super().__init__()
        self.registry: dict[str, set[str]] = {}

    def track_key(self, registry_id: str, key: str) -> None:
        self.registry.setdefault(registry_id, set()).add(key)

    def drain_tracked(self, registry_id: str, extra: Any) -> set[str]:
        if self.on_delete is not None:
            self.on_delete()
        keys = self.registry.pop(registry_id, set()) | set(extra)
        for key in keys:
            self.store.pop(key, None)
        return keys


class _BuiltBackend(_DictBackend):
    """Knows whether it was read before its build finished."""

    def __init__(self, ready: bool) -> None:
        super().__init__()
        self.ready = ready
        self.used_early = False

    def get(self, key: str) -> bytes | None:
        self.used_early |= not self.ready
        return super().get(key)


@pytest.fixture
def use_env(nothing_configured: MagicMock, monkeypatch: pytest.MonkeyPatch) -> Callable[[Callable[[], Any]], None]:
    """Configure the environment to name a backend, which the default provider gets from ``build()``."""

    def use(build: Callable[[], Any]) -> None:
        monkeypatch.setenv("REDIS_URL", "redis://configured.invalid:6379")
        nothing_configured.side_effect = lambda _self: build()

    return use


def _unique(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Keys and counters go by qualname, so no two tests may share one."""
    fn.__qualname__ = fn.__name__ = f"pin_{next(_names)}"
    return fn


def _counted(is_async: bool, **decorator: Any) -> tuple[Any, list[int]]:
    """A decorated x * 2, and the arguments it ran with."""
    runs: list[int] = []

    def sync_fn(x: int) -> int:
        runs.append(x)
        return x * 2

    async def async_fn(x: int) -> int:
        runs.append(x)
        return x * 2

    return cache(**decorator)(_unique(async_fn if is_async else sync_fn)), runs


async def _settle(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


both_paths = pytest.mark.parametrize("is_async", [False, True], ids=["sync", "async"])
both_forms = pytest.mark.parametrize("args", [(1,), ()], ids=["one-key", "whole-function"])
both_kinds = pytest.mark.parametrize("env_type", [_DictBackend, _TrackedBackend], ids=["plain", "registry"])


@pytest.mark.unit
class TestInvalidationDoesNotPin:
    @both_forms
    @both_paths
    async def test_default_set_after_an_invalidation_is_used(self, is_async: bool, args: tuple[int, ...], use_env: Any) -> None:
        env, chosen = _DictBackend(), _DictBackend()
        use_env(lambda: env)
        wrapped, runs = _counted(is_async, l1_enabled=False)  # L1 off: a repeat call can only hit the backend
        await _settle(wrapped.invalidate_cache(*args))
        set_default_backend(chosen)

        assert await _settle(wrapped(1)) == 2
        assert await _settle(wrapped(1)) == 2

        assert runs == [1]
        assert chosen.store
        assert not env.store

    @pytest.mark.parametrize("clear", ["invalidate_cache", "cache_clear"])
    @both_paths
    async def test_nothing_configured_at_the_invalidation(
        self, is_async: bool, clear: str, nothing_configured: MagicMock
    ) -> None:
        """It does not settle the function as L1-only either, and it builds no backend."""
        wrapped, runs = _counted(is_async, l1_enabled=False)
        await _settle(getattr(wrapped, clear)())
        nothing_configured.assert_not_called()
        chosen = _DictBackend()
        set_default_backend(chosen)

        await _settle(wrapped(1))
        await _settle(wrapped(1))

        assert runs == [1]
        assert chosen.store

    @both_kinds
    def test_it_clears_the_backend_resolved_at_that_moment(self, env_type: type[_DictBackend], use_env: Any) -> None:
        """Entries another process left: one key by its arguments, every key through a key registry."""
        env = env_type()
        use_env(lambda: env)
        fn = _unique(lambda x: x)
        cache(fn)(1)
        assert env.store

        fresh: Any = cache(fn)
        if env_type is _TrackedBackend:
            fresh.invalidate_cache()
        else:
            assert fresh.invalidate_cache(1) is InvalidationOutcome.SUCCEEDED
        assert not env.store

    def test_unresolvable_backend_reports_failed(self, use_env: Any) -> None:
        def refuse() -> None:
            raise ConnectionError("down")

        use_env(refuse)
        wrapped, _ = _counted(False)
        assert wrapped.invalidate_cache(1) is InvalidationOutcome.FAILED

    @both_forms
    def test_failed_delete_is_retried_by_a_whole_function_one(self, args: tuple[int, ...], use_env: Any) -> None:
        """An attempt that cannot even resolve a backend, in between, does not drop the retry."""
        env = _DictBackend()
        use_env(lambda: env)
        wrapped, _ = _counted(False)
        env.fail_deletes = True
        assert wrapped.invalidate_cache(1) is InvalidationOutcome.FAILED
        env.fail_deletes = False

        def refuse() -> None:
            raise ConnectionError("down")

        use_env(refuse)
        wrapped.invalidate_cache(*args)
        use_env(lambda: env)
        wrapped.invalidate_cache()
        assert len(env.deleted) == 1

    @both_forms
    @both_kinds
    def test_it_also_clears_a_backend_pinned_meanwhile(
        self, env_type: type[_DictBackend], args: tuple[int, ...], use_env: Any
    ) -> None:
        """A first call pins another backend while the invalidation deletes from the environment's, and reads an
        entry from before the invalidation there. Once the invalidation returns, no call is served that entry."""
        env, chosen = env_type(), _DictBackend()
        use_env(lambda: env)
        fn = _unique(lambda x: versions[x])
        versions = {1: "old", 2: "old"}
        cache(backend=chosen)(fn)(1)
        wrapped: Any = cache(fn)
        env.fail_deletes = True
        wrapped.invalidate_cache(1)  # tracked for retry, so a whole-function delete has a key to send
        env.fail_deletes = False

        def first_call() -> None:
            env.on_delete = None
            set_default_backend(chosen)
            assert wrapped(1) == "old"

        env.on_delete = first_call
        versions[1] = "new"
        outcome = wrapped.invalidate_cache(*args)
        assert outcome is (InvalidationOutcome.SUCCEEDED if args else None)
        assert not chosen.store
        assert wrapped(1) == "new"

    @both_forms
    def test_backend_pinned_while_it_resolves_keeps_its_other_records(self, args: tuple[int, ...], use_env: Any) -> None:
        """What a concurrent first call wrote stays tracked until deleted, wherever the invalidation started."""
        env, chosen = _DictBackend(), _DictBackend()
        wrapped, _ = _counted(False)

        def build() -> _DictBackend:
            set_default_backend(chosen)
            wrapped(1)
            wrapped(2)
            return env

        use_env(build)
        wrapped.invalidate_cache(*args)
        assert len(chosen.store) == (1 if args else 0)
        wrapped.invalidate_cache()
        assert not chosen.store

    @both_paths
    async def test_failure_on_either_backend_is_reported(self, is_async: bool, use_env: Any) -> None:
        env, chosen = _DictBackend(), _DictBackend()
        use_env(lambda: env)
        wrapped, _ = _counted(is_async)

        def first_call() -> None:
            env.on_delete = None
            set_default_backend(chosen)
            # Off the event loop in both cases: an async invalidation deletes in a worker thread.
            asyncio.run(wrapped(1)) if is_async else wrapped(1)

        env.on_delete, env.fail_deletes = first_call, True
        assert await _settle(wrapped.invalidate_cache(1)) is InvalidationOutcome.FAILED
        assert not chosen.store

    def test_a_provider_builds_one_backend_for_every_early_invalidation(self, nothing_configured: MagicMock) -> None:
        """A process that only invalidates never pins, and a provider may build a client per get_backend()."""
        built: list[_DictBackend] = []

        class _Provider(BackendProviderInterface):
            def get_backend(self) -> _DictBackend:
                built.append(_DictBackend())
                return built[-1]

        DIContainer()._singletons[BackendProviderInterface] = _Provider()
        wrapped, _ = _counted(False)
        for x in range(5):
            wrapped.invalidate_cache(x)
        assert len(built) == 1
        assert len(built[0].deleted) == 5

        chosen = _DictBackend()
        set_default_backend(chosen)
        wrapped.invalidate_cache(1)
        assert len(chosen.deleted) == 1  # the kept one never outranks a default


@pytest.mark.unit
class TestFirstCachedCallPins:
    def test_default_set_after_it_is_ignored(self, use_env: Any) -> None:
        env, late = _DictBackend(), _DictBackend()
        use_env(lambda: env)
        wrapped, runs = _counted(False, l1_enabled=False)
        wrapped(1)
        set_default_backend(late)
        wrapped(1)
        wrapped(2)
        assert runs == [1, 2]
        assert len(env.store) == 2
        assert not late.store

    @both_paths
    async def test_default_set_while_it_resolves_is_used(self, is_async: bool, use_env: Any) -> None:
        """Building the environment's backend can take a while (Redis is pinged)."""
        env, chosen = _DictBackend(), _DictBackend()

        def build() -> _DictBackend:
            set_default_backend(chosen)
            return env

        use_env(build)
        wrapped, _ = _counted(is_async)
        await _settle(wrapped(1))
        assert chosen.store
        assert not env.store

    @both_paths
    def test_racing_first_calls_and_default_settle_on_one_backend(self, is_async: bool, use_env: Any) -> None:
        """Every build returns another backend, so each racing call resolves its own: all must use one."""

        def call(wrapped: Any, x: int) -> int:
            return asyncio.run(wrapped(x)) if is_async else wrapped(x)

        for attempt in range(20):
            set_default_backend(None)
            chosen = _BuiltBackend(ready=True)
            backends = [chosen]

            def build(backends: list[_BuiltBackend] = backends) -> _BuiltBackend:
                backend = _BuiltBackend(ready=False)
                backends.append(backend)
                time.sleep(0.001 * len(backends))  # staggered: one call is using its backend when the next resolves
                backend.ready = True
                return backend

            use_env(build)
            wrapped, _ = _counted(is_async, l1_enabled=False)
            barrier = threading.Barrier(9)

            def first_call(x: int, wrapped: Any = wrapped, barrier: threading.Barrier = barrier) -> int:
                barrier.wait()
                return call(wrapped, x)

            def configure(chosen: Any = chosen, barrier: threading.Barrier = barrier, delay: float = attempt / 2000) -> None:
                barrier.wait()
                time.sleep(delay)  # across the attempts: before, among and after the builds
                set_default_backend(chosen)

            with ThreadPoolExecutor(9) as pool:
                calls = [pool.submit(first_call, x) for x in range(8)]
                pool.submit(configure).result()
                assert [c.result() for c in calls] == [x * 2 for x in range(8)]
            assert [len(b.store) for b in backends if b.store] == [8]  # the racing calls too, not only later ones

            for x in range(8, 12):
                call(wrapped, x)
            assert [len(b.store) for b in backends if b.store] == [12]
            assert not any(b.used_early for b in backends)
