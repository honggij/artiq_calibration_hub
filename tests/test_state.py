import numpy as np

from calibration_hub.state import DatasetState, changed_key

KEY = "calibration.1762.upper0.line_offset"
OTHER = "calibration.1762.lower1.pi_time"


def make_state(struct):
    state = DatasetState([KEY, OTHER])
    calls = []
    state.listeners.append(calls.append)
    state.apply({"action": "init", "struct": struct})
    return state, calls


def setitem(key, value, persist=True):
    return {"action": "setitem", "path": [], "key": key, "value": (persist, value)}


def test_init_reads_watched_keys_and_the_other_persistent_ones():
    image = np.zeros((2, 2))
    state, calls = make_state({KEY: (True, "a"), "cmos_background_image": (True, image), "scan_x": (False, 1.0)})
    assert state.connected
    assert state.current == {KEY: "a", OTHER: None}
    assert state.previous == {KEY: None, OTHER: None}
    assert state.raw == {"cmos_background_image": image}
    assert calls == [[KEY, "cmos_background_image"]]


def test_new_value_keeps_the_previous_one():
    state, calls = make_state({KEY: (True, "a")})
    state.apply(setitem(KEY, "b"))
    assert state.current[KEY] == "b"
    assert state.previous[KEY] == "a"
    assert calls[-1] == [KEY]
    state.apply(setitem(KEY, "c"))
    assert state.previous[KEY] == "b"


def test_first_save_has_no_previous():
    state, calls = make_state({})
    state.apply(setitem(OTHER, "x"))
    assert state.current[OTHER] == "x"
    assert state.previous[OTHER] is None
    assert calls == [[], [OTHER]]


def test_same_value_again_is_not_a_change():
    state, calls = make_state({KEY: (True, "a")})
    state.apply(setitem(KEY, "a"))
    assert calls == [[KEY], []]
    assert state.previous[KEY] is None


def test_unwatched_keys_do_not_notify():
    state, calls = make_state({})
    state.apply(setitem("scan_x", np.arange(3), persist=False))
    state.apply({"action": "setitem", "path": ["scan_x", 1], "key": 0, "value": 5})
    assert calls == [[]]
    assert state.datasets["scan_x"][1][0] == 5


def test_delete_shows_not_saved_and_keeps_the_value_as_previous():
    state, calls = make_state({KEY: (True, "a")})
    state.apply({"action": "delitem", "path": [], "key": KEY})
    assert state.current[KEY] is None
    assert state.previous[KEY] == "a"
    assert calls[-1] == [KEY]


def test_reconnect_reports_what_changed_while_away():
    state, calls = make_state({KEY: (True, "a"), OTHER: (True, "x")})
    state.disconnected()
    assert not state.connected
    assert calls[-1] == []
    assert state.current[KEY] == "a"  # last known values stay
    state.apply({"action": "init", "struct": {KEY: (True, "b"), OTHER: (True, "x")}})
    assert state.connected
    assert calls[-1] == [KEY]
    assert state.previous[KEY] == "a"


def test_changed_key():
    assert changed_key({"action": "setitem", "path": [], "key": KEY, "value": (True, "a")}) == KEY
    assert changed_key({"action": "delitem", "path": [], "key": KEY}) == KEY
    assert changed_key({"action": "setitem", "path": [KEY, 1], "key": 3, "value": 0}) == KEY


# The raw section: persistent datasets that aren't watched

def test_raw_follows_persistent_datasets_only():
    state, calls = make_state({})
    state.apply(setitem("system.dax_x", 3))
    assert state.raw == {"system.dax_x": 3}
    assert calls[-1] == ["system.dax_x"]
    state.apply(setitem("scan_y", 1.0, persist=False))
    assert "scan_y" not in state.raw
    assert calls[-1] == ["system.dax_x"]  # no notification for a broadcast dataset


def test_raw_delete_and_persist_flag_change():
    state, calls = make_state({"a": (True, 1), "b": (True, 2)})
    state.apply({"action": "delitem", "path": [], "key": "a"})
    assert state.raw == {"b": 2}
    assert calls[-1] == ["a"]
    state.apply(setitem("b", 2, persist=False))  # no longer persistent: leaves the raw section
    assert state.raw == {}
    assert calls[-1] == ["b"]


