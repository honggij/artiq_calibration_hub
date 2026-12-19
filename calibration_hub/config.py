"""What the hub shows: one entry per calibration dataset, and the cards that group them.

Values are stored in SI; `scale` converts them to the display `unit`.
`deviation_limit` is in the display unit: a new value further than this from
the previous one is flagged on the card. Age limits are in hours.

The age and deviation limits below are first guesses (an open question in
docs/design.md): change them here.
"""

# Where the ARTIQ master publishes its notifiers (read-only, port 3250)
MASTER_HOST = "::1"
MASTER_NOTIFY_PORT = 3250

# The hub's SQLite file (the `changes` table). Relative paths are from the folder
# the hub is started in; on the ARTIQ PC, put it in the master's working folder,
# next to results/ (see "Storage" in docs/design.md).
DB_PATH = "calibration_hub.sqlite"

# Where the hub serves its page
HTTP_HOST = "127.0.0.1"
HTTP_PORT = 8250


CALIBRATIONS = {
    "calibration.1762.upper0.line_offset": {
        "title": "upper0 line offset",
        "si_unit": "Hz", "unit": "kHz", "scale": 1e-3, "digits": 3,
        "age_amber_hours": 12, "age_red_hours": 48,
        "deviation_limit": 2.0,
    },
    "calibration.1762.upper0.pi_time": {
        "title": "upper0 π-time",
        "si_unit": "s", "unit": "µs", "scale": 1e6, "digits": 3,
        "age_amber_hours": 24, "age_red_hours": 168,
        "deviation_limit": 3.0,
    },
    "calibration.1762.upper1.line_offset": {
        "title": "upper1 line offset",
        "si_unit": "Hz", "unit": "kHz", "scale": 1e-3, "digits": 3,
        "age_amber_hours": 12, "age_red_hours": 48,
        "deviation_limit": 2.0,
    },
    "calibration.1762.upper1.pi_time": {
        "title": "upper1 π-time",
        "si_unit": "s", "unit": "µs", "scale": 1e6, "digits": 3,
        "age_amber_hours": 24, "age_red_hours": 168,
        "deviation_limit": 3.0,
    },
    "calibration.1762.lower0.line_offset": {
        "title": "lower0 line offset",
        "si_unit": "Hz", "unit": "kHz", "scale": 1e-3, "digits": 3,
        "age_amber_hours": 12, "age_red_hours": 48,
        "deviation_limit": 2.0,
    },
    "calibration.1762.lower0.pi_time": {
        "title": "lower0 π-time",
        "si_unit": "s", "unit": "µs", "scale": 1e6, "digits": 3,
        "age_amber_hours": 24, "age_red_hours": 168,
        "deviation_limit": 3.0,
    },
    "calibration.1762.lower1.line_offset": {
        "title": "lower1 line offset",
        "si_unit": "Hz", "unit": "kHz", "scale": 1e-3, "digits": 3,
        "age_amber_hours": 12, "age_red_hours": 48,
        "deviation_limit": 2.0,
    },
    "calibration.1762.lower1.pi_time": {
        "title": "lower1 π-time",
        "si_unit": "s", "unit": "µs", "scale": 1e6, "digits": 3,
        "age_amber_hours": 24, "age_red_hours": 168,
        "deviation_limit": 3.0,
    },
}


# One card per 1762 line (BaRTCalibration.TRANSITIONS_1762 in rayquaza's
# system_definition.py). `shelving` names the shelving pulse that uses the line
# (SHELVE_TRANSITIONS_1762), or is None.
CARDS_1762 = [
    {"transition": "upper0", "shelving": "upper",
     "line_offset": "calibration.1762.upper0.line_offset",
     "pi_time": "calibration.1762.upper0.pi_time"},
    {"transition": "upper1", "shelving": None,
     "line_offset": "calibration.1762.upper1.line_offset",
     "pi_time": "calibration.1762.upper1.pi_time"},
    {"transition": "lower0", "shelving": None,
     "line_offset": "calibration.1762.lower0.line_offset",
     "pi_time": "calibration.1762.lower0.pi_time"},
    {"transition": "lower1", "shelving": "lower",
     "line_offset": "calibration.1762.lower1.line_offset",
     "pi_time": "calibration.1762.lower1.pi_time"},
]
