"""A pretend 3DS for testing the relay from the PC, no console needed.

Run from the relay folder:  py tools/fake_3ds.py
It discovers the relay over UDP (or uses --host), says hello and pings a few times.
"""

import argparse
import json
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from clamshell_relay.protocol import DISCOVERY_PORT, DISCOVERY_REQUEST, TCP_PORT  # noqa: E402


def discover(timeout=2.0):
    """Send a discovery packet and return (ip, port, name) of the first relay that answers.

    Windows often doesn't deliver a broadcast back to the same PC, so we also send
    one straight to 127.0.0.1. The real 3DS only needs the broadcast.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(timeout)
    s.sendto(DISCOVERY_REQUEST, ("255.255.255.255", DISCOVERY_PORT))
    s.sendto(DISCOVERY_REQUEST, ("127.0.0.1", DISCOVERY_PORT))
    try:
        data, (ip, _) = s.recvfrom(1024)
    except TimeoutError:
        sys.exit("No relay answered. Is it running? (Run Task > relay: run)")
    reply = json.loads(data)
    return ip, reply["port"], reply["name"]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", help="skip discovery and connect here")
    parser.add_argument("--pings", type=int, default=3)
    args = parser.parse_args()

    if args.host:
        ip, port = args.host, TCP_PORT
    else:
        ip, port, name = discover()
        print(f"found relay {name!r} at {ip}:{port}")

    with socket.create_connection((ip, port), timeout=5) as s:
        f = s.makefile("rwb")
        f.write(b'{"t":"hello","app":"fake-3ds"}\n'); f.flush()
        print("<-", f.readline().decode().strip())
        for _ in range(args.pings):
            f.write(b'{"t":"ping"}\n'); f.flush()
            print("<-", f.readline().decode().strip())
            time.sleep(1)


if __name__ == "__main__":
    main()
