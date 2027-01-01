"""What releasing the GIL in ByteStorage costs and buys a decorated call, for two builds of the extension.

``ByteStorage`` releases the GIL only from ``GIL_RELEASE_MIN_BYTES`` uncompressed
(``rust/src/python_bindings.rs``). This harness is how that figure was chosen and how to check a new
one. It loads both builds into one process and swaps them under a running ``@cache`` function, L1 off,
over a local Redis, so a change in host load hits both alike. What the other threads do decides the
answer, so measure both kinds:

  cache:N  N more threads make the same cached call. Holding the GIL makes their calls take turns, so
           too high a threshold shows here as a higher p50 and a lower rate. Arms swap every 40 ms.
  busy:N   N threads run Python without pause. Releasing the GIL can cost a whole switch interval
           (5 ms) to get it back, so too low a threshold shows here in the storage call's mean and p99.
           Arms swap on every call. busy:0 is the single-threaded case.

Arms: ``base``, ``base2`` (the same build again: its deltas are the host's noise) and ``head``. Each
line gives one metric for base and the other arm, and the change with a bootstrap 95% CI over rounds
(a round is one block of each arm, in random order; consecutive rounds are grouped, at most 200 groups); ``*`` marks a CI that excludes 0. ``call`` is the
decorated call and ``storage`` the ByteStorage call inside it. ``storage max`` for a size that holds
the GIL is the longest that call kept every other thread waiting.

Run from a checkout after ``uv sync``, with a Redis you can fill (give it a maxmemory and an LRU policy)::

  REDIS_URL=redis://127.0.0.1:6399/0 uv run python tests/performance/gil_release_bench.py \\
      --base ../base/src/cachekit/_rust_serializer.cpython-314-x86_64-linux-gnu.so \\
      --siblings cache:4 --op set --sizes 8191 16384 --seconds 20

Manual: needs a GIL build. Repeat a run before trusting a lone ``*``: one in twenty is chance. A
shift of up to 3% in ``storage`` that is the same at every size is not evidence either: an unused
function added to one build moved it that much, because it moved the LZ4 loop within the binary.
"""

from __future__ import annotations

import argparse
import bisect
import importlib.util
import itertools
import os
import random
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np
from large_payload_bench import WORDS

BLOCK_SECONDS = 0.04
RESAMPLES = 400
MAX_GROUPS = 200
now = time.perf_counter


class Timed:
    """A ByteStorage that logs (start, end) of each call, as the decorated call makes it."""

    def __init__(self, storage: Any, log: list[tuple[float, float]]) -> None:
        self.storage, self.log = storage, log

    def store(self, *args: Any) -> bytes:
        start = now()
        result = self.storage.store(*args)
        self.log.append((start, now()))
        return result

    def retrieve_data(self, *args: Any) -> bytes:
        start = now()
        result = self.storage.retrieve_data(*args)
        self.log.append((start, now()))
        return result


