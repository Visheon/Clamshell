"""TCP server: one task per connected 3DS, reading lines and answering them."""

import asyncio
import logging

from . import VERSION
from .protocol import MAX_LINE, TCP_PORT, decode, encode

log = logging.getLogger("server")

IDLE_TIMEOUT = 15.0  # seconds of silence before we drop a client (3DS pings every 5 s)


class RelayServer:
    def __init__(self, pc_name: str):
        self.pc_name = pc_name
        self.clients = set()  # StreamWriters of connected 3DS consoles

    async def start(self, host: str = "0.0.0.0", port: int = TCP_PORT):
        """Open the listening socket. Returns the asyncio Server."""
        server = await asyncio.start_server(self.handle_client, host, port, limit=MAX_LINE)
        log.info("listening on TCP %d", port)
        return server

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        """Runs once per connection, until the 3DS leaves or goes quiet."""
        addr = writer.get_extra_info("peername")[0]
        log.info("%s connected", addr)
        self.clients.add(writer)
        try:
            while True:
                line = await asyncio.wait_for(reader.readline(), IDLE_TIMEOUT)
                if not line:
                    break  # the 3DS closed the connection
                try:
                    msg = decode(line)
                except ValueError as e:
                    log.warning("%s sent a bad message: %s", addr, e)
                    continue
                reply = self.handle_message(addr, msg)
                if reply is not None:
                    writer.write(encode(reply))
                    await writer.drain()
        except asyncio.TimeoutError:
            log.info("%s went quiet for %.0f s, dropping it", addr, IDLE_TIMEOUT)
        except (ConnectionError, asyncio.LimitOverrunError, ValueError) as e:
            log.info("%s connection error: %s", addr, e)
        finally:
            self.clients.discard(writer)
            writer.close()
            log.info("%s disconnected", addr)

    def handle_message(self, addr: str, msg: dict):
        """Decide how to answer one message. Returns a reply dict, or None for no reply."""
        kind = msg["t"]
        if kind == "hello":
            log.info("%s says hello (app %s)", addr, msg.get("app", "?"))
            return {"t": "welcome", "name": self.pc_name, "relay": VERSION}
        if kind == "ping":
            return {"t": "pong"}
        log.warning("%s sent unknown message type %r", addr, kind)
        return None
