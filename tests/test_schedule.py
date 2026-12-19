from calibration_hub.fake_master import initial_schedule, schedule_entry
from calibration_hub.schedule import ScheduleState, build_queue

NOW = 1_800_000_000.0


def state_with(schedule):
    state = ScheduleState()
    calls = []
    state.listeners.append(lambda: calls.append(1))
    state.apply({"action": "init", "struct": schedule})
    return state, calls


def test_order_running_first_then_the_pending_queue():
    state, _ = state_with({
        10: schedule_entry("a.py", "Late", due_date=NOW + 600),         # pending, not due yet
        11: schedule_entry("b.py", "Low", priority=-1),
        12: schedule_entry("c.py", "High", priority=5),
        13: schedule_entry("d.py", "Normal"),
        14: schedule_entry("e.py", "Normal2"),
        9: schedule_entry("f.py", "Running", status="running"),
        15: schedule_entry("g.py", "Preparing", status="preparing"),
        16: schedule_entry("h.py", "Due", due_date=NOW - 60),
    })
    queue = build_queue(state, now=NOW)
    # As Run.priority_key: no due date counts as 0, so it goes before a past due date of the same priority
    assert [run["class_name"] for run in queue["runs"]] == [
        "Running", "Preparing", "High", "Normal", "Normal2", "Due", "Low", "Late"]
    assert queue["running"] == [9]
    assert queue["connected"] is True
    first = queue["runs"][0]
    assert first == {"rid": 9, "status": "running", "pipeline": "main", "file": "f.py", "class_name": "Running",
                     "priority": 0, "due_date": None, "flush": False}


def test_mods_notify_and_runs_leave():
    state, calls = state_with({1: schedule_entry("a.py", "A")})
    state.apply({"action": "setitem", "path": [1], "key": "status", "value": "running"})
    assert build_queue(state)["running"] == [1]
    state.apply({"action": "delitem", "path": [], "key": 1})
    assert build_queue(state)["runs"] == []
    assert len(calls) == 3


def test_odd_entries_do_not_break_the_panel():
    state, _ = state_with({1: "not a dict", 2: {"status": "pending", "expid": None, "priority": "high", "due_date": "x"}})
    runs = build_queue(state)["runs"]
    assert runs == [{"rid": 2, "status": "pending", "pipeline": "", "file": None, "class_name": None,
                     "priority": 0, "due_date": None, "flush": False}]


def test_offline_keeps_the_last_queue():
    state, calls = state_with(initial_schedule(100))
    state.disconnected()
    queue = build_queue(state)
    assert queue["connected"] is False
    assert queue["running"] == [100]
    assert len(queue["runs"]) == 4


def test_fake_master_demo_keeps_the_waiting_run():
    import asyncio

    from sipyco.sync_struct import Notifier

    from calibration_hub import fake_master

    async def scenario():
        datasets = Notifier({})
        schedule = Notifier(initial_schedule(fake_master.FIRST_RID))
        task = asyncio.ensure_future(fake_master.demo_loop(datasets, schedule, 0.01))
        await asyncio.sleep(0.2)
        task.cancel()
        state = ScheduleState()
        state.init(schedule.raw_view)
        queue = build_queue(state)
        assert len(queue["running"]) == 1
        assert [run["status"] for run in queue["runs"]] == ["running", "pending", "pending", "pending"]
        assert queue["runs"][-1]["class_name"] == "FakeCMOSBackground"  # due later: last
        # every saved record belongs to a run that was running
        assert all(datasets.raw_view[key][1] for key in datasets.raw_view)

    asyncio.run(scenario())
