"""JSON-safe views of dataset values, for the "All fields" trees and the raw section.

A dataset can hold anything pyon can carry: numbers, strings, lists, dicts,
numpy arrays and scalars, NaN. The browser parses the hub's messages with
JSON.parse, which rejects NaN and Infinity, so everything sent goes through
jsonable(). Large arrays are described (dtype, shape), not sent.
"""
import json
import math

MAX_ARRAY_VALUES = 16    # arrays with at most this many elements are sent in full
MAX_STRING_LENGTH = 2000  # longer strings are cut
MAX_ITEMS = 200          # list and dict entries sent; the rest are counted
MAX_DEPTH = 20


def jsonable(value, depth=0):
    """A copy of value made of dict, list, str, finite float, int, bool and None only.

    Non-finite floats become the strings "NaN", "inf" and "-inf"; arrays with
    more than MAX_ARRAY_VALUES elements and objects JSON can't hold become a
    short description string. Never raises.
    """
    if value is None or isinstance(value, (bool, int, str)):
        if isinstance(value, str) and len(value) > MAX_STRING_LENGTH:
            return value[:MAX_STRING_LENGTH] + "… ({} characters)".format(len(value))
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else _non_finite(value)
    if depth >= MAX_DEPTH:
        return "… (nested too deep)"
    if _is_numpy(value):
        if value.shape == ():
            return jsonable(value.item(), depth + 1)
        if value.size <= MAX_ARRAY_VALUES:
            return jsonable(value.tolist(), depth + 1)
        return describe_array(value)
    if isinstance(value, dict):
        result = {}
        for i, (key, item) in enumerate(value.items()):
            if i >= MAX_ITEMS:
                result["…"] = "{} more entries".format(len(value) - MAX_ITEMS)
                break
            result[key if isinstance(key, str) else repr(key)] = jsonable(item, depth + 1)
        return result
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        result = [jsonable(item, depth + 1) for item in items[:MAX_ITEMS]]
        if len(items) > MAX_ITEMS:
            result.append("… {} more items".format(len(items) - MAX_ITEMS))
        return result
    return _short_repr(value)


def summarize(value):
    """What the page shows for one dataset value: {"type", "value", ...}, JSON-safe.

    type is one of "null", "bool", "number", "string", "json" (a string holding
    a JSON object or array, decoded), "array" (numpy; with dtype and shape,
    and value None when too large to send), "list", "dict" or "other".
    """
    if value is None:
        return {"type": "null", "value": None}
    if isinstance(value, bool):
        return {"type": "bool", "value": value}
    if isinstance(value, (int, float)):
        return {"type": "number", "value": jsonable(value)}
    if isinstance(value, str):
        decoded = _json_container(value)
        if decoded is not None:
            return {"type": "json", "value": jsonable(decoded)}
        return {"type": "string", "value": jsonable(value)}
    if _is_numpy(value):
        if value.shape == ():
            return summarize(value.item())
        small = value.size <= MAX_ARRAY_VALUES
        return {"type": "array", "dtype": str(value.dtype), "shape": list(value.shape),
                "value": jsonable(value.tolist()) if small else None}
    if isinstance(value, dict):
        return {"type": "dict", "value": jsonable(value)}
    if isinstance(value, (list, tuple)):
        return {"type": "list", "value": jsonable(value)}
    return {"type": "other", "value": _short_repr(value)}


def describe_array(array):
    return "array {} {}".format(array.dtype, "×".join(str(n) for n in array.shape))


def _json_container(text):
    """The decoded object or array if text is JSON for one, else None."""
    stripped = text.lstrip()
    if not stripped.startswith(("{", "[")):
        return None
    try:
        decoded = json.loads(text)
    except ValueError:
        return None
    return decoded if isinstance(decoded, (dict, list)) else None


def _is_numpy(value):
    # Duck-typed so the hub doesn't import numpy itself.
    return hasattr(value, "dtype") and hasattr(value, "shape") and hasattr(value, "tolist")


def _non_finite(x):
    if math.isnan(x):
        return "NaN"
    return "inf" if x > 0 else "-inf"


def _short_repr(value):
    try:
        text = repr(value)
    except Exception:
        text = "<{}>".format(type(value).__name__)
    if len(text) > 200:
        text = text[:200] + "…"
    return text
