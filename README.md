# Calibration Hub

A read-only web page with the current calibrations of Rayquaza's ARTIQ system.
The backend subscribes to the ARTIQ master's `datasets` and `schedule`
notifiers (port 3250), decodes the calibration records and pushes cards and
the experiment queue to the browser over a WebSocket. It never connects to the control port (3251) and never changes a
dataset. Design and decisions: [docs/design.md](docs/design.md).

So far: the four 1762 lines (`calibration.1762.<transition>.{line_offset,pi_time}`),
each with an "All fields" tree of its whole record, and a raw section listing
every other persistent dataset, and the experiment queue (running RID and
the pending runs, in the order the scheduler picks them).

## Running

It runs in rayquaza's nix environment, which has sipyco, aiohttp and pytest.
Set `RAYQUAZA` to your rayquaza checkout (the ARTIQ master's working folder):

```bash
RAYQUAZA=/path/to/rayquaza
PY=$RAYQUAZA/.shell_env/bin/python3   # or `nix develop` in $RAYQUAZA, then python3
```

Against the real master (on this PC, `::1:3250`), page on http://127.0.0.1:8250,
with the changes table in the master's working folder, next to `results/`:

```bash
$PY -m calibration_hub --db $RAYQUAZA/calibration_hub.sqlite
```

The changes table (SQLite) keeps one row per change of every persistent
dataset, so "Δ vs previous" survives a restart of the hub, the cards show
the last known values while the master is offline, and each card has a History
of its last 10 changes. Back it up with `results/`.

For development, a fake master that serves a copy of `dataset_db.pyon` and a
made-up queue on port 3290, and saves a demo 1762 record every 5 s (each from a
run that is "running" in the queue, with the same RID):

```bash
cp $RAYQUAZA/dataset_db.pyon /tmp/dataset_db_copy.pyon
$PY -m calibration_hub.fake_master --dataset-db /tmp/dataset_db_copy.pyon --demo-interval 5
$PY -m calibration_hub --master-port 3290 --db /tmp/calibration_hub_dev.sqlite
```

Give a development run its own `--db` (or `--no-db`), so fake records never
reach the real changes table.

Options: `--master-host`, `--master-port`, `--host`, `--port`, `--db`, `--no-db` (`--help`).
Titles, units and the age and deviation limits are in
[calibration_hub/config.py](calibration_hub/config.py).

## Tests

```bash
$PY -m pytest tests
```

## Layout

- `calibration_hub/records.py`: decodes one JSON calibration record.
- `calibration_hub/state.py`: the copy of the master's datasets, current and previous values of the watched keys.
- `calibration_hub/cards.py`: the card data the page shows (display units, dead time, delta) and the raw section.
- `calibration_hub/store.py`: the SQLite changes table.
- `calibration_hub/summary.py`: JSON-safe views of any dataset value (NaN, numpy arrays, JSON strings).
- `calibration_hub/schedule.py`: the experiment queue from the `schedule` notifier.
- `calibration_hub/server.py`: the Subscriber loops (reconnects while the master is offline) and the aiohttp app (`/`, `/ws`).
- `calibration_hub/fake_master.py`: `datasets` and `schedule` notifiers for development.
- `calibration_hub/static/index.html`: the page (plain JavaScript, no build step).
