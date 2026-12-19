"""Run the hub: python -m calibration_hub [--master-port 3290] ..."""
import argparse
import logging
import os

from aiohttp import web

from . import config
from .server import Hub
from .state import DatasetState
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="Calibration Hub (read-only)")
    parser.add_argument("--master-host", default=config.MASTER_HOST,
                        help="ARTIQ master address (default: %(default)s)")
    parser.add_argument("--master-port", type=int, default=config.MASTER_NOTIFY_PORT,
                        help="the master's notifier port (default: %(default)s)")
    parser.add_argument("--host", default=config.HTTP_HOST,
                        help="address to serve the page on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=config.HTTP_PORT,
                        help="port to serve the page on (default: %(default)s)")
    parser.add_argument("--db", default=config.DB_PATH,
                        help="SQLite file for the changes table (default: %(default)s)")
    parser.add_argument("--no-db", action="store_true",
                        help="keep no changes table: deltas only for changes seen while the hub runs")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    store = None if args.no_db else Store(args.db)
    if store is not None:
        logging.getLogger(__name__).info("changes table in %s", os.path.abspath(args.db))
    hub = Hub(args.master_host, args.master_port, DatasetState(config.CALIBRATIONS, store))
    try:
        web.run_app(hub.make_app(), host=args.host, port=args.port)
    finally:
        if store is not None:
            store.close()


if __name__ == "__main__":
    main()
