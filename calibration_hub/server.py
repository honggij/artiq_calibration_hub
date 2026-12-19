"""The hub: subscribes to the master's `datasets` and `schedule` notifiers and pushes cards to browsers over a WebSocket.

Read-only: it connects to the notifier port (3250) only. It never opens the
control port (3251) and never changes a dataset.
"""
import asyncio
import json
import logging
import os
import time

from aiohttp import web, WSMsgType
from sipyco.sync_struct import Subscriber

from .cards import build_cards_1762, build_raw
from .schedule import ScheduleState, build_queue
from .summary import jsonable

logger = logging.getLogger(__name__)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
RECONNECT_DELAY = 5.0  # seconds between attempts while the master is offline


class Hub:
    def __init__(self, master_host, master_port, state, schedule=None):
        self.master_host = master_host
        self.master_port = master_port
        self.state = state
        self.state.listeners.append(self._state_changed)
        self.schedule = schedule if schedule is not None else ScheduleState()
        self.schedule.listeners.append(self._schedule_changed)
        self.sockets = set()
        self.connection_changed_at = time.time()
        self._was_connected = False

    # Master side

    async def subscribe_forever(self):
        """Keep a Subscriber connected to the master's `datasets`, reconnecting while it is offline."""
        await self._follow("datasets", self.state)

    async def subscribe_schedule_forever(self):
        """The same for the master's `schedule` (the queue panel)."""
        await self._follow("schedule", self.schedule)

    async def _follow(self, notifier, target):
        """Keep a Subscriber to one notifier connected; target has init, on_mod and disconnected."""
        while True:
            subscriber = Subscriber(notifier, target.init, target.on_mod)
            try:
                await subscriber.connect(self.master_host, self.master_port)
            except OSError as error:
                logger.debug("master %s:%s not reachable: %s", self.master_host, self.master_port, error)
                await asyncio.sleep(RECONNECT_DELAY)
                continue
            logger.info("subscribed to %s on %s:%s", notifier, self.master_host, self.master_port)
            try:
                await subscriber.receive_task
            except Exception:
                logger.error("%s subscriber failed", notifier, exc_info=True)
            finally:
                await subscriber.close()
            logger.warning("lost the master's %s notifier", notifier)
            target.disconnected()
            await asyncio.sleep(RECONNECT_DELAY)

    def snapshot(self, changed=()):
        return {
            "type": "snapshot",
            "master": {
                "connected": self.state.connected,
                "address": "{}:{}".format(self.master_host, self.master_port),
                "since": self.connection_changed_at,
            },
            "cards_1762": build_cards_1762(self.state),
            "raw": build_raw(self.state),
            "queue": build_queue(self.schedule),
            "changed": list(changed),
            "server_time": time.time(),
        }

    def _state_changed(self, changed):
        if self.state.connected != self._was_connected:
            self._was_connected = self.state.connected
            self.connection_changed_at = time.time()
        if changed:
            logger.info("changed: %s", ", ".join(changed))
        self._push(changed)

    def _schedule_changed(self):
        self._push([])

    def _push(self, changed):
        message = encode(self.snapshot(changed))
        for ws in list(self.sockets):
            asyncio.ensure_future(_send(ws, message))

    # Browser side

    async def index(self, request):
        return web.FileResponse(os.path.join(STATIC_DIR, "index.html"))

    async def websocket(self, request):
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.sockets.add(ws)
        try:
            await ws.send_str(encode(self.snapshot()))
            async for message in ws:  # the page sends nothing; this waits until it closes
                if message.type == WSMsgType.ERROR:
                    break
        finally:
            self.sockets.discard(ws)
        return ws

    def make_app(self):
        app = web.Application()
        app.router.add_get("/", self.index)
        app.router.add_get("/ws", self.websocket)
        app.router.add_static("/static/", STATIC_DIR)

        async def start_subscriber(app):
            app["subscribers"] = [asyncio.ensure_future(self.subscribe_forever()),
                                  asyncio.ensure_future(self.subscribe_schedule_forever())]

        async def stop_subscriber(app):
            for task in app["subscribers"]:
                task.cancel()
            for ws in list(self.sockets):
                await ws.close()

        app.on_startup.append(start_subscriber)
        app.on_shutdown.append(stop_subscriber)
        return app


def encode(snapshot):
    """The snapshot as strict JSON: the browser's JSON.parse rejects NaN and Infinity."""
    return json.dumps(jsonable(snapshot), allow_nan=False)


async def _send(ws, message):
    try:
        await ws.send_str(message)
    except (ConnectionError, RuntimeError):
        pass  # the page closed; websocket() removes it
