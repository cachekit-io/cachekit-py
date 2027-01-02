"""The temporal markers the Rust decode revives itself (``temporal`` in ``rust/src/msgpack_decode.rs``), against the hooks.

A datetime, date or time is stored as a marker map, ``{"__datetime__": True, "value": "<ISO-8601>"}``, which each
reader's Python hook turns back into the value. For a map in the exact bytes a cachekit writer emits, the decode
calls ``fromisoformat`` itself and the hook never runs. The three hooks differ on every other map (a truthy flag
against ``is True``, a third key, a missing or non-str value), so the decode still hands those to the hook. These
tests hold each reader to the decode that runs its hook on every map: same value and type, or same exception class,
message and cause.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

import msgpack
import pytest

import cachekit.interop as interop
from cachekit._rust_serializer import unpackb_auto, unpackb_interop, unpackb_standard
from cachekit.serializers.auto_serializer import _auto_default
from cachekit.serializers.base import MSGPACK_MAX_NESTING
from cachekit.serializers.standard_serializer import _standard_default
from tests.unit import test_standard_decode as standard
from tests.unit.test_auto_interop_decode import auto_reference, auto_rust, interop_rust, interop_rust_reference, outcome

pytestmark = pytest.mark.unit

READERS = {
    "standard": (standard.rust, standard.reference),
    "auto": (auto_rust, auto_reference),
    "interop": (interop_rust, interop_rust_reference),
}
_EAST = timezone(timedelta(hours=5, minutes=30, seconds=15, microseconds=7))
TEMPORALS = [
    datetime(2024, 1, 15),
    datetime(2024, 1, 15, 1, 2, 3, tzinfo=UTC),
    datetime(2024, 1, 15, 1, 2, 3, 999_999),
    datetime(2024, 1, 15, 1, 2, 3, 999_999, tzinfo=UTC),  # 32 characters: the first length packed as a str8
    datetime(9999, 12, 31, 23, 59, 59, 999_999, tzinfo=_EAST),  # the longest isoformat() there is
    datetime.min,
    date(2024, 2, 29),
    date.min,
    time(12, 30),
    time(1, 2, 3, 4, tzinfo=_EAST),
    time.min,
]
KEYS = ("__datetime__", "__date__", "__time__")


@pytest.fixture(params=READERS)
def assert_same(request: pytest.FixtureRequest) -> Callable[[bytes], tuple[Any, ...]]:
    """Checks one reader against its hook on a document, and returns what both did."""
    rust, reference = READERS[request.param]

    def check(data: bytes) -> tuple[Any, ...]:
        was = outcome(reference, data, message=True)
        if was[0] == "raised":  # the decode has always named a refused map key's class without its module
            was = (*was[:2], re.sub(r"^datetime\.(?=\w+ is not allowed for map key)", "", was[2]), was[3])
        assert outcome(rust, data, message=True) == was, data.hex()
        return was

    return check


@pytest.mark.parametrize("value", TEMPORALS, ids=repr)
def test_a_written_temporal_is_revived_without_the_hook(value: Any) -> None:
    """Each writer's own bytes, at the top, in an array and in a map: were a writer to change its form, the values
    would still be right, through the hook, and only the saving would be gone."""

    def never(obj: object) -> Any:
        raise AssertionError(f"the hook ran on {obj!r}")

    def packed(doc: object, default: Callable[[Any], Any]) -> bytes:
        return msgpack.packb(doc, use_bin_type=True, strict_types=True, default=default)

    for doc in (value, [value, value], {"at": value, "n": 1}):
        for back in (
            unpackb_standard(packed(doc, _standard_default), MSGPACK_MAX_NESTING, never),
            unpackb_auto(packed(doc, _auto_default), MSGPACK_MAX_NESTING, never),
            unpackb_interop(interop.encode_interop_value(doc), MSGPACK_MAX_NESTING, never, never),
        ):
            assert repr(back) == repr(doc)  # repr: the class and the offset, which == can miss


# What a marker's value slot can hold, as MessagePack. Every str form of one text reads alike, though only the
# shortest is the writer's.
_TEXT = b"2024-01-15"
VALUE_DOCS = {
    "datetime": msgpack.packb("2024-01-15T01:02:03.000004+00:00"),
    "date": msgpack.packb("2024-01-15"),
    "time": msgpack.packb("12:30:00+05:30"),
    "basic format": msgpack.packb("20240115"),
    "Z suffix": msgpack.packb("2024-01-15T01:02:03Z"),
    "empty": b"\xa0",
    "unparseable": msgpack.packb("yesterday"),
    "out of range": msgpack.packb("2024-13-45"),
    "a NUL": msgpack.packb("2024-01\x0015"),
    "31 characters": msgpack.packb("x" * 31),
    "255 characters": msgpack.packb("é" * 127 + "x"),
    "256 characters": msgpack.packb("x" * 256),
    "invalid UTF-8": b"\xa2\xff\xfe",
    "lone surrogate": b"\xa3\xed\xa0\x80",
    "str8": b"\xd9\x0a" + _TEXT,
    "str16": b"\xda\x00\x0a" + _TEXT,
    "str32": b"\xdb\x00\x00\x00\x0a" + _TEXT,
    "bin": b"\xc4\x0a" + _TEXT,
    "nil": b"\xc0",
    "int": b"\x07",
    "array": b"\x91\x01",
    "map": b"\x80",
    "a marker": b"\x82\xa8__date__\xc3\xa5value\xaa" + _TEXT,
}


def _key(key: str) -> bytes:
    return msgpack.packb(key)


@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("value", VALUE_DOCS.values(), ids=VALUE_DOCS)
def test_every_value_reads_as_the_hook_reads_it(assert_same: Callable[[bytes], Any], key: str, value: bytes) -> None:
    marker = b"\x82" + _key(key) + b"\xc3\xa5value" + value
    for doc in (
        marker,
        b"\x92" + marker + b"\x01",
        b"\x81" + marker + b"\x01",  # as a map key
        marker + b"\xc0",  # trailing bytes
        b"\x92" + marker + b"\xdd\xff\xff\xff\xff",  # a bound broken after it wins over its own error
        *(marker[:cut] for cut in range(len(marker))),
    ):
        assert_same(doc)


@pytest.mark.parametrize("key", KEYS)
def test_every_look_alike_reads_as_the_hook_reads_it(assert_same: Callable[[bytes], Any], key: str) -> None:
    k, v = _key(key), b"\xa5value"
    iso = msgpack.packb({"__datetime__": "2024-01-15T01:02:03", "__date__": "2024-01-15", "__time__": "01:02:03"}[key])
    flags = [b"\xc2", b"\xc0", b"\x00", b"\x01", b"\xa0", b"\xa1y", b"\x90", b"\x91\x00", b"\xcb\x7f\xf8" + bytes(6)]
    look_alikes = [
        *(b"\x82" + k + flag + v + iso for flag in flags),
        b"\x82" + v + iso + k + b"\xc3",  # the other order
        b"\xde\x00\x02" + k + b"\xc3" + v + iso,  # map16 and map32 headers
        b"\xdf\x00\x00\x00\x02" + k + b"\xc3" + v + iso,
        b"\x82\xd9" + bytes([len(key)]) + k[1:] + b"\xc3" + v + iso,  # a str8 key
        b"\x82\xc4" + bytes([len(key)]) + k[1:] + b"\xc3" + v + iso,  # a bin key
        b"\x82" + k + b"\xc3\xc4\x05value" + iso,
        b"\x82" + k + b"\xc3\xa5valve" + iso,
        b"\x82" + k + b"\xc3" + k + b"\xc3",
        b"\x81" + k + b"\xc3",
        b"\x83" + k + b"\xc3" + v + iso + b"\xa1x\x01",
        b"\x83" + k + b"\xc3" + v + iso + b"\x01\x01",
        b"\x83" + k + b"\xc3" + v + iso + v + iso,  # a repeated key: three pairs, two keys
        *(b"\x83" + k + b"\xc3" + _key(other) + b"\xc3" + v + iso for other in KEYS),
    ]
    for doc in look_alikes:
        assert_same(doc)
        assert_same(b"\x91" + doc)


@pytest.mark.parametrize("header", [b"\xde\x00\x02", b"\xdf\x00\x00\x00\x02"], ids=["map16", "map32"])
def test_a_form_no_writer_emits_goes_to_the_hook(header: bytes) -> None:
    seen: list[object] = []
    doc = header + b"\xa8__date__\xc3\xa5value\xaa" + _TEXT
    unpackb_standard(doc, MSGPACK_MAX_NESTING, seen.append)
    unpackb_auto(doc, MSGPACK_MAX_NESTING, seen.append)
    unpackb_interop(doc, MSGPACK_MAX_NESTING, seen.append, seen.append)
    assert seen == [{"__date__": True, "value": "2024-01-15"}] * 3


def test_the_bounds_hold_at_a_marker(assert_same: Callable[[bytes], Any]) -> None:
    """The decode checks a marker map's bounds once, where the walk checks each of its elements."""
    marker = b"\x82\xa8__date__\xc3\xa5value\xaa" + _TEXT
    nested = b"\x91" * (MSGPACK_MAX_NESTING - 1)
    for rust, _ in READERS.values():
        value, depth = rust(nested + marker), 0
        while isinstance(value, list):  # iteratively: repr and == recurse past the recursion limit
            depth, value = depth + 1, value[0]
        assert (depth, value) == (MSGPACK_MAX_NESTING - 1, date(2024, 1, 15))
    kind, error, message, _ = assert_same(nested + b"\x91" + marker)
    assert (kind, error) == ("raised", ValueError) and message.endswith(f"nests deeper than {MSGPACK_MAX_NESTING} levels")
    # An array claiming `owed` elements after the marker, with `left` bytes to back them.
    for owed in range(5):
        for left in range(5):
            was = assert_same(bytes([0x91 + owed]) + marker + b"\xc0" * left)
            assert was[0] == {-1: "raised", 0: "value", 1: "extra"}[(left > owed) - (left < owed)]
