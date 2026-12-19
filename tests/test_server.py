"""The hub against a real sipyco Publisher (what the master runs), and a browser on the WebSocket."""
import asyncio
import json

import pytest

from aiohttp.test_utils import TestClient, TestServer
from sipyco.sync_struct import Notifier, Publisher

from calibration_hub import server
from calibration_hub.config import CALIBRATIONS
from calibration_hub.fake_master import demo_record
from calibration_hub.server import Hub
from calibration_hub.state import DatasetState

KEY = "calibration.1762.upper0.line_offset"


async def start_publisher(datasets):
    publisher = Publisher({"datasets": datasets})
    await publisher.start("127.0.0.1", 0)
    port = publisher.server.sockets[0].getsockname()[1]
    return publisher, port


async def wait_for(condition, timeout=5.0):
    for _ in range(int(timeout / 0.02)):
        if condition():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("timed out")


async def next_snapshot(ws):
    return json.loads(await asyncio.wait_for(ws.receive_str(), 5.0))


def card(snapshot, transition):
    return next(c for c in snapshot["cards_1762"] if c["transition"] == transition)


def test_subscriber_follows_the_master():
    async def scenario():
        first = demo_record("upper0", "line_offset", 1)
        datasets = Notifier({KEY: (True, first), "other": (False, 1.0)})
        publisher, port = await start_publisher(datasets)
        state = DatasetState(CALIBRATIONS)
        hub = Hub("127.0.0.1", port, state)
        task = asyncio.ensure_future(hub.subscribe_forever())
        try:
            await wait_for(lambda: state.connected)
            assert state.current[KEY] == first

            second = demo_record("upper0", "line_offset", 2)
            datasets[KEY] = (True, second)
            await wait_for(lambda: state.current[KEY] == second)
            assert state.previous[KEY] == first

            del datasets[KEY]
            await wait_for(lambda: state.current[KEY] is None)
        finally:
            task.cancel()
            await publisher.stop()

    asyncio.run(scenario())


def test_master_offline_then_back(monkeypatch):
    monkeypatch.setattr(server, "RECONNECT_DELAY", 0.05)

    async def scenario():
        record = demo_record("lower1", "pi_time", 7)
        key = "calibration.1762.lower1.pi_time"
        datasets = Notifier({key: (True, record)})
        publisher, port = await start_publisher(datasets)
        state = DatasetState(CALIBRATIONS)
        hub = Hub("127.0.0.1", port, state)
        task = asyncio.ensure_future(hub.subscribe_forever())
        try:
            await wait_for(lambda: state.connected)
            await publisher.stop()
            await wait_for(lambda: not state.connected)
            assert state.current[key] == record  # last known value kept

            newer = demo_record("lower1", "pi_time", 8)
            datasets[key] = (True, newer)  # changed while the hub was away
            publisher = Publisher({"datasets": datasets})
            await publisher.start("127.0.0.1", port)
            await wait_for(lambda: state.connected)
            assert state.current[key] == newer
            assert state.previous[key] == record
        finally:
            task.cancel()
            await publisher.stop()

    asyncio.run(scenario())


def test_websocket_pushes_a_changed_record():
    async def scenario():
        datasets = Notifier({})
        publisher, port = await start_publisher(datasets)
        hub = Hub("127.0.0.1", port, DatasetState(CALIBRATIONS))
        client = TestClient(TestServer(hub.make_app()))
        await client.start_server()
        try:
            await wait_for(lambda: hub.state.connected)
            page = await client.get("/")
            assert page.status == 200
            assert "Calibration Hub" in await page.text()

            ws = await client.ws_connect("/ws")
            snapshot = await next_snapshot(ws)
            assert snapshot["master"]["connected"] is True
            assert card(snapshot, "upper0")["line_offset"]["saved"] is False

            datasets[KEY] = (True, demo_record("upper0", "line_offset", 41))
            snapshot = await next_snapshot(ws)
            assert snapshot["changed"] == [KEY]
            offset = card(snapshot, "upper0")["line_offset"]
            assert offset["saved"] is True
            assert offset["rid"] == 41
            assert offset["unit"] == "kHz"
            await ws.close()
        finally:
            await client.close()
            await publisher.stop()

    asyncio.run(scenario())


def test_websocket_raw_section_is_strict_json():
    import numpy as np

    async def scenario():
        datasets = Notifier({"cmos_background_image": (True, np.zeros((64, 64))), "scan_x": (False, 0.0)})
        publisher, port = await start_publisher(datasets)
        hub = Hub("127.0.0.1", port, DatasetState(CALIBRATIONS))
        client = TestClient(TestServer(hub.make_app()))
        await client.start_server()
        try:
            await wait_for(lambda: hub.state.connected)
            ws = await client.ws_connect("/ws")
            snapshot = await next_snapshot(ws)
            assert snapshot["raw"] == [{"key": "cmos_background_image", "type": "array", "dtype": "float64",
                                        "shape": [64, 64], "value": None}]

            datasets["scan_x"] = (False, 1.0)  # broadcast only: no push
            datasets["system.dax_bad"] = (True, float("nan"))
            message = await asyncio.wait_for(ws.receive_str(), 5.0)
            assert "NaN" in message
            snapshot = json.loads(message, parse_constant=lambda name: pytest.fail("not strict JSON: " + name))
            assert snapshot["changed"] == ["system.dax_bad"]
            assert {"key": "system.dax_bad", "type": "number", "value": "NaN"} in snapshot["raw"]
            await ws.close()
        finally:
            await client.close()
            await publisher.stop()

    asyncio.run(scenario())


def test_websocket_pushes_the_queue():
    from calibration_hub.fake_master import schedule_entry

    async def scenario():
        datasets = Notifier({})
        schedule = Notifier({5: schedule_entry("a.py", "A", status="running"), 6: schedule_entry("b.py", "B")})
        publisher = Publisher({"datasets": datasets, "schedule": schedule})
        await publisher.start("127.0.0.1", 0)
        port = publisher.server.sockets[0].getsockname()[1]
        hub = Hub("127.0.0.1", port, DatasetState(CALIBRATIONS))
        client = TestClient(TestServer(hub.make_app()))
        await client.start_server()
        try:
            await wait_for(lambda: hub.state.connected and hub.schedule.connected)
            ws = await client.ws_connect("/ws")
            snapshot = await next_snapshot(ws)
            assert snapshot["queue"]["running"] == [5]
            assert [run["rid"] for run in snapshot["queue"]["runs"]] == [5, 6]

            del schedule[5]
            schedule[6]["status"] = "running"
            snapshot = await next_snapshot(ws)
            while snapshot["queue"]["running"] != [6]:  # one push per mod
                snapshot = await next_snapshot(ws)
            assert [run["rid"] for run in snapshot["queue"]["runs"]] == [6]
            await ws.close()
        finally:
            await client.close()
            await publisher.stop()

    asyncio.run(scenario())
