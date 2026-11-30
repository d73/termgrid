"""Deterministic PTY traffic for the screen-parser benchmark."""

import contextlib
import json
import os
import socket
import struct
import sys
import threading
import time
from pathlib import Path

BATCHES = 360
STEP = 0.1
BATCH = "\x1b[34mbench output\x1b[0m " + "abcdefghij" * 6 + "\n"


def bridge_shutdown(stop, port, token):
    with socket.create_connection(("127.0.0.1", int(port)), timeout=5) as connection, connection.makefile("rb") as wire:
        for message in ({"type": "hello", "token": token}, {"type": "wait_shutdown"}):
            payload = json.dumps(message).encode()
            connection.sendall(struct.pack("!I", len(payload)) + payload)
            connection.settimeout(None)
            size = struct.unpack("!I", wire.read(4))[0]
            response = json.loads(wire.read(size))
        if response.get("type") == "shutdown":
            stop.set()


def write_traffic(stop, start_file):
    while not stop.wait(0.02):
        if start_file.exists():
            break
    start = time.monotonic()
    for index in range(BATCHES):
        if stop.wait(max(0, start + index * STEP - time.monotonic())):
            return
        marker = f"PARSER_TICK:{time.time_ns()}\n" if index % 10 == 0 else ""
        sys.stdout.write(BATCH * 12 + marker)
        sys.stdout.flush()
    start_file.with_name(f"done-{os.environ['TERMGRID_PANE_ID']}").touch()


def acknowledge_input():
    for line in sys.stdin:
        print(f"PARSER_ACK:{line.strip()}", flush=True)


if __name__ == "__main__":
    stop = threading.Event()
    if "TERMGRID_BRIDGE_PORT" in os.environ:
        threading.Thread(
            target=bridge_shutdown,
            args=(stop, os.environ["TERMGRID_BRIDGE_PORT"], os.environ["TERMGRID_BRIDGE_TOKEN"]),
            daemon=True,
        ).start()
    threading.Thread(target=write_traffic, args=(stop, Path(sys.argv[1])), daemon=True).start()
    threading.Thread(target=acknowledge_input, daemon=True).start()
    with contextlib.suppress(KeyboardInterrupt):
        stop.wait()
