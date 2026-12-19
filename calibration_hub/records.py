"""Decoding of the calibration records that experiments save as JSON datasets.

A record is a JSON string with value, error, unit (SI), calibrated_at, rid, fit
and settings (see "Conventions for experiments" in docs/design.md). Rayquaza
writes them with save_1762_calibration() in repository/library/operation_config.py.
"""
import json
import math
from datetime import datetime


def decode_record(raw):
    """Decode one calibration record into a plain dict.

    Returns value, error, unit, calibrated_at (the ISO string as saved), rid,
    fit, settings and problems. A field that is missing or has the wrong type
    is None and is described in problems, so a card can show it as missing
    instead of breaking. Never raises: the dataset may hold anything.
    """
    record = {
        "value": None,
        "error": None,
        "unit": None,
        "calibrated_at": None,
        "rid": None,
        "fit": None,
        "settings": None,
        "problems": [],
    }
    problems = record["problems"]

    if not isinstance(raw, str):
        problems.append("not a JSON string (holds a {})".format(type(raw).__name__))
        return record
    try:
        data = json.loads(raw)
    except ValueError as error:
        problems.append("not valid JSON ({})".format(error))
        return record
    if not isinstance(data, dict):
        problems.append("JSON is a {}, not an object".format(type(data).__name__))
        return record

    for name in ("value", "error"):
        if not _is_number(data.get(name)):
            problems.append("no {}".format(name))
        elif not math.isfinite(data[name]):
            problems.append("{} is {}".format(name, data[name]))
        else:
            record[name] = float(data[name])

    if isinstance(data.get("unit"), str):
        record["unit"] = data["unit"]
    else:
        problems.append("no unit")

    calibrated_at = data.get("calibrated_at")
    if isinstance(calibrated_at, str) and _parse_time(calibrated_at) is not None:
        record["calibrated_at"] = calibrated_at
    else:
        problems.append("no valid calibrated_at")

    # The RID is None when the record was saved outside the scheduler: not a problem.
    rid = data.get("rid")
    if isinstance(rid, int) and not isinstance(rid, bool):
        record["rid"] = rid

    if isinstance(data.get("fit"), dict):
        record["fit"] = data["fit"]
    if isinstance(data.get("settings"), dict):
        record["settings"] = data["settings"]
    return record


def fit_param(record, name):
    """A fit parameter and its error from a decoded record, as (value, error); None for either one that is missing."""
    fit = record["fit"] or {}
    params = fit.get("params")
    errors = fit.get("errors")
    value = params.get(name) if isinstance(params, dict) else None
    error = errors.get(name) if isinstance(errors, dict) else None
    return (float(value) if _is_finite(value) else None,
            float(error) if _is_finite(error) else None)


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_finite(x):
    return _is_number(x) and math.isfinite(x)


def _parse_time(text):
    """An aware datetime from an ISO 8601 string, or None. Naive times are rejected: the age would be ambiguous."""
    try:
        time = datetime.fromisoformat(text)
    except ValueError:
        return None
    if time.tzinfo is None:
        return None
    return time
