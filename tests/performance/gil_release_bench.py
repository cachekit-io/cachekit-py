"""What releasing the GIL in ByteStorage costs and buys a decorated call, for two builds of the extension.

``ByteStorage`` releases the GIL only from ``GIL_RELEASE_MIN_BYTES`` uncompressed
(``rust/src/python_bindings.rs``). This harness is how that figure was chosen and how to check a new
one. It loads both builds into one process and swaps them under a running ``@cache`` function, L1 off,
over a local Redis, so a change in host load hits both alike. What the other threads do decides the
answer, so measure both kinds:

  cache:N  N more threads make the same cached call. Holding the GIL makes their calls take turns, so
           too high a threshold shows here as a higher p50 and a lower rate. Arms swap every 100 ms.
  busy:N   N threads run Python without pause. Releasing the GIL can cost a whole switch interval
           (5 ms) to get it back, so too low a threshold shows here in the storage call's mean and p99.
           Arms swap on every call. busy:0 is the single-threaded case.

Arms: ``base``, ``base2`` (the same build again: its deltas are the host's noise) and ``head``. Each
line gives one metric for base and the other arm, and the change with a bootstrap 95% CI over rounds
(a round is one block of each arm, in random order; consecutive rounds are grouped, at most 200
groups); ``*`` marks a CI that excludes 0. ``call`` is the decorated call and ``storage`` the
ByteStorage call inside it. A p99 from fewer than 2,000 calls is marked ``(few)``: treat it as
unknown. ``storage max`` for a size that holds the GIL is the longest that call kept every other
thread waiting.

Run from a checkout after ``uv sync``, with a Redis you can fill, over a Unix socket: on TCP loopback
Linux can drop part of a 1 MB set from a full receive queue, and the retries stall one call for seconds::

  redis-server --port 0 --unixsocket /tmp/gil.sock --save "" --maxmemory 256mb --maxmemory-policy allkeys-lru &
  REDIS_URL=unix:///tmp/gil.sock uv run python tests/performance/gil_release_bench.py \\
      --base ../base/src/cachekit/_rust_serializer.cpython-314-x86_64-linux-gnu.so \\
      --siblings cache:4 --op set --sizes 8191 16384 --seconds 20

Every call counts. A block stops starting calls at its deadline and lets the started ones finish before
the arm changes, so none spans two arms. Dropping the calls that did would drop slow ones first, and so
flatter both the p99 and the slower arm.

Manual: needs a GIL build. Repeat a run before trusting a lone ``*``: one in twenty is chance. A
shift of up to 3% in ``storage`` that is the same at every size is not evidence either: an unused
function added to one build moved it that much, because it moved the LZ4 loop within the binary.
"""

from __future__ import annotations

import argparse
import importlib.util
import itertools
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np

BLOCK_SECONDS = 0.1
MIN_CALLS_FOR_P99 = 2000
RESAMPLES = 400
MAX_GROUPS = 200
WORDS = (
    "trial sleep anxiety stress cortisol quality participants intervention control group baseline weeks "
    "significant reduction effect size interval systematic review bias risk outcome measure questionnaire"
).split()
now = time.perf_counter


class Timed:
    """A ByteStorage that logs the duration of each call, as the decorated call makes it."""

    def __init__(self, storage: Any, log: list[float]) -> None:
        self.storage, self.log = storage, log

    def store(self, *args: Any) -> bytes:
        start = now()
        result = self.storage.store(*args)
        self.log.append(now() - start)
        return result

    def retrieve_data(self, *args: Any) -> bytes:
        start = now()
        result = self.storage.retrieve_data(*args)
        self.log.append(now() - start)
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


class Block(NamedTuple):
    """One arm's turn: how long it took, and the durations of its calls in microseconds."""

    arm: str
    elapsed: float
    calls: np.ndarray
    storage: np.ndarray


def measure(
    fn: Callable[[int], object],
    op: str,
    kind: str,
    siblings: int,
    seconds: float,
    install: Callable[[str], None],
    arms: list[str],
    storage_log: list[float],
) -> list[Block]:
    """Run one size and return its blocks."""
    fresh = itertools.count(1000)
    call_log: list[float] = []
    stop: list[int] = []
    deadline = 0.0
    gate = threading.Barrier(siblings + 2, timeout=120)  # a caller that died breaks it, instead of hanging the run
    for key in range(siblings + 1):
        fn(key)

    def call(key: int) -> None:
        arg = key if op == "hit" else next(fresh)
        start = now()
        fn(arg)
        call_log.append(now() - start)

    def caller(key: int) -> None:
        while True:
            gate.wait()
            if stop:
                return
            while now() < deadline:
                call(key)
            gate.wait()

    if kind == "cache":
        threads = [threading.Thread(target=caller, args=(key,), daemon=True) for key in range(siblings + 1)]
    else:
        threads = [threading.Thread(target=spin, args=(stop,), daemon=True) for _ in range(siblings)]
    for thread in threads:
        thread.start()
    blocks: list[Block] = []
    rng = random.Random()
    end = now() + seconds
    while now() < end:
        for arm in rng.sample(arms, len(arms)):
            install(arm)
            call_log.clear()
            storage_log.clear()
            start = now()
            if kind == "cache":
                deadline = start + BLOCK_SECONDS
                gate.wait()  # starts the callers
                gate.wait()  # returns once each has finished its last call
            else:
                call(0)
            elapsed = now() - start
            if len(storage_log) != len(call_log):
                raise SystemExit(f"{len(call_log)} calls made {len(storage_log)} ByteStorage calls; expected one each")
            blocks.append(Block(arm, elapsed, np.array(call_log) * 1e6, np.array(storage_log) * 1e6))
    stop.append(1)
    if kind == "cache":
        gate.wait()
    for thread in threads:
        thread.join()
    return blocks


