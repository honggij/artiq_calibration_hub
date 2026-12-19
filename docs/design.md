# Calibration Hub — design (updated 2026-12-18)

Web app for Rayquaza's ARTIQ system. Started as a read-only dataset viewer (2026-11-24); now also shows the experiment queue and, from v2, can queue calibration experiments.

Goals, in order:
1. Glance at the current calibration state.
2. See what is running and queued.
3. Recalibrate a stale calibration (or a whole batch) in one click, through ARTIQ's own scheduler.
4. Calibration trends (history).

## Talking to ARTIQ
- **Port 3250, notifier (sync_struct), read-only:** subscribe to `datasets` (current state, live), `schedule` (queue and running RID) and `explist` (experiments in the repo). Everything the hub displays comes from here.
- **Port 3251, control (sipyco RPC), actions only (v2):** `master_schedule.submit` (also `get_status`, `delete`, `request_termination`) and `master_experiment_db.examine` (argument declarations, used to check presets). Use `AsyncioClient` (or run the blocking `Client` in a thread).
- **Checked against the installed ARTIQ (2026-12-18):** notifiers `schedule`, `devices`, `datasets`, `explist`, `explist_status`; RPC targets `master_config`, `master_device_db`, `master_dataset_db`, `master_schedule`, `master_experiment_db`. Signatures: `submit(pipeline_name, expid, priority=0, due_date=None, flush=False)`, `examine(filename, use_repository=True, revision=None)`.
- **`datasets` entry format (installed ARTIQ, checked 2026-12-18):** `key → (persist, value)` tuples (`artiq/master/databases.py`, `DatasetDB`). Subscribe with sipyco's `sync_struct.Subscriber` (sipyco 1.8 is in the nix environment): the first message is the whole database, then only modifications.
- The master keeps persistent datasets in `dataset_db.pyon` in its working folder (the rayquaza checkout, no `--dataset-db`), autosaved every 30 s and on exit. The hub reads them through the notifier, never from the file.
- **`results/YYYY-MM-DD/HH/<RID>-<Class>.h5`:** history and backfill.
- The hub never calls `master_dataset_db.set`/`delete`: no dataset editing from the browser, in any version.

## Prerequisite: experiments save their calibrations
Found on 2026-12-18: only `camera/camera_detection_calibration.py` and `camera/cmos_background.py` write persistent datasets, and only the camera calibration writes `calibrated_at`. The 1762 scans, time scans and aligners save raw data only (`AOM_offset`, `shot_counts`, `camera_box_counts`); they don't fit a peak or π-time, and don't save one.
- Without this, the 1762, π-time, PMT and secular-frequency cards have nothing to show in v1, and a v2 "Recalibrate" button would run a scan that changes no card.
- So each calibration experiment needs to: fit its result, save it as a persistent dataset with `calibrated_at` (and the RID), and the experiments that use the value read it from that dataset.
- This work is in `rayquaza`, not the hub, and is probably the larger part of the project.
- **Done for the four 138Ba+ 1762 lines (2026-12-18, rayquaza branch `calibration-save`):**
  - D52 1762 Scan (camera) fits ion 0's line (Lorentzian) and, with `save_calibration` = a transition, saves the centre as `calibration.1762.<transition>.line_offset`.
  - D52 1762 Time Scan (camera) drives `drive_line` (a transition at its saved line offset, or `custom`), fits ion 0's Rabi flop with the AOM dead time `t0`, and with `save_pi_time` saves `calibration.1762.<drive_line>.pi_time`. Not saved for `custom`, at a probe attenuation other than `SHELVE_1762_ATTENUATION`, or without a fit.
  - The phase and time Ramsey (camera) scans drive `drive_line` plus a `detuning` (or `custom` `AOM_offset`).
  - These four experiments load the saved calibration at the start of `run()`; the other ~13 experiments that use the shelving pulses still use the `BaRTCalibration` constants (aligners, PMT Rabi scans, light-shift scans, shot record, SBCooling, repump time scan, camera state monitor, wavemeter Rabi).
  - Real data so far: `calibration.1762.upper0.line_offset` = −7242.558 ± 0.294 kHz (RID 41771). `upper1`, `lower0`, `lower1` and all π-times are not saved yet.

