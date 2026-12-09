import uuid

from backend.database.uuid7 import new_uuid7, is_uuid7


def test_format_and_bits():
    value = new_uuid7()
    assert is_uuid7(value)
    assert value == value.lower() and len(value) == 36
    assert value[14] == "7" and value[19] in "89ab"


def test_timestamp_round_trips():
    assert uuid.UUID(new_uuid7(1_700_000_000.123)).int >> 80 == 1_700_000_000_123


def test_ordering_follows_timestamp():
    values = [new_uuid7(1_700_000_000 + i) for i in range(50)]
    assert values == sorted(values)


def test_ten_thousand_values_are_unique():
    assert len({new_uuid7() for _ in range(10_000)}) == 10_000


def test_is_uuid7_rejects_other_values():
    assert not is_uuid7(str(uuid.uuid4()))
    assert not is_uuid7(new_uuid7().upper())
    assert not is_uuid7(None)
    assert not is_uuid7(123)
    assert not is_uuid7("")
    assert not is_uuid7(new_uuid7() + "\n")  # `$` would accept a trailing newline