def report(label: str, blocks: list[Block]) -> None:
    def calls(group: list[Block]) -> np.ndarray:
        return np.concatenate([block.calls for block in group])

    def storage(group: list[Block]) -> np.ndarray:
        return np.concatenate([block.storage for block in group])

    metrics: dict[str, Callable[[list[Block]], float]] = {
        "call p50": lambda group: float(np.percentile(calls(group), 50)),
        "call p99": lambda group: float(np.percentile(calls(group), 99)),
        "calls/s": lambda group: len(calls(group)) / sum(block.elapsed for block in group),
        "storage mean": lambda group: float(storage(group).mean()),
        "storage p50": lambda group: float(np.percentile(storage(group), 50)),
        "storage p99": lambda group: float(np.percentile(storage(group), 99)),
    }
    rng = np.random.default_rng(1)
    base = [block for block in blocks if block.arm == "base"]
    # Resample runs of consecutive rounds, so slow drift widens the interval.
    groups = np.array_split(np.arange(len(base)), min(len(base), MAX_GROUPS))
    picks = [[i for g in rng.integers(len(groups), size=len(groups)) for i in groups[g]] for _ in range(RESAMPLES)]
    for arm in ("base2", "head"):
        other = [block for block in blocks if block.arm == arm]
        n = len(calls(other))
        for name, stat in metrics.items():
            was, is_now = stat(base), stat(other)
            deltas = [100 * (stat([other[i] for i in pick]) / stat([base[i] for i in pick]) - 1) for pick in picks]
            lo, hi = np.percentile(deltas, [2.5, 97.5])
            mark = ("*" if lo > 0 or hi < 0 else "") + (" (few)" if name.endswith("p99") and n < MIN_CALLS_FOR_P99 else "")
            change = 100 * (is_now / was - 1)
            print(
                f"{label} {arm:5} {name:12} n={n:6} {was:9.1f} -> {is_now:9.1f} {change:+7.1f}% [{lo:+7.1f}, {hi:+7.1f}]{mark}"
            )
        print(f"{label} {arm:5} storage max  {storage(other).max():.1f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--base", required=True, help="the base build's _rust_serializer extension file")
    parser.add_argument("--candidate", help="the candidate's extension file (default: the installed one)")
    parser.add_argument("--siblings", default="cache:1", help="cache:N or busy:N")
    parser.add_argument("--op", choices=("hit", "set"), default="hit")
    parser.add_argument("--kind", choices=("text", "bin"), default="text")
    parser.add_argument("--sizes", type=int, nargs="+", default=[1024, 8191, 8192, 65536])
    parser.add_argument("--seconds", type=float, default=15.0, help="per size")
    parser.add_argument("--raw", help="append each block to this file as a JSON line, to pool several processes")
    args = parser.parse_args()
    if not getattr(sys, "_is_gil_enabled", lambda: True)():
        raise SystemExit("the GIL is off: there is nothing to measure")
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        raise SystemExit("set REDIS_URL to a Redis this run can fill, for example unix:///tmp/gil.sock")

    import cachekit.serializers as serializers
    from cachekit import _rust_serializer, cache
    from cachekit.backends.redis import RedisBackend
    from cachekit.config.nested import L1CacheConfig

    log: list[float] = []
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
        blocks = measure(
            fn,
            args.op,
            kind,
            int(count),
            args.seconds,
            lambda arm: setattr(serializer, "_byte_storage", timed[arm]),
            list(timed),
            log,
        )
        primed = int(count) + 1
        expected = primed + (sum(len(block.calls) for block in blocks) if args.op == "set" else 0)
        if len(computed) != expected:
            raise SystemExit(
                f"{size}: {len(computed)} computes, expected {expected}: some calls did not take the {args.op} path"
            )
        if args.raw:
            with open(args.raw, "a", encoding="utf-8") as out:
                for block in blocks:
                    row = [args.siblings, args.op, args.kind, size, block.arm, round(block.elapsed, 6)]
                    out.write(json.dumps([*row, block.calls.round(1).tolist(), block.storage.round(2).tolist()]) + "\n")
        report(f"{args.siblings:8} {args.op} {args.kind:4} {size:8}", blocks)


if __name__ == "__main__":
    main()
