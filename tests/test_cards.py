import json

import pytest

from calibration_hub.cards import build_cards_1762, build_raw
from calibration_hub.config import CALIBRATIONS, CARDS_1762
from calibration_hub.state import DatasetState

OFFSET = "calibration.1762.upper0.line_offset"
PI = "calibration.1762.upper0.pi_time"


def record(value, unit, **extra):
    data = {"value": value, "error": abs(value) * 1e-3, "unit": unit,
            "calibrated_at": "2026-12-18T17:41:09-05:00", "rid": 41771}
    data.update(extra)
    return json.dumps(data)


def cards_for(struct, *mods):
    state = DatasetState(CALIBRATIONS)
    state.apply({"action": "init", "struct": {k: (True, v) for k, v in struct.items()}})
    for key, value in mods:
        state.apply({"action": "setitem", "path": [], "key": key, "value": (True, value)})
    return {card["transition"]: card for card in build_cards_1762(state)}


def test_config_covers_the_four_lines():
    assert [card["transition"] for card in CARDS_1762] == ["upper0", "upper1", "lower0", "lower1"]
    assert len(CALIBRATIONS) == 8
    for card in CARDS_1762:
        assert card["line_offset"] in CALIBRATIONS and card["pi_time"] in CALIBRATIONS
    assert {card["transition"] for card in CARDS_1762 if card["shelving"]} == {"upper0", "lower1"}


def test_nothing_saved():
    cards = cards_for({})
    assert list(cards) == ["upper0", "upper1", "lower0", "lower1"]
    for card in cards.values():
        assert card["line_offset"]["saved"] is False
        assert card["pi_time"]["saved"] is False
        assert card["pi_time"]["dead_time"] is None
    assert cards["upper0"]["shelving"] == "upper"
    assert cards["lower1"]["shelving"] == "lower"
    assert cards["upper1"]["shelving"] is None


def test_display_units_and_dead_time():
    fit = {"params": {"pi_time": 28.17e-6, "t0": 1.39e-6}, "errors": {"t0": 0.46e-6}}
    cards = cards_for({OFFSET: record(-7242557.8, "Hz"), PI: record(29.56e-6, "s", fit=fit)})
    offset = cards["upper0"]["line_offset"]
    assert offset["saved"] and offset["unit"] == "kHz"
    assert offset["value"] == pytest.approx(-7242.5578)
    assert offset["error"] == pytest.approx(7.2425578)
    assert offset["rid"] == 41771
    assert offset["calibrated_at"] == "2026-12-18T17:41:09-05:00"
    pi = cards["upper0"]["pi_time"]
    assert pi["unit"] == "µs"
    assert pi["value"] == pytest.approx(29.56)
    assert pi["dead_time"] == pytest.approx(1.39)
    assert pi["dead_time_error"] == pytest.approx(0.46)
    assert cards["upper1"]["line_offset"]["saved"] is False


def test_delta_and_deviation_flag():
    limit = CALIBRATIONS[OFFSET]["deviation_limit"]  # kHz
    small = cards_for({OFFSET: record(-7242.0e3, "Hz")}, (OFFSET, record(-7242.0e3 + 0.5e3 * limit, "Hz")))
    offset = small["upper0"]["line_offset"]
    assert offset["previous"] == pytest.approx(-7242.0)
    assert offset["delta"] == pytest.approx(0.5 * limit)
    assert offset["deviated"] is False

    large = cards_for({OFFSET: record(-7242.0e3, "Hz")}, (OFFSET, record(-7242.0e3 - 2e3 * limit, "Hz")))
    assert large["upper0"]["line_offset"]["deviated"] is True


def test_first_value_has_no_delta():
    offset = cards_for({OFFSET: record(-7242.0e3, "Hz")})["upper0"]["line_offset"]
    assert offset["previous"] is None and offset["delta"] is None and offset["deviated"] is False


def test_wrong_unit_is_not_converted():
    offset = cards_for({OFFSET: record(-7242.0, "kHz")})["upper0"]["line_offset"]
    assert offset["saved"] is True
    assert offset["value"] is None
    assert offset["problems"] == ["unit is 'kHz', expected 'Hz'"]


