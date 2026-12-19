"""A fake ARTIQ master for development: publishes `datasets` and `schedule` notifiers and nothing else.

    python -m calibration_hub.fake_master --dataset-db copy_of_dataset_db.pyon --demo-interval 5

It serves the same `key -> (persist, value)` entries the real master does
(artiq.master.databases.DatasetDB), read from a dataset_db.pyon file. It only
reads that file and never writes it, but give it a copy anyway. With
--demo-interval it saves a new 1762 record every few seconds, cycling through
the eight calibration datasets, so the hub's cards update live.

The `schedule` holds made-up runs (classes named Fake...), in the format of
artiq/master/scheduler.py. With --demo-interval, each record is saved by a
run that is "running" in the queue first, with the same RID, while the
queue moves on; without it the queue stays as it starts.

The default port (3290) is not the real master's (3250), so both can run.
"""
import argparse
import asyncio
import json
import logging
import random
import time
from datetime import datetime

from sipyco import pyon
from sipyco.sync_struct import Notifier, Publisher

from .config import CARDS_1762

logger = logging.getLogger(__name__)

# Starting points for demo records, close to the real values of 2026-12-18
DEMO_LINE_OFFSETS = {"upper0": -7242.6e3, "upper1": -4140.0e3, "lower0": 4140.0e3, "lower1": 7242.6e3}
DEMO_PI_TIME = 28.2e-6  # rotation time; the record's value is t0 + this
DEMO_DEAD_TIME = 1.4e-6


FAKE_FILES = {"line_offset": ("fake/scan_1762.py", "Fake1762Scan"),
              "pi_time": ("fake/time_scan_1762.py", "Fake1762TimeScan")}


def schedule_entry(file, class_name, status="pending", priority=0, due_date=None, pipeline="main"):
    """One run as the master's `schedule` notifier holds it (artiq/master/scheduler.py, Run.__init__)."""
    return {
        "pipeline": pipeline,
        "expid": {"file": file, "class_name": class_name, "arguments": {}, "log_level": 30, "repo_rev": "N/A"},
        "priority": priority,
        "due_date": due_date,
        "flush": False,
        "status": status,
    }


def initial_schedule(first_rid):
    """A queue to start from: one running run, two pending ones and one due in 10 minutes."""
    return {
        first_rid: schedule_entry(*FAKE_FILES["line_offset"], status="running"),
        first_rid + 1: schedule_entry(*FAKE_FILES["pi_time"]),
        first_rid + 2: schedule_entry(*FAKE_FILES["line_offset"]),
        first_rid - 100: schedule_entry("fake/cmos_background.py", "FakeCMOSBackground", priority=-1,
                                      due_date=time.time() + 600),
    }


def load_datasets(path):
    """The notifier contents for a dataset_db.pyon file: every entry persistent, as DatasetDB does."""
    if path is None:
        return {}
    return {key: (True, value) for key, value in pyon.load_file(path).items()}


def demo_record(transition, quantity, rid, previous=None):
    """A record in the format of rayquaza's save_1762_calibration(), near `previous` (a decoded record) if given."""
    if quantity == "line_offset":
        centre = previous["value"] if previous else DEMO_LINE_OFFSETS[transition]
        value = centre + random.gauss(0, 500.0)
        error = abs(random.gauss(300.0, 50.0))
        unit = "Hz"
        fit = {"model": "lorentzian",
               "params": {"center": value, "fwhm": 10e3, "amplitude": -0.65, "offset": 1.0},
               "errors": {"center": error, "fwhm": 900.0, "amplitude": 0.04, "offset": 0.007}}
    else:
        rotation = DEMO_PI_TIME * random.gauss(1.0, 0.02)
        dead_time = DEMO_DEAD_TIME * random.gauss(1.0, 0.1)
        value = dead_time + rotation
        error = abs(random.gauss(0.33e-6, 0.05e-6))
        unit = "s"
        fit = {"model": "rabi_flop",
               "params": {"pi_time": rotation, "t0": dead_time, "amplitude": 0.51, "offset": 0.49},
               "errors": {"pi_time": 0.17e-6, "t0": 0.46e-6, "amplitude": 0.008, "offset": 0.007}}
    record = {
        "value": value,
        "error": error,
        "unit": unit,
        "calibrated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "rid": rid,
        "fit": fit,
        "settings": {"fake_master": True},
    }
    return json.dumps(record)


FIRST_RID = 900001


async def demo_loop(datasets, schedule, interval):
    """Save a new record for one calibration dataset every `interval` seconds, in turn.

    Each record is saved by the run with the same RID: it becomes "running"
    in the schedule, its record is saved `interval` later, and it leaves the
    queue as the next run starts. Two runs stay pending behind it.
    """
    keys = []
    for card in CARDS_1762:
        keys.append((card["line_offset"], card["transition"], "line_offset"))
        keys.append((card["pi_time"], card["transition"], "pi_time"))
    rid = FIRST_RID - 1
    step = 0
    while True:
        for key, transition, quantity in keys:
            rid += 1
            # The previous run is done; this one runs; keep two pending behind it
            if rid - 1 in schedule.raw_view:
                del schedule[rid - 1]
            if rid in schedule.raw_view:
                schedule[rid]["status"] = "running"
            else:
                schedule[rid] = schedule_entry(*FAKE_FILES[quantity], status="running")
            for ahead in (1, 2):
                if rid + ahead not in schedule.raw_view:
                    _, _, next_quantity = keys[(step + ahead) % len(keys)]
                    schedule[rid + ahead] = schedule_entry(*FAKE_FILES[next_quantity])
            step += 1
            await asyncio.sleep(interval)
            previous = None
            if key in datasets.raw_view:
                try:
                    previous = json.loads(datasets.raw_view[key][1])
                except (TypeError, ValueError):
                    previous = None
            datasets[key] = (True, demo_record(transition, quantity, rid, previous))
            logger.info("saved %s (RID %d)", key, rid)


async def run(args):
    datasets = Notifier(load_datasets(args.dataset_db))
    schedule = Notifier(initial_schedule(FIRST_RID))
    publisher = Publisher({"datasets": datasets, "schedule": schedule})
    await publisher.start(args.bind, args.port)
    logger.info("fake master: datasets and schedule notifiers on %s:%d (%d datasets)",
                args.bind, args.port, len(datasets.raw_view))
    try:
        if args.demo_interval > 0:
            await demo_loop(datasets, schedule, args.demo_interval)
        else:
            await asyncio.Event().wait()
    finally:
        await publisher.stop()


def main():
    parser = argparse.ArgumentParser(description="Fake ARTIQ master: datasets and schedule notifiers only")
    parser.add_argument("--dataset-db", default=None,
                        help="a dataset_db.pyon to serve (a copy; default: no datasets)")
    parser.add_argument("--bind", default="::1", help="default: %(default)s")
    parser.add_argument("--port", type=int, default=3290, help="default: %(default)s")
    parser.add_argument("--demo-interval", type=float, default=0,
                        help="seconds between demo 1762 records (default: off)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
