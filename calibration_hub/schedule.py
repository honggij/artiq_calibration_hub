"""The master's experiment queue, from its `schedule` notifier (port 3250, read-only).

The notifier holds RID -> {"pipeline", "expid", "priority", "due_date",
"flush", "status"} (artiq/master/scheduler.py, Run.__init__). expid holds
"file", "class_name", "arguments", "log_level" and "repo_rev". status is a
RunStatus name: pending, flushing, preparing, prepare_done, running,
run_done, analyzing, deleting or paused. A run leaves the dict when it is
deleted, after its analyze stage or on termination.
"""
import time

from sipyco.sync_struct import process_mod

# Order of the statuses on the page: what is running first, then what is
# being prepared or finished, then the pending queue.
STATUS_ORDER = {"running": 0, "paused": 1, "run_done": 2, "analyzing": 3, "deleting": 4,
                "prepare_done": 5, "preparing": 6, "flushing": 7, "pending": 8}


class ScheduleState:
    """The `schedule` dict as published, for a sync_struct Subscriber. Listeners are called on every change."""

    def __init__(self):
        self.schedule = {}
        self.connected = False
        self.listeners = []

    def init(self, struct):
        self.schedule = struct
        self.connected = True
        self._notify()
        return self.schedule

    def on_mod(self, mod):
        if mod["action"] != "init":
            self._notify()

    def disconnected(self):
        self.connected = False
        self._notify()

    def apply(self, mod):
        """For tests and the fake master: apply a mod the way the Subscriber does."""
        if mod["action"] == "init":
            self.init(mod["struct"])
        else:
            process_mod(self.schedule, mod)
            self.on_mod(mod)

    def _notify(self):
        for listener in self.listeners:
            listener()


def build_queue(state, now=None):
    """The queue panel's data: the running RID and every run, in the order the page shows them.

    Pending runs are in the order the scheduler would pick them: runs already
    due before runs due later, then higher priority, earlier due date and
    lower RID first (Run.priority_key). Never raises on odd entries.
    """
    now = time.time() if now is None else now
    runs = []
    for rid, run in list(state.schedule.items()):
        if not isinstance(run, dict):
            continue
        expid = run.get("expid") if isinstance(run.get("expid"), dict) else {}
        due = run.get("due_date")
        due = float(due) if isinstance(due, (int, float)) and not isinstance(due, bool) else None
        priority = run.get("priority")
        priority = priority if isinstance(priority, int) and not isinstance(priority, bool) else 0
        runs.append({
            "rid": rid,
            "status": str(run.get("status", "")),
            "pipeline": str(run.get("pipeline", "")),
            "file": expid.get("file") if isinstance(expid.get("file"), str) else None,
            "class_name": expid.get("class_name") if isinstance(expid.get("class_name"), str) else None,
            "priority": priority,
            "due_date": due,
            "flush": bool(run.get("flush", False)),
        })

    def order(run):
        due = run["due_date"]
        waiting = due is not None and due > now
        rid = run["rid"] if isinstance(run["rid"], int) else 0
        return (STATUS_ORDER.get(run["status"], 9), waiting, -run["priority"], due or 0, rid)

    runs.sort(key=order)
    running = [run["rid"] for run in runs if run["status"] == "running"]
    return {"connected": state.connected, "running": running, "runs": runs}