def test_raw_in_place_mutation_notifies():
    state, calls = make_state({"cal_array": (True, np.arange(3))})
    state.apply({"action": "setitem", "path": ["cal_array", 1], "key": 0, "value": 7})
    assert state.raw["cal_array"][0] == 7
    assert calls[-1] == ["cal_array"]


def test_raw_reconnect_reports_only_what_changed():
    state, calls = make_state({"a": (True, 1), "b": (True, "x"), "c": (True, float("nan"))})
    state.disconnected()
    state.apply({"action": "init", "struct": {"a": (True, 1), "b": (True, "y"), "c": (True, float("nan")),
                                              "d": (True, 0.5)}})
    assert calls[-1] == ["b", "d"]
    state.apply({"action": "init", "struct": {"a": (True, 1)}})
    assert calls[-1] == ["b", "c", "d"]
    assert state.raw == {"a": 1}


# With a changes table

from calibration_hub.store import Store


def stored_state(path):
    state = DatasetState([KEY, OTHER], Store(str(path)))
    calls = []
    state.listeners.append(calls.append)
    return state, calls


def test_previous_survives_a_restart_of_the_hub(tmp_path):
    path = tmp_path / "hub.sqlite"
    state, _ = stored_state(path)
    state.apply({"action": "init", "struct": {KEY: (True, "a")}})
    state.apply(setitem(KEY, "b"))
    state.store.close()

    state, calls = stored_state(path)  # restarted; the master hasn't answered yet
    assert not state.connected
    assert state.current[KEY] == "b"  # last known value, shown as "master offline"
    assert state.previous[KEY] == "a"
    state.apply({"action": "init", "struct": {KEY: (True, "b")}})
    assert calls == [[]]  # nothing changed
    assert state.previous[KEY] == "a"


def test_change_while_the_hub_was_down(tmp_path):
    path = tmp_path / "hub.sqlite"
    state, _ = stored_state(path)
    state.apply({"action": "init", "struct": {KEY: (True, "a"), "dax": (True, 1)}})
    state.store.close()

    state, calls = stored_state(path)
    state.apply({"action": "init", "struct": {KEY: (True, "c")}})
    assert calls == [[KEY]]
    assert state.previous[KEY] == "a"
    newest = state.store.history(KEY)[0]
    assert newest["value"] == "c" and newest["time_exact"] is False
    assert state.store.history("dax")[0]["deleted"] is True


def test_only_tracked_datasets_are_stored(tmp_path):
    state, calls = stored_state(tmp_path / "hub.sqlite")
    state.apply({"action": "init", "struct": {}})
    state.apply(setitem("scan_x", np.arange(3), persist=False))  # broadcast: not stored
    state.apply(setitem("dax", 5))
    state.apply(setitem("dax", 5, persist=False))  # no longer persistent: stored as deleted
    state.apply(setitem(OTHER, "w", persist=False))  # watched: stored whatever the flag
    assert state.store.history("scan_x") == []
    assert [h["deleted"] for h in state.store.history("dax")] == [True, False]
    assert state.store.history(OTHER)[0]["value"] == "w"


def test_in_place_mutation_is_stored(tmp_path):
    state, calls = stored_state(tmp_path / "hub.sqlite")
    state.apply({"action": "init", "struct": {"cal": (True, np.arange(3))}})
    state.apply({"action": "setitem", "path": ["cal", 1], "key": 0, "value": 7})
    assert np.array_equal(state.store.history("cal")[0]["value"], [7, 1, 2])
    assert len(state.store.history("cal")) == 2


def test_a_failing_store_does_not_stop_the_updates(tmp_path):
    state, calls = stored_state(tmp_path / "hub.sqlite")
    state.apply({"action": "init", "struct": {}})
    state.store.db.close()  # every store call now raises
    state.apply(setitem(KEY, "a"))
    assert state.current[KEY] == "a"
    assert calls[-1] == [KEY]
