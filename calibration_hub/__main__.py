"""Run the hub: python -m calibration_hub [--master-port 3290] ..."""
import argparse
import logging

from aiohttp import web

from . import config
from .server import Hub
from .state import DatasetState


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
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    hub = Hub(args.master_host, args.master_port, DatasetState(config.CALIBRATIONS))
    web.run_app(hub.make_app(), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
