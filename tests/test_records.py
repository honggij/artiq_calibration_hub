import json

import numpy as np

from calibration_hub.records import decode_record, fit_param

# The real record saved by RID 41771 (calibration.1762.upper0.line_offset), fit shortened
REAL_LINE_OFFSET = json.dumps({
    "value": -7242557.837816799, "error": 294.1738301835018, "unit": "Hz",
    "calibrated_at": "2026-12-18T17:41:09-05:00", "rid": 41771,
    "fit": {"model": "lorentzian",
            "params": {"center": -7242557.837816799, "fwhm": 10179.986764664656},
            "errors": {"center": 294.1738301835018, "fwhm": 916.4213036664902}},
    "settings": {"ion": 0, "probe_duration": 6e-05, "shots": 100},
})


def record_with(**changes):
    data = json.loads(REAL_LINE_OFFSET)
    for name, value in changes.items():
        if value is ...:
            del data[name]
        else:
            data[name] = value
    return json.dumps(data)


def test_real_record():
    record = decode_record(REAL_LINE_OFFSET)
    assert record["problems"] == []
    assert record["value"] == -7242557.837816799
    assert record["error"] == 294.1738301835018
    assert record["unit"] == "Hz"
    assert record["calibrated_at"] == "2026-12-18T17:41:09-05:00"
    assert record["rid"] == 41771
    assert record["fit"]["model"] == "lorentzian"
    assert record["settings"]["shots"] == 100


def test_missing_fields_are_none_and_listed():
    record = decode_record(record_with(error=..., unit=..., calibrated_at=...))
    assert record["value"] == -7242557.837816799
    assert record["error"] is None
    assert record["unit"] is None
    assert record["calibrated_at"] is None
    assert record["problems"] == ["no error", "no unit", "no valid calibrated_at"]


def test_no_rid_is_not_a_problem():
    record = decode_record(record_with(rid=None))
    assert record["rid"] is None
    assert record["problems"] == []


def test_wrong_types():
    record = decode_record(record_with(value=True, error="0.3", rid="41771", fit=[1, 2], settings="x"))
    assert record["value"] is None and record["error"] is None
    assert record["rid"] is None and record["fit"] is None and record["settings"] is None
    assert record["problems"] == ["no value", "no error"]


def test_bad_or_naive_timestamp():
    assert decode_record(record_with(calibrated_at="yesterday"))["problems"] == ["no valid calibrated_at"]
    assert decode_record(record_with(calibrated_at="2026-12-18T17:41:09"))["problems"] == ["no valid calibrated_at"]


def test_not_a_record():
    assert decode_record("{not json")["problems"][0].startswith("not valid JSON")
    assert decode_record("[1, 2]")["problems"] == ["JSON is a list, not an object"]
    assert decode_record(np.zeros(3))["problems"] == ["not a JSON string (holds a ndarray)"]
    assert decode_record(1.5)["value"] is None


def test_fit_param():
    record = decode_record(REAL_LINE_OFFSET)
    assert fit_param(record, "fwhm") == (10179.986764664656, 916.4213036664902)
    assert fit_param(record, "t0") == (None, None)
    assert fit_param(decode_record(record_with(fit=...)), "fwhm") == (None, None)