## Security and access
- 3251 has no authentication: whoever reaches it can submit, delete or terminate experiments and change datasets. The hub runs on the ARTIQ PC and connects to the master over `::1`. Check whether the master is started with `--bind`; if the dashboard connects from another machine, 3251 is already open on the lab network.
- The hub exposes only its own narrow endpoints and never passes RPC calls through. The browser chooses a preset by name; it never sends a file path, class name or argument value.
- No login; lab network only. Every action is written to the audit log (time, client IP, preset, RIDs it got back) and shown in the UI.
- Action buttons need a confirm dialog and are disabled while the master is offline.
- Nothing the hub queues may touch ablation-laser settings; reloading stays inside the experiments, as now.

## Versions
- **v1 (read-only):** calibration cards, raw section and queue panel (running RID, queued experiments with RID, class, due time). No port-3251 connection at all.
- **v2 (actions):** a "Recalibrate" button on each calibration card with a preset, plus batch presets (for example "after B-field change": 1762 peak scans → π-time scans → Camera Detection Calibration). A batch submits **one** sequencer experiment, which queues the rest with `scheduler.submit`, so the order and logging stay in ARTIQ and appear in the dashboard as usual.
  - **Ordering problem:** later steps depend on earlier results (π-time needs the new peak), but arguments are fixed at submit time. The sequencer also can't wait for its steps: they are in the same pipeline and queue behind it, so it would wait forever.
  - **Fix:** experiments read calibration values from datasets at the start of `run()`, not from arguments. Then the sequencer queues every step up front and exits, and each step reads the newest values when it starts.
  - **Failures:** with every step queued up front, a failed step doesn't stop the rest. Each step checks a batch status dataset at the start of `run()` and skips itself if an earlier step failed.
- **v3:** trends from history.

## Config file (in the repo)
- Per calibration: dataset key → title, headline fields, display units (values stored in SI), amber/red age limits, a deviation limit (how far from the previous value before the card is flagged), aliases for renamed keys, and an optional recalibrate preset.
- Presets: experiment file, class, a **full** argument set (anything left out falls back to the `build()` default, not to what the dashboard shows), pipeline, priority.
  - Full argument sets drift away from the experiments' defaults over time, and `examine` only catches renamed or missing arguments, not outdated values. This matters less once calibration values come from datasets rather than arguments.
- On startup and on every repo rescan, check each preset against `examine`: an unknown argument name or a missing experiment disables that button and shows why, rather than submitting something wrong.

