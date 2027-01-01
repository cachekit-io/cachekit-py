"""ByteStorage releases the GIL from 8 KiB uncompressed (``GIL_RELEASE_MIN_BYTES``), and not below it.

Proof technique: the switch interval is set so long that the main thread never loses the GIL unless
it gives it up. A waiting thread can then count only if a call released the GIL, so below the
threshold the count is exactly zero. Above it, each test repeats the call until the waiter has run.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Iterator

import pytest

from cachekit._rust_serializer import ByteStorage

THRESHOLD = 8 * 1024
RELEASE_DEADLINE_SECONDS = 20.0

pytestmark = pytest.mark.skipif(
    not getattr(sys, "_is_gil_enabled", lambda: True)(), reason="no GIL to hold: every call detaches"
)


@pytest.fixture
def waiter_ran() -> Iterator[Callable[[], int]]:
    """A thread that always wants the GIL; returns how often it has got it."""
    ticks = [0]
    stop = threading.Event()

    def wait_for_gil() -> None:
        while not stop.is_set():
            ticks[0] += 1
            time.sleep(0)  # gives the GIL back at once, then queues for it again

    interval = sys.getswitchinterval()
    thread = threading.Thread(target=wait_for_gil, daemon=True)
    thread.start()
    while not ticks[0]:
        time.sleep(0.001)
    sys.setswitchinterval(1000)
    time.sleep(0.02)  # the waiter may still be queued on the old interval, which would force one release
    try:
        yield lambda: ticks[0]
    finally:
        sys.setswitchinterval(interval)
        stop.set()
        thread.join(timeout=5)


def _calls(payload: bytes) -> dict[str, Callable[[], object]]:
    storage = ByteStorage("msgpack")
    envelope = bytes(storage.store(payload, None))
    return {
        "store": lambda: storage.store(payload, None),
        "retrieve": lambda: storage.retrieve(envelope),
        "retrieve_data": lambda: storage.retrieve_data(envelope),
    }


def _releases(call: Callable[[], object], waiter_ran: Callable[[], int]) -> bool:
    """Whether the waiter ever ran during `call`; gives up after the deadline."""
    deadline = time.monotonic() + RELEASE_DEADLINE_SECONDS
    before = waiter_ran()
    while time.monotonic() < deadline:
        call()
        if waiter_ran() != before:
            return True
    return False


@pytest.mark.parametrize("op", ["store", "retrieve", "retrieve_data"])
# One size per width original_size is encoded at (fixint, uint8, uint16), and the last size held.
@pytest.mark.parametrize("size", [0, 100, 200, THRESHOLD - 1])
def test_holds_the_gil_below_the_threshold(op: str, size: int, waiter_ran: Callable[[], int]) -> None:
    call = _calls(b"a" * size)[op]
    before = waiter_ran()
    for _ in range(2000):
        call()
    assert waiter_ran() == before, f"{op} released the GIL for {size} bytes"


@pytest.mark.parametrize("op", ["store", "retrieve", "retrieve_data"])
def test_releases_the_gil_at_the_threshold(op: str, waiter_ran: Callable[[], int]) -> None:
    assert _releases(_calls(b"a" * THRESHOLD)[op], waiter_ran), f"{op} held the GIL for {THRESHOLD} bytes"


@pytest.mark.parametrize("op", ["retrieve", "retrieve_data"])
def test_reads_are_sized_by_what_the_envelope_expands_to(op: str, waiter_ran: Callable[[], int]) -> None:
    """1 MiB of one byte travels in an envelope of about 4 KB: well under the threshold."""
    payload = b"a" * (1024 * 1024)
    assert len(bytes(ByteStorage("msgpack").store(payload, None))) < THRESHOLD
    assert _releases(_calls(payload)[op], waiter_ran), f"{op} held the GIL while a small envelope expanded to 1 MiB"


def test_unreadable_envelope_releases_the_gil(waiter_ran: Callable[[], int]) -> None:
    """An envelope in the legacy int-array shape still decodes, and its size is not read, so it releases."""
    import msgpack

    storage = ByteStorage("msgpack")
    payload = b"a" * (1024 * 1024)
    compressed, checksum, size, fmt = msgpack.unpackb(bytes(storage.store(payload, None)))
    legacy = msgpack.packb([list(compressed), checksum, size, fmt])
    assert storage.retrieve(legacy) == (payload, "msgpack")
    assert _releases(lambda: storage.retrieve(legacy), waiter_ran)
