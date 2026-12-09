"""Tests for `backend/sync/lww.py`: the last-writer-wins rule of `docs/sync.md`."""
from backend.sync.lww import merge_fields

NOW, SKEW = 1_000_000, 300_000


def merge(stored, incoming):
    return merge_fields(stored, incoming, NOW, SKEW)


def test_newer_wins():
    assert merge({"title": 100}, {"title": ("new", 101)}) == {"title": ("new", 101)}


def test_older_and_tie_keep_the_server_value():
    assert merge({"title": 100}, {"title": ("old", 99)}) == {}
    assert merge({"title": 100}, {"title": ("same", 100)}) == {}


def test_absent_stamp_counts_as_zero():
    assert merge({}, {"title": ("x", 1)}) == {"title": ("x", 1)}
    assert merge({}, {"title": ("x", 0)}) == {}  # not strictly greater than zero


def test_future_at_is_clamped_and_the_clamped_value_is_returned():
    assert merge({}, {"title": ("x", NOW + SKEW + 10_000)}) == {"title": ("x", NOW + SKEW)}


def test_clamped_write_loses_to_a_real_later_write():
    first = merge({}, {"title": ("future", NOW + 10 * SKEW)})
    stored = {"title": first["title"][1]}
    later = merge_fields(stored, {"title": ("real", NOW + SKEW + 1)}, NOW + 1, SKEW)  # a later request, a real later time
    assert later == {"title": ("real", NOW + SKEW + 1)}


def test_each_field_is_decided_alone():
    out = merge({"a": 10, "b": 10}, {"a": (1, 11), "b": (2, 9), "c": (3, 5)})
    assert out == {"a": (1, 11), "c": (3, 5)}


def test_null_stamp_is_zero():
    assert merge({"title": None}, {"title": ("x", 5)}) == {"title": ("x", 5)}
