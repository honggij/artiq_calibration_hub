import math
import sqlite3

import numpy as np
import pytest

from calibration_hub.store import MAX_ARRAY_VALUES, Store


@pytest.fixture
def store(tmp_path):
    s = Store(str(tmp_path / "hub.sqlite"))
    yield s
    s.close()


def rows(store):
    return store.db.execute("SELECT key, time_exact, deleted, value IS NULL, description, rid"
                            " FROM changes ORDER BY id").fetchall()


def test_records_only_actual_changes(store):
    assert store.record("a", 1.0)
    assert not store.record("a", 1.0)
    assert store.record("a", 2.0)
    assert [h["value"] for h in store.history("a")] == [2.0, 1.0]


def test_deletion(store):
    assert not store.record("a", None, present=False)  # never stored: nothing to delete
    store.record("a", "x")
    assert store.record("a", None, present=False)
    assert not store.record("a", None, present=False)  # already deleted
    assert store.latest("a")[:2] == (False, None)
    assert store.record("a", "x")  # back again
    assert store.latest("a")[:2] == (True, "x")


def test_values_keep_their_type(store):
    store.record("nan", float("nan"))
    store.record("small", np.arange(3))
    store.record("dict", {"b": [1, 2]})
    assert math.isnan(store.latest("nan")[1])
    assert np.array_equal(store.latest("small")[1], [0, 1, 2])
    assert store.latest("dict")[1] == {"b": [1, 2]}
    assert not store.record("nan", float("nan"))  # NaN is the same value as NaN here


def test_large_arrays_are_kept_by_digest_only(store):
    image = np.zeros((64, 64), dtype=np.uint16)
    assert image.size > MAX_ARRAY_VALUES
    store.record("image", image)
    assert not store.record("image", image.copy())  # same content
    image[3, 4] = 1
    assert store.record("image", image)  # changed content is still noticed
    assert rows(store) == [("image", 1, 0, 1, "array uint16 64×64", None)] * 2
    assert store.latest("image")[:2] == (True, None)


def test_rid_of_calibration_records(store):
    store.record("cal", '{"value": 1.0, "rid": 41771}')
    store.record("other", '{"rid": "not an int"}')
    store.record("text", "plain")
    assert [r[5] for r in rows(store)] == [41771, None, None]


def test_previous(store):
    assert store.previous("a") is None
    store.record("a", "A")
    assert store.previous("a") is None
    store.record("a", "B")
    store.record("a", "A")
    assert store.previous("a") == "B"  # A, B, A: before the last change it was B
    store.record("a", None, present=False)
    assert store.previous("a") == "A"  # the deleted value
    store.record("a", "A")
    assert store.previous("a") == "B"  # most recent value that differs from A


def test_sync_records_differences_with_unknown_time(store):
    store.record("same", 1)
    store.record("changed", 1)
    store.record("gone", 1)
    written = store.sync({"same": 1, "changed": 2, "new": 3}, now=1000.0)
    assert sorted(written) == ["changed", "gone", "new"]
    unknown = store.db.execute("SELECT key, deleted, time FROM changes WHERE time_exact = 0 ORDER BY key").fetchall()
    assert unknown == [("changed", 0, 1000.0), ("gone", 1, 1000.0), ("new", 0, 1000.0)]
    assert store.sync({"same": 1, "changed": 2, "new": 3}) == []


def test_survives_reopening(tmp_path):
    path = str(tmp_path / "hub.sqlite")
    first = Store(path)
    first.record("a", "A")
    first.record("b", 1)
    first.record("b", None, present=False)
    first.close()
    second = Store(path)
    assert not second.record("a", "A")  # knows the last stored values
    assert not second.record("b", None, present=False)
    assert second.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    second.close()


def test_refuses_an_unknown_schema_version(tmp_path):
    path = str(tmp_path / "hub.sqlite")
    sqlite3.connect(path).execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="schema version 99"):
        Store(path)
