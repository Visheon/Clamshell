"""Entry point: `python -m clamshell_relay` starts the relay."""

import argparse
import asyncio
import logging
import socket

from . import VERSION
from .discovery import start_discovery
from .protocol import TCP_PORT
from .server import RelayServer


async def main(pc_name: str, port: int):
    relay = RelayServer(pc_name)
    server = await relay.start(port=port)
    discovery = await start_discovery(pc_name, tcp_port=port)
    logging.info("Clamshell relay %s running as %r. Press Ctrl+C to stop.", VERSION, pc_name)
    try:
        async with server:
            await server.serve_forever()
    finally:
        discovery.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Clamshell relay")
    parser.add_argument("--name", default=socket.gethostname(), help="name shown on the 3DS")
    parser.add_argument("--port", type=int, default=TCP_PORT, help="TCP port")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s",
                        datefmt="%H:%M:%S")
    try:
        asyncio.run(main(args.name, args.port))
    except KeyboardInterrupt:
        pass
