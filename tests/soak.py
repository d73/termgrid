"""Windows endurance check with real activation locks, managed files and bridge sockets, no provider calls."""
import argparse
import asyncio
import ctypes
import gc
import shutil
import threading
import time
import tracemalloc
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.bridge import PaneBridge, read_frame, write_frame
from backend.team_activation import TeamLease
from backend.team_profiles import offline_layout, profile_files
from backend.team_store import TeamStore
from tests._test_paths import ROOT, TEMP


def prepare(store):
    config = store.root / "config"
    config.mkdir(parents=True)
    shutil.copyfile(ROOT / "config/default.template.jsonc", config / "default.template.jsonc")
    directory = {"version": 1, "agents": {}, "teams": {}}
    for name in ("Alpha", "Beta"):
        members = {f"{name}{i}": {"jobTitle": "Peer"} for i in range(32)}
        directory["teams"][name] = {"members": members}
        directory["agents"].update({member: {"ai": "codex"} for member in members})
    store.save(directory, "new")
    return {name: offline_layout(store, store.profile_folder(name), profile_files(directory, name))
            for name in directory["teams"]}


async def cycle(store, name, layout):
    lease = TeamLease(store.root)
    lease.acquire(layout)
    try:
        if store.activation()["activeTeam"] != name:
            raise RuntimeError("Incorrect team owner")
        async with AsyncExitStack() as stack:
            bridges = []
            for pane in layout.panes:
                bridge = PaneBridge(pane)
                info = await bridge.start()
                stack.push_async_callback(bridge.close)
                reader, writer = await asyncio.open_connection("127.0.0.1", int(info["TERMGRID_BRIDGE_PORT"]))
                stack.push_async_callback(writer.wait_closed)
                stack.callback(writer.close)
                await write_frame(writer, {"type": "hello", "token": bridge.token})
                if await read_frame(reader) != {"type": "ready"}:
                    raise RuntimeError("Bridge handshake failed")
                bridges.append(bridge)
            await asyncio.gather(*(bridge.close() for bridge in bridges))
        await asyncio.sleep(0)
        if len(bridges) != 32 or any(b.clients or b.server.is_serving() for b in bridges):
            raise RuntimeError("Bridge cleanup failed")
    finally:
        lease.release([])
    if store.owner.exists():
        raise RuntimeError("Stale team owner")


def sample():
    gc.collect()
    count = ctypes.c_ulong()
    if not ctypes.windll.kernel32.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(count)):
        raise ctypes.WinError()
    return count.value, threading.active_count(), tracemalloc.get_traced_memory()[0]


async def run(switches, hours):
    with TemporaryDirectory(dir=TEMP) as folder:
        store = TeamStore(Path(folder).resolve() / "TermGrid")
        layouts = prepare(store)
        tracemalloc.start(1)
        deadline = time.monotonic() + hours * 3600
        index = 0
        while index <= switches + 2 or time.monotonic() < deadline:
            name = ("Alpha", "Beta")[index % 2]
            await asyncio.wait_for(cycle(store, name, layouts[name]), 60)
            if index == 2:
                baseline = sample()
                print("Baseline handles, threads, traced bytes", baseline, flush=True)
            index += 1
            if index > switches + 3 and time.monotonic() < deadline:
                if index % 60 == 0:
                    print(index - 3, 'switches', sample(), flush=True)
                await asyncio.sleep(min(60, max(0, deadline - time.monotonic())))
        final = sample()
        print(index - 3, "switches after warmup. Final handles, threads, traced bytes", final)
        if any(end - start > limit for start, end, limit in zip(baseline, final, (8, 0, 2_000_000), strict=True)):
            raise RuntimeError("Resource growth exceeded the soak budget")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--switches", type=int, default=100)
    parser.add_argument("--hours", type=float, default=0)
    args = parser.parse_args()
    asyncio.run(run(max(1, args.switches), args.hours))
