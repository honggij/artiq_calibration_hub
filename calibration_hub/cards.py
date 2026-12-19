"""Turn the watched datasets into the cards the page shows (plain JSON-ready dicts)."""
from .config import CALIBRATIONS, CARDS_1762
from .records import decode_record, fit_param
from .summary import summarize


def build_cards_1762(state, cards=CARDS_1762, calibrations=CALIBRATIONS):
    """One card per 1762 line, each with its line offset and π-time."""
    result = []
    for card in cards:
        pi_time = build_quantity(state, card["pi_time"], calibrations)
        add_dead_time(pi_time, state.current[card["pi_time"]], calibrations[card["pi_time"]])
        result.append({
            "transition": card["transition"],
            "shelving": card["shelving"],
            "line_offset": build_quantity(state, card["line_offset"], calibrations),
            "pi_time": pi_time,
        })
    return result


def build_quantity(state, key, calibrations=CALIBRATIONS):
    """One calibrated quantity in display units, with its age limits, previous value and deviation flag.

    `saved` is False when there is no dataset ("not saved yet"). A record with
    a unit other than the configured SI unit is not converted: its value is
    left out and the mismatch listed in problems.
    """
    config = calibrations[key]
    quantity = {
        "key": key,
        "title": config["title"],
        "unit": config["unit"],
        "digits": config["digits"],
        "age_amber_hours": config["age_amber_hours"],
        "age_red_hours": config["age_red_hours"],
        "deviation_limit": config["deviation_limit"],
        "saved": False,
        "value": None,
        "error": None,
        "calibrated_at": None,
        "rid": None,
        "problems": [],
        "previous": None,      # previous value (display units), when it changed while the hub was running
        "delta": None,         # value - previous
        "deviated": False,     # |delta| > deviation_limit
        "changed_at": state.changed_at[key],
        "fields": None,        # the whole record for the "All fields" tree (summarize())
    }
    raw = state.current[key]
    if raw is None:
        return quantity
    quantity["saved"] = True
    quantity["fields"] = summarize(raw)

    record = decode_record(raw)
    quantity["calibrated_at"] = record["calibrated_at"]
    quantity["rid"] = record["rid"]
    quantity["problems"] = list(record["problems"])
    quantity["value"], quantity["error"] = to_display(record, config, quantity["problems"])

    previous_raw = state.previous[key]
    if previous_raw is not None and quantity["value"] is not None:
        previous, _ = to_display(decode_record(previous_raw), config, [])
        if previous is not None:
            quantity["previous"] = previous
            quantity["delta"] = quantity["value"] - previous
            quantity["deviated"] = abs(quantity["delta"]) > config["deviation_limit"]
    return quantity


def to_display(record, config, problems):
    """(value, error) of a decoded record in display units; (None, None) if the unit is wrong. Appends to problems."""
    if record["unit"] is not None and record["unit"] != config["si_unit"]:
        problems.append("unit is {!r}, expected {!r}".format(record["unit"], config["si_unit"]))
        return None, None
    value = record["value"] * config["scale"] if record["value"] is not None else None
    error = record["error"] * config["scale"] if record["error"] is not None else None
    return value, error


def add_dead_time(quantity, raw, config):
    """Add the AOM dead time (the fit's t0) to a π-time quantity, in the same display unit."""
    quantity["dead_time"] = None
    quantity["dead_time_error"] = None
    if raw is None:
        return
    record = decode_record(raw)
    if record["unit"] != config["si_unit"]:
        return
    t0, t0_error = fit_param(record, "t0")
    if t0 is not None:
        quantity["dead_time"] = t0 * config["scale"]
    if t0_error is not None:
        quantity["dead_time_error"] = t0_error * config["scale"]


def build_raw(state):
    """The raw section: every persistent dataset that isn't in the config, sorted by key."""
    return [dict(key=key, **summarize(state.raw[key])) for key in sorted(state.raw)]