def load_storage(path: str, arm: str, directory: str) -> Any:
    """A ByteStorage from its own copy of the extension at ``path``.

    A copy per arm, because two arms on one file share its mapped code: that code then runs twice as
    often as the third arm's, stays warmer in cache, and reads as faster.
    """
    copy = shutil.copy(path, os.path.join(directory, f"{arm}.so"))
    spec = importlib.util.spec_from_file_location("_rust_serializer", copy)
    if spec is None or spec.loader is None:
        raise SystemExit(f"not an extension module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ByteStorage("msgpack")


def value(kind: str, size: int) -> object:
    """``size`` bytes as MessagePack or up to 161 fewer, never more: JSON-like text, or random bytes."""
    rng = random.Random(7)
    if kind == "bin":
        return rng.randbytes(max(size - 5, 0))
    text = ""
    while len(text) < size:
        text += rng.choice(WORDS) + " "
    chunks = (size - 5) // 162  # a 160-character str packs to 162 bytes, the list header to at most 5
    return [text[i * 160 : (i + 1) * 160] for i in range(chunks)] if chunks else text[: size - 5]


def spin(stop: list[int]) -> None:
    while not stop:
        for _ in range(200):
            pass


def measure(
    fn: Callable[[int], object],
    op: str,
    kind: str,
    siblings: int,
    seconds: float,
    install: Callable[[str], None],
    arms: list[str],
) -> tuple[list[tuple[str, float, float]], list[tuple[float, float]]]:
    """Run one size; returns (arm, start, end) per block and (start, end) per decorated call."""
    fresh = itertools.count(1000)
    blocks: list[tuple[str, float, float]] = []
    logs: list[list[tuple[float, float]]] = []
    stop: list[int] = []
    rng = random.Random()
    for key in range(siblings + 1):
        fn(key)

    def call(key: int, log: list[tuple[float, float]]) -> None:
        arg = key if op == "hit" else next(fresh)
        start = now()
        fn(arg)
        log.append((start, now()))

    def caller(key: int) -> None:
        log: list[tuple[float, float]] = []
        logs.append(log)
        while not stop:
            call(key, log)

    if kind == "cache":
        threads = [threading.Thread(target=caller, args=(key,)) for key in range(siblings + 1)]
    else:
        threads = [threading.Thread(target=spin, args=(stop,)) for _ in range(siblings)]
        logs.append([])
    for thread in threads:
        thread.start()
    end = now() + seconds
    while now() < end:
        for arm in rng.sample(arms, len(arms)):
            install(arm)
            start = now()
            if kind == "cache":
                time.sleep(BLOCK_SECONDS)
            else:
                call(0, logs[0])
            blocks.append((arm, start, now()))
    stop.append(1)
    for thread in threads:
        thread.join()
    return blocks, [span for log in logs for span in log]


def per_block(blocks: list[tuple[str, float, float]], spans: list[tuple[float, float]]) -> list[np.ndarray]:
    """Durations in microseconds by block; a span that crosses an arm swap is dropped."""
    starts = [start for _, start, _ in blocks]
    out: list[list[float]] = [[] for _ in blocks]
    for start, end in spans:
        i = bisect.bisect_right(starts, start) - 1
        if i >= 0 and end <= blocks[i][2]:
            out[i].append((end - start) * 1e6)
    return [np.array(block) for block in out]


def report(label: str, blocks: list[tuple[str, float, float]], calls: list[np.ndarray], storage: list[np.ndarray]) -> None:
    def arm_blocks(arm: str, data: list[np.ndarray]) -> list[np.ndarray]:
        return [data[i] for i, block in enumerate(blocks) if block[0] == arm]

    metrics = {
        "call p50": (calls, lambda v, rounds: np.percentile(v, 50)),
        "call p99": (calls, lambda v, rounds: np.percentile(v, 99)),
        "calls/block": (calls, lambda v, rounds: len(v) / rounds),
        "storage mean": (storage, lambda v, rounds: v.mean()),
        "storage p50": (storage, lambda v, rounds: np.percentile(v, 50)),
        "storage p99": (storage, lambda v, rounds: np.percentile(v, 99)),
    }
    rng = np.random.default_rng(1)
    for arm in ("base2", "head"):
        for name, (data, stat) in metrics.items():
            old, new = arm_blocks("base", data), arm_blocks(arm, data)
            rounds = len(old)
            a, b = stat(np.concatenate(old), rounds), stat(np.concatenate(new), rounds)
            # Resample runs of consecutive rounds, so slow drift widens the interval.
            spans = np.array_split(np.arange(rounds), min(rounds, MAX_GROUPS))
            old, new = ([np.concatenate([side[i] for i in span]) for span in spans] for side in (old, new))
            deltas = []
            for _ in range(RESAMPLES):
                pick = rng.integers(len(spans), size=len(spans))
                was = stat(np.concatenate([old[i] for i in pick]), rounds)
                deltas.append(100 * (stat(np.concatenate([new[i] for i in pick]), rounds) / was - 1))
            lo, hi = np.percentile(deltas, [2.5, 97.5])
            mark = "*" if lo > 0 or hi < 0 else ""
            n = sum(map(len, new))
            print(
                f"{label} {arm:5} {name:12} n={n:6} {a:9.1f} -> {b:9.1f} {100 * (b / a - 1):+7.1f}% [{lo:+7.1f}, {hi:+7.1f}]{mark}"
            )
        print(f"{label} {arm:5} storage max  {max(v.max() for v in arm_blocks(arm, storage) if len(v)):.1f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--base", required=True, help="the base build's _rust_serializer extension file")
    parser.add_argument("--candidate", help="the candidate's extension file (default: the installed one)")
    parser.add_argument("--siblings", default="cache:1", help="cache:N or busy:N")
    parser.add_argument("--op", choices=("hit", "set"), default="hit")
    parser.add_argument("--kind", choices=("text", "bin"), default="text")
    parser.add_argument("--sizes", type=int, nargs="+", default=[1024, 8191, 8192, 65536])
    parser.add_argument("--seconds", type=float, default=15.0, help="per size")
    args = parser.parse_args()
    if not getattr(sys, "_is_gil_enabled", lambda: True)():
        raise SystemExit("the GIL is off: there is nothing to measure")
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        raise SystemExit("set REDIS_URL to a Redis this run can fill, for example redis://127.0.0.1:6399/0")

    import cachekit.serializers as serializers
    from cachekit import _rust_serializer, cache
    from cachekit.backends.redis import RedisBackend
    from cachekit.config.nested import L1CacheConfig

    log: list[tuple[float, float]] = []
    candidate = args.candidate or _rust_serializer.__file__
    with tempfile.TemporaryDirectory() as directory:
        builds = {"base": args.base, "base2": args.base, "head": candidate}
        timed = {arm: Timed(load_storage(path, arm, directory), log) for arm, path in builds.items()}
    serializer: Any = serializers.get_serializer("default")
    kind, count = args.siblings.split(":")
    backend = RedisBackend(redis_url=redis_url)

    for size in args.sizes:
        payload = value(args.kind, size)
        computed: list[int] = []

        def body(key: int, payload: object = payload, computed: list[int] = computed) -> object:
            computed.append(key)
            return payload

        l1 = L1CacheConfig(enabled=False)
        fn = cache(backend=backend, ttl=3600, namespace=f"gil{os.getpid()}-{size}", l1=l1)(body)
        log.clear()
        blocks, calls = measure(
            fn,
            args.op,
            kind,
            int(count),
            args.seconds,
            lambda arm: setattr(serializer, "_byte_storage", timed[arm]),
            list(timed),
        )
        primed = int(count) + 1
        expected = primed if args.op == "hit" else primed + len(calls)
        if len(computed) != expected:
            raise SystemExit(
                f"{size}: {len(computed)} computes, expected {expected}: some calls did not take the {args.op} path"
            )
        if not log:
            raise SystemExit("the decorated function did not use the swapped ByteStorage")
        label = f"{args.siblings:8} {args.op} {args.kind:4} {size:8}"
        report(label, blocks, per_block(blocks, calls), per_block(blocks, log))


if __name__ == "__main__":
    main()
