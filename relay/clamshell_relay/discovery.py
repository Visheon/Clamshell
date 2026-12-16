"""UDP discovery: answers a 3DS that is looking for a relay on the LAN."""

import asyncio
import json
import logging

from . import VERSION
from .protocol import DISCOVERY_PORT, DISCOVERY_REQUEST, TCP_PORT

log = logging.getLogger("discovery")


class DiscoveryProtocol(asyncio.DatagramProtocol):
    """asyncio calls datagram_received() for every UDP packet that arrives."""

    def __init__(self, pc_name: str, tcp_port: int):
        self.pc_name = pc_name
        self.tcp_port = tcp_port
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        if data.strip() != DISCOVERY_REQUEST:
            return  # not for us, ignore quietly
        reply = {"t": "here", "name": self.pc_name, "port": self.tcp_port, "relay": VERSION}
        self.transport.sendto(json.dumps(reply).encode("utf-8"), addr)
        log.info("answered discovery from %s", addr[0])


async def start_discovery(pc_name: str, tcp_port: int = TCP_PORT,
                          port: int = DISCOVERY_PORT, host: str = "0.0.0.0"):
    """Start listening for discovery packets. Returns the transport (call .close() to stop)."""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: DiscoveryProtocol(pc_name, tcp_port),
        local_addr=(host, port),
    )
    log.info("discovery listening on UDP %d", port)
    return transport