def test_broken_record_still_makes_a_card():
    cards = cards_for({PI: "{broken"})
    pi = cards["upper0"]["pi_time"]
    assert pi["saved"] is True and pi["value"] is None
    assert pi["problems"][0].startswith("not valid JSON")
    assert pi["dead_time"] is None


def test_fields_hold_the_whole_record():
    fit = {"model": "rabi_flop", "params": {"t0": 1.4e-6, "pi_time": 28e-6}, "errors": {"t0": float("nan")}}
    cards = cards_for({PI: record(29.5e-6, "s", fit=fit, settings={"probe_attenuation": 14.0})})
    fields = cards["upper0"]["pi_time"]["fields"]
    assert fields["type"] == "json"
    assert fields["value"]["settings"] == {"probe_attenuation": 14.0}
    assert fields["value"]["fit"]["errors"]["t0"] == "NaN"  # JSON-safe for the browser
    assert cards["upper0"]["line_offset"]["fields"] is None  # not saved


def test_fields_of_a_record_that_is_not_json():
    cards = cards_for({OFFSET: 12.5})
    offset = cards["upper0"]["line_offset"]
    assert offset["fields"] == {"type": "number", "value": 12.5}
    assert offset["problems"]


def test_non_finite_value_is_a_problem_not_a_number():
    cards = cards_for({OFFSET: json.dumps({"value": -7.2e6, "error": float("inf"), "unit": "Hz",
                                           "calibrated_at": "2026-12-18T17:41:09-05:00"})})
    offset = cards["upper0"]["line_offset"]
    assert offset["value"] == pytest.approx(-7200.0)
    assert offset["error"] is None
    assert "error is inf" in offset["problems"]


def test_raw_section_lists_the_other_persistent_datasets():
    state = DatasetState(CALIBRATIONS)
    state.apply({"action": "init", "struct": {
        OFFSET: (True, record(-7.2e6, "Hz")),
        "system.dax_x": (True, 3),
        "ion_count_calibration": (True, '{"threshold": 12}'),
        "scan_x": (False, 1.0),
    }})
    assert build_raw(state) == [
        {"key": "ion_count_calibration", "type": "json", "value": {"threshold": 12}},
        {"key": "system.dax_x", "type": "number", "value": 3},
    ]


# History from the changes table

from calibration_hub.cards import HISTORY_LENGTH
from calibration_hub.store import Store


def test_history_in_display_units_newest_first(tmp_path):
    state = DatasetState(CALIBRATIONS, Store(str(tmp_path / "hub.sqlite")))
    state.apply({"action": "init", "struct": {OFFSET: (True, record(-7.2425e6, "Hz", rid=1))}})
    for key, value in [(OFFSET, record(-7.2430e6, "Hz", rid=2)), (OFFSET, "not json")]:
        state.apply({"action": "setitem", "path": [], "key": key, "value": (True, value)})
    state.apply({"action": "delitem", "path": [], "key": OFFSET})
    offset = {c["transition"]: c for c in build_cards_1762(state)}["upper0"]["line_offset"]
    history = offset["history"]
    assert [row["deleted"] for row in history] == [True, False, False, False]
    assert history[1]["value"] is None and history[1]["problems"]  # "not json"
    assert history[2]["value"] == pytest.approx(-7243.0) and history[2]["rid"] == 2
    assert history[3]["value"] == pytest.approx(-7242.5) and history[3]["time_exact"] is False  # found at connection
    assert history[2]["time_exact"] is True
    json.dumps(history, allow_nan=False)


def test_history_length_and_no_store(tmp_path):
    state = DatasetState(CALIBRATIONS, Store(str(tmp_path / "hub.sqlite")))
    state.apply({"action": "init", "struct": {}})
    for rid in range(HISTORY_LENGTH + 5):
        state.apply({"action": "setitem", "path": [], "key": PI, "value": (True, record(29e-6 + rid * 1e-8, "s", rid=rid))})
    pi = {c["transition"]: c for c in build_cards_1762(state)}["upper0"]["pi_time"]
    assert len(pi["history"]) == HISTORY_LENGTH
    assert pi["history"][0]["rid"] == HISTORY_LENGTH + 4
    assert cards_for({})["upper0"]["pi_time"]["history"] is None  # --no-db