## Conventions for experiments
- Calibration experiments write `calibrated_at` (and ideally the RID) into their persistent datasets.
- **No checks before saving (decided 2026-12-18):** an experiment saves any result it could fit; only a failed fit saves nothing. The hub flags a value far from the previous one (Display).
- **1762 calibrations:** one persistent dataset per transition and quantity, `calibration.1762.<transition>.<quantity>`, holding a JSON string (a dict can't go into the .h5 archive): `value`, `error`, `unit` (SI), `calibrated_at`, `rid`, `fit` (`FitResult.to_dict()`) and `settings` (the scan settings it was measured with).
  - Transitions: `BaRTCalibration.TRANSITIONS_1762` in `system_definition.py`: `upper0`, `upper1`, `lower0`, `lower1` (starting S1/2 Zeeman sublevel, then the rank of the AOM offset among that sublevel's lines, from the lowest frequency). 137Ba+ comes later.
  - Quantities: `line_offset` (Hz) and `pi_time` (s). Unknown transitions or quantities raise an error (`calibration_1762_dataset()`).
  - `pi_time` is the **programmed** π-pulse duration, `t0 + rotation time`, so it includes the AOM dead time once. Its error comes from the fit covariance (`FitResult.error_of_sum("t0", "pi_time")`). The dead time itself is in the record's `fit.params.t0`; a half-π pulse is `(pi_time + t0) / 2` (= t0 + rotation/2).
  - The shelving pulses use `upper0` and `lower1` (`SHELVE_TRANSITIONS_1762`). `PulseMixin.load_1762_calibration()` loads their line offset, π-time and dead time at the start of `run()`, each falling back to its `BaRTCalibration` constant (dead time: `SHELVE_1762_DEAD_TIME` = 0) when none is saved. `upper1` and `lower0` have no constant: driving one with nothing saved stops the experiment with an error.
  - Code: `repository/library/operation_config.py` (`save_1762_calibration`, `read_1762_calibration`, `PulseMixin.calibrated_1762`, `drive_offset_1762`, `load_1762_calibration`); fits in `artiq_helper.fits`; plotting with `ScanPublisher.publish_fit` (scan viewer options `--fit scan_fit --fit_x scan_fit_x --fit_y scan_fit_y --fit_text scan_fit_text`).
- Experiments that use a calibration read it from its dataset at the start of `run()`, not from an argument (see Versions → v2, ordering problem).
- **Queue-safe datasets:** broadcast datasets are created at the start of `run()` (an `initialize_datasets()` method), never in `prepare()`. A queued experiment's `prepare()` runs while the current one is still in `run()` and would otherwise reset its plots. Reference: `Scans/Rabi/D52_1762scan_lightshift_cam.py`; the Ramsey phase and time scans were fixed the same way on 2026-12-18. Batches depend on this.

## How the hub gets the values (v1)
- A Python backend on the ARTIQ PC subscribes to `datasets` on port 3250, keeps the current state in memory, and decodes the JSON of the keys it shows (`calibration.1762.*`, `camera_detection_calibration`, ...).
- Each modification is applied as it arrives; a scan's save reaches the hub within milliseconds. The backend records each actual change in `changes` (Storage), which is where "delta vs the previous value" comes from; older history comes from the .h5 files.
- The backend pushes decoded cards to the browser over a WebSocket. The browser has no ARTIQ connection.

## First milestone: the four 1762 lines
- Cards for `upper0`, `upper1`, `lower0`, `lower1`, each with line offset (kHz) and π-time (µs, with the dead time), error, age from `calibrated_at`, RID, delta vs the previous value, and "not saved yet" when there is no record. Shelving transitions (`upper0`, `lower1`) marked as used by the pulses.
- Config entries for those eight datasets (titles, units, age and deviation limits).
- Developed against a local master or the fake master, publishing records in the format above.
- **Built 2026-12-18** (`calibration_hub/`, see README):
  - Backend in Python with **aiohttp** (3.8.1, already in rayquaza's nix env next to sipyco, both asyncio; no new dependency). Runs with `$RAYQUAZA/.shell_env/bin/python3 -m calibration_hub` (`$RAYQUAZA`: the rayquaza checkout); page on `127.0.0.1:8250`.
  - `records.py` decodes a record; a missing or wrong-typed field becomes None plus a listed problem, never an exception (a `Subscriber` callback that raises stops the subscription). Naive `calibrated_at` is rejected. A missing RID is not a problem.
  - `state.py` (`DatasetState`) is the Subscriber's target: the whole `datasets` dict, plus current and previous value of each watched key. A mod changes one top-level key (`path[0]`, or `key` for root setitem/delitem). Re-init after a reconnect counts any difference as a change. Deleting a record shows "not saved yet" with the old value as previous.
  - "Delta vs previous" and the deviation flag use the previous value from the `changes` table (since 2026-12-19, see Storage); in memory only with `--no-db`.
  - A record whose `unit` isn't the configured SI unit is shown as a problem, not converted.
  - `server.py` reconnects every 5 s while the master is offline and keeps the last values; each change pushes a full snapshot (small) to every page. The browser computes ages and colours (against the server clock) and redraws every 30 s.
  - Config is a Python module, `config.py`: one entry per dataset key, plus `CARDS_1762` grouping them per line.
  - Checked: 25 tests (decoding, state handling, cards, Subscriber against a sipyco `Publisher`, offline/reconnect, WebSocket push); fake master end to end in a browser (live update with flash, master-offline banner, reconnect); one-shot read-only decode of the real master's `datasets` (both `upper0` records decode, the other six "not saved yet").

## Queue panel (built 2026-12-19)
- `schedule.py` follows the master's `schedule` notifier with a second Subscriber on 3250 (same reconnect loop as `datasets`); every change pushes a snapshot.
- The panel lists every run: RID, status, class and file, pipeline, priority, due date (and flush). Order: running, then other active statuses (paused, run_done, analyzing, deleting, prepare_done, preparing, flushing), then pending runs in the scheduler's order (`Run.priority_key`: runs already due before runs due later, then higher priority, no due date as 0, earlier due date, lower RID). The running row is highlighted; the heading counts running and pending runs.
- Master offline: the last known queue stays, marked as such. Arguments are not shown.
- The fake master publishes a made-up `schedule` (classes named `Fake…`); with `--demo-interval`, each 1762 record is saved by a run that is "running" in the queue with the same RID, with two runs pending behind it and one low-priority run due in 10 minutes.

## Display
- One card per calibration: headline values, age from `calibrated_at`, delta vs the previous value, flash on live update, an "All fields" JSON tree; from v2, the recalibrate button and "queued as RID n" while it waits.
- Staleness by card colour only (green / amber / red, with icon and label). No Slack or email alerts.
- Deviation flag: a value further from the previous one than the config's deviation limit is flagged on the card, separately from staleness.
- Raw section for persistent datasets not in the config (for example leftover `ion_count_calibration` from before the rename to Camera Detection Calibration, `system.dax_*`).
- **Built 2026-12-19 ("All fields" tree and raw section):**
  - Each saved quantity has a collapsible "All fields" tree of its whole record as saved (SI values, `fit`, `settings`), not only the fields the card shows. Opened nodes stay open across live updates and the 30 s redraw; nested nodes are built only when opened.
  - The raw section is a table (dataset, type, value) of every persistent dataset that isn't in the config, sorted by key. JSON strings, dicts and lists are shown as a one-line preview that expands into a tree. Numpy arrays with up to 16 elements are sent in full; larger ones only as dtype and shape (`cmos_background_image` is 512×512). Strings over 2000 characters are cut.
  - `DatasetState.raw` follows persistent datasets only: a change to a broadcast-only dataset (every scan point) sends nothing to the browser. A persistent dataset changed in place (`mutate_dataset`) always counts as a change.
  - Everything sent to the browser goes through `summary.jsonable()`: NaN and ±inf become the strings `"NaN"`, `"inf"`, `"-inf"` (the browser's `JSON.parse` rejects them, which would have stopped every update). A record whose `value` or `error` isn't finite shows it as a problem instead of a number.
- Calibration format changes: missing fields shown as missing (the card doesn't break); renames handled by aliases; history kept under the old names.
- Master offline: show the last known values with a clear "master offline" banner, and disable actions.

## Storage
- One SQLite file (WAL, single writer) next to `results/`, backed up with it, not in git.
  - `changes`: one row per actual value change (key, time, value, RID). Partly irreplaceable: manual dashboard edits are in no .h5 file.
    - Arrays (for example `cmos_background_image`) are stored as a hash or pointer, as in `runs`, not in full on every change.
  - `runs`: index of .h5 files (RID, class, time, arguments, scalars; pointers for arrays). Rebuildable.
  - `actions`: audit log of submissions from the hub.
- While the hub is down, `changes` misses updates. On startup, compare the master's current datasets with the last stored values and record any difference as a change with unknown time (marked as such); .h5 backfill supplies times for values set by experiments.
- Estimated under 100 MB/year; no pruning needed.
- **`changes` built 2026-12-19** (`calibration_hub/store.py`; `runs` and `actions` not yet):
  - `--db PATH` (default `calibration_hub.sqlite` in the folder the hub starts in; on the ARTIQ PC `$RAYQUAZA/calibration_hub.sqlite`, next to `results/`); `--no-db` keeps none. A development run against the fake master needs its own file, or fake records end up in the real history.
  - Columns: `key`, `time` (Unix, when the hub saw it), `time_exact` (0: found on (re)connection, changed at some point before `time`), `deleted` (gone, or no longer persistent), `digest` (SHA-256 of every value), `value` (pyon text, the master's format: NaN and numpy survive), `description`, `rid` (from a calibration record's JSON). `PRAGMA user_version` = 1; a file with another version is refused.
  - Tracked: every persistent dataset, plus the config keys whatever their persist flag. Broadcast-only datasets are not.
  - Arrays over 16 elements and values over 1 MB of pyon keep only digest and description (`array uint16 512×512`), so a change is still recorded. A row is written only when the digest differs from the key's last row.
  - Every (re)connection compares the master's datasets with the last stored values in one transaction: differences and vanished keys become `time_exact = 0` rows. The first run imports everything that way. No .h5 backfill yet.
  - "Previous" is the most recent earlier value that differs from the current one (A, B, A gives B); after a deletion, the deleted value.
  - On startup the cards start from their last stored values, shown with the "master offline" banner until the master answers. The raw section starts empty until then.
  - Store errors are logged, never raised: a Subscriber callback that raises would end the subscription, so a broken file costs history, not the live page.
  - **History list (2026-12-19):** each quantity on a card has a collapsible "History" of its last 10 changes from the table, newest first: when the hub saw it, value ± error in display units, Δ to the next older value, RID; deletions shown as such, values that don't decode with their problems as a tooltip. Rows with `time_exact = 0` are marked "≤" with a note. The rows go in every snapshot (a few KB), not through a separate endpoint, so they update live. Not shown with `--no-db`. A first piece of v3's trends.

## Deployment and development
- Runs on the ARTIQ PC as an auto-started, auto-restarting service in the nix environment.
- A fake master for development: it replays `dataset_db.pyon` and a canned `schedule` on 3250.
  - **Built (2026-12-18), `datasets` only:** `python -m calibration_hub.fake_master --dataset-db <copy> --demo-interval 5`. It listens on `::1:3290` (3250 belongs to the real master), only reads the file, and with `--demo-interval` saves a new 1762 record in turn for each of the eight datasets. No `schedule` yet. For v2 it also accepts `submit` on 3251 and records it, so actions can be tested without running experiments.
  - Alternative to consider: a real `artiq_master` run locally with a copy of `dataset_db.pyon` and a folder of trivial dummy experiments. The master doesn't connect to hardware until an experiment needs it, so this gives the real notifier, scheduler and `submit` without writing a fake.

## Open questions
- ~~Where the code lives~~: decided 2026-12-18, a new repo, `honggij/artiq_calibration_hub`.
- ~~Exact RPC target names and signatures~~: checked 2026-12-18, see Talking to ARTIQ.
- ~~Which experiments get fit-and-save first~~: the four 1762 lines (line offset and π-time), 2026-12-18.
- ~~`datasets` entry format~~: checked 2026-12-18, see Talking to ARTIQ.
- Age and deviation limits for the 1762 cards. Placeholders in `config.py` for now: line offset amber 12 h / red 48 h, deviation 2 kHz; π-time amber 24 h / red 7 days, deviation 3 µs.
- ~~Web framework~~: aiohttp, 2026-12-18 (in the nix env already).
- Whether the remaining shelving experiments get the loader now or one by one (see Prerequisite).
- Which calibrations get presets first, and the contents of the "after B-field change" batch.
- Whether batches should stop the rest of the queue when one step fails (for example, a lost ion). Proposed: a batch status dataset each step checks (see Versions → v2).

## Status
- Mock GUI: `Claude outputs/dataset_viewer_mock.html` (real camera calibration, CMOS background and trap RF data; PMT, 1762 lines and secular frequencies are mock cards).
- Scan of `repository/` for `persist=True` done 2026-12-18: only the camera calibration and CMOS background (see Prerequisite).
- 2026-12-18: the four 1762 lines save and load line offsets and π-times (see Prerequisite). `calibration.1762.upper0.pi_time` saved too (29.562 ± 0.330 µs, t0 1.392 µs, RID 41774).
- 2026-12-18: first milestone built (see First milestone): backend, cards for the four lines, fake master, tests. Pushed to GitHub `main` on 2026-12-19.

## Handover (2026-12-18)
- **This repo** (`honggij/artiq_calibration_hub`, cloned on the ARTIQ PC): this doc and the first milestone (`calibration_hub/`, `tests/`, README), on `main`, pushed to GitHub (2026-12-19). Tests: `$RAYQUAZA/.shell_env/bin/python3 -m pytest tests`.
- **rayquaza** (GitLab, `$RAYQUAZA`): work on branch `calibration-save`, branched from `BaRTv1`; not pushed. The ARTIQ master on this PC runs straight from this checkout, so the checked-out branch is what experiments run. Tests: run each `repository/test/test_*.py` with `PYTHONPATH=$RAYQUAZA:$RAYQUAZA/external_util/artiq-helper` (`test_operation_config_helpers` needs real ARTIQ).
- **artiq-helper** (GitHub `honggij/artiq-helper`, submodule at `rayquaza/external_util/artiq-helper`, loaded from the checkout via `PYTHONPATH`): `main`, 2 commits ahead of GitHub (`publish_fit`/viewer options, fit covariance). Tests: `python3 -m unittest discover -s tests`.
- **Next, in order:**
  1. ~~Hub backend: the `datasets` subscriber and decoding of `calibration.1762.*`, tested against a local or fake master.~~ Done.
  2. ~~Config and cards for the four lines (First milestone), with the WebSocket feed to a minimal page.~~ Done, with the "All fields" JSON tree and the raw section (2026-12-19, see Display).
  3. ~~`changes` table for deltas and history~~ (done 2026-12-19, see Storage); ~~then the queue panel~~ (done 2026-12-19, see Queue panel). Left for v1: the camera calibration card, aliases for renamed keys (deferred), deployment as a service.
  4. In rayquaza, in parallel: add `load_1762_calibration()` to the remaining shelving experiments; save π-times and the other lines on the setup.
