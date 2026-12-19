import json
import math

import numpy as np

from calibration_hub.summary import MAX_ARRAY_VALUES, jsonable, summarize


def strict(value):
    """What the browser's JSON.parse would accept."""
    return json.loads(json.dumps(value, allow_nan=False))


def test_jsonable_replaces_non_finite_floats():
    value = {"a": float("nan"), "b": [float("inf"), -math.inf, 1.5], "c": np.float64("nan")}
    assert strict(jsonable(value)) == {"a": "NaN", "b": ["inf", "-inf", 1.5], "c": "NaN"}


def test_jsonable_numpy_scalars_and_arrays():
    assert jsonable(np.int64(3)) == 3 and type(jsonable(np.int64(3))) is int
    assert jsonable(np.bool_(True)) is True
    assert jsonable(np.arange(3)) == [0, 1, 2]
    assert jsonable(np.zeros((512, 512))) == "array float64 512×512"


def test_jsonable_keys_tuples_and_unknown_objects():
    assert jsonable({1: (2, 3)}) == {"1": [2, 3]}
    assert jsonable(object()).startswith("<object object")


def test_jsonable_limits_size():
    assert len(jsonable("x" * 10000)) < 2100
    assert jsonable(list(range(1000)))[-1] == "… 800 more items"


def test_summarize_types():
    assert summarize(None) == {"type": "null", "value": None}
    assert summarize(True) == {"type": "bool", "value": True}
    assert summarize(2.5) == {"type": "number", "value": 2.5}
    assert summarize(float("nan")) == {"type": "number", "value": "NaN"}
    assert summarize("hello") == {"type": "string", "value": "hello"}
    assert summarize("[1, 2") == {"type": "string", "value": "[1, 2"}  # not valid JSON
    assert summarize("3") == {"type": "string", "value": "3"}  # JSON, but not an object or array
    assert summarize('{"value": NaN, "fit": {"t0": 1}}') == {"type": "json", "value": {"value": "NaN", "fit": {"t0": 1}}}
    assert summarize({"a": 1}) == {"type": "dict", "value": {"a": 1}}
    assert summarize([1, (2, 3)]) == {"type": "list", "value": [1, [2, 3]]}
    assert summarize(np.float32(0.5)) == {"type": "number", "value": 0.5}


def test_summarize_arrays():
    small = summarize(np.arange(MAX_ARRAY_VALUES).reshape(2, -1))
    assert small["type"] == "array" and small["shape"] == [2, MAX_ARRAY_VALUES // 2]
    assert small["value"][1][0] == MAX_ARRAY_VALUES // 2
    big = summarize(np.zeros((4, 512), dtype=np.uint16))
    assert big == {"type": "array", "dtype": "uint16", "shape": [4, 512], "value": None}
    strict(big)
