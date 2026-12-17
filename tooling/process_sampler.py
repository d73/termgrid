"""Measure Windows process costs for one live TermGrid profile or a disposable benchmark.

In the checkout, use the TermGrid Python interpreter to install the optional extra:
  python -m pip install "./tooling/python[process-sampler]"
Then run:
  python -m tooling.process_sampler --app-root PATH --profile NAME --aichat-port PORT
  python -m tooling.process_sampler --app-root PATH --profile NAME --synthetic
The synthetic mode also needs the existing benchmark's Playwright dependencies.
Each run writes a CSV and checkpointed JSON summary under logs/runtime/NAME/process-samples.
"""

import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.request import Request

from backend.instance import OPENER, live_records
from backend.paths import profile_data_dir

try:
    import psutil
except ModuleNotFoundError:
    psutil = None

GROUPS = ("server", "bootstrap", "wrapper", "agent", "console", "chrome", "other", "uncertain")
CONSOLES = {"conhost.exe", "openconsole.exe", "winpty-agent.exe"}
PYTHONS = {"python.exe", "pythonw.exe"}
AGENTS = {"codex.exe", "claude.exe", "agy.exe", "antigravity.exe", "gemini.exe", "qwen.exe", "kilo.exe"}
WRAPPERS = {"wrapper.py", "managed.py", "pty_bridge.py"}
TOKEN = re.compile(rb'window\.__SESSION_TOKEN__="([0-9a-f]{64})"')


def read_url(port, path, headers=None):
    request = Request(f"http://127.0.0.1:{port}{path}", headers=headers or {})
    with OPENER.open(request, timeout=1) as response:
        return response.read(2**20)


def activity(port, names):
    """Use the same local session handshake as the aiChat web UI."""
    try:
        ready = json.loads(read_url(port, "/api/ready"))
        if ready.get("service") != "aichat" or ready.get("ready") is not True:
            return None
        token = TOKEN.search(read_url(port, "/"))
        if token is None or not names:
            return None
        epoch = token[1].decode()
        status = json.loads(read_url(port, "/api/status", {"X-Session-Token": epoch}))
        agents = [status.get(name) for name in names]
        known = [agent["busy"] for agent in agents if isinstance(agent, dict)
                 and agent.get("available") is True and agent.get("activity_known") is True
                 and agent.get("needs_input") is False and type(agent.get("busy")) is bool]
    except (OSError, ValueError, AttributeError, KeyError):
        return None
    return epoch, sum(known), len(known) == len(names)


@dataclass(frozen=True)
class Process:
    pid: int
    parent: int
    started: float
    name: str
    args: tuple | None
    cpu: float | None
    private: int | None
    working: int | None

    @property
    def key(self):
        return self.pid, self.started

    @property
    def scripts(self):
        return {Path(arg).name.lower() for arg in self.args or ()}


def snapshot():
    result = {}
    psutil.process_iter.cache_clear()
    for process in psutil.process_iter(("pid", "ppid", "create_time", "name", "cpu_times", "memory_info")):
        info = process.info
        if any(info[key] is None for key in ("ppid", "create_time", "name")):
            continue
        name = info["name"].lower()
        args = ()
        if name in PYTHONS or name == "chrome.exe":
            try:
                args = tuple(process.cmdline())
            except psutil.Error:
                args = None
        cpu, memory = info["cpu_times"], info["memory_info"]
        result[process.pid] = Process(
            process.pid, info["ppid"], info["create_time"], name, args,
            cpu.user + cpu.system if cpu is not None else None,
            getattr(memory, "private", None), getattr(memory, "rss", None),
        )
    return result


def lineage(processes):
    children = defaultdict(list)
    for process in processes.values():
        parent = processes.get(process.parent)
        if parent is not None and parent.started <= process.started and parent.pid != process.pid:
            children[parent.pid].append(process)
    return children


def option(args, name):
    for index, arg in enumerate(args or ()):
        if arg.startswith(name + "="):
            return arg.split("=", 1)[1]
        if arg == name and index + 1 < len(args):
            return args[index + 1]
    return None


def listener(port):
    owners = {item.pid for item in psutil.net_connections(kind="tcp4") if item.status == psutil.CONN_LISTEN
              and item.laddr.port == port and item.laddr.ip == "127.0.0.1" and item.pid}
    return next(iter(owners)) if len(owners) == 1 else None


def scope(processes, roots, *, exclude=()):
    children = lineage(processes)
    queue = deque((process, group, True) for process, group in roots)
    selected = {}
    names = set()
    while queue:
        process, parent_group, root = queue.popleft()
        if process.pid in selected or process.pid in exclude:
            continue
        group = parent_group
        if not root and parent_group != "chrome":
            if process.name in CONSOLES:
                group = "console"
            elif process.name in PYTHONS and "pane_bootstrap.py" in process.scripts:
                group = "bootstrap"
            elif process.name in PYTHONS and WRAPPERS & process.scripts:
                group = "wrapper"
                name = option(process.args, "--name")
                if name:
                    names.add(name.casefold())
            elif process.args is None:
                group = "uncertain"
            elif process.name in AGENTS or parent_group in {"agent", "wrapper"}:
                group = "agent"
            else:
                group = "other"
        selected[process.pid] = (process, group)
        queue.extend((child, group, False) for child in children[process.pid])
    return selected, names


def bootstrap_roots(scoped):
    return sum(group == "bootstrap" and scoped.get(process.parent, (None, None))[1] != "bootstrap"
               for process, group in scoped.values())


def chrome_roots(processes, profile):
    expected = os.path.normcase(str(profile.resolve()))
    return [process for process in processes.values() if process.name == "chrome.exe"
            and option(process.args, "--type") is None
            and (directory := option(process.args, "--user-data-dir"))
            and os.path.normcase(os.path.abspath(directory)) == expected]


def qualification(previous, current, seconds, mode):
    if previous is None or current is None or previous[0] != current[0]:
        return 0
    if mode == "active":
        return seconds if min(previous[1], current[1]) >= 3 else 0
    return seconds if previous[1:] == current[1:] == (0, True) else 0


class Recording:
    def __init__(self, directory, mode, metadata):
        self.mode = mode
        self.start = time.monotonic()
        self.time = defaultdict(float)
        self.totals = defaultdict(lambda: defaultdict(float))
        self.previous = {}
        self.summary = {"mode": mode, "state": "running", **metadata}
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
        self.path = directory / f"{stamp}-{mode}.json"
        self.stream = self.path.with_suffix(".csv").open("x", encoding="utf-8", newline="")
        self.fields = ("utc", "elapsedSeconds", "activity", "busyAgents", "browserRoots", "paneBootstraps", "group",
                       "processes", "cpuSeconds", "privateBytes", "workingSetBytes",
                       "cpuObserved", "privateObserved", "workingSetObserved", "appeared", "disappeared")
        self.writer = csv.DictWriter(self.stream, self.fields)
        self.writer.writeheader()

    def sample(self, scoped, state, seconds, busy, browsers):
        groups = defaultdict(list)
        panes = bootstrap_roots(scoped)
        current = {process.key: (process, group) for process, group in scoped.values()}
        for key, (process, group) in current.items():
            previous = self.previous.get(key)
            before = previous[0].cpu if previous is not None and previous[1] == group else None
            delta = process.cpu - before if process.cpu is not None and before is not None else None
            groups[group].append((process, delta, key not in self.previous))
        self.time[state] += seconds
        for group in GROUPS:
            samples = groups[group]
            cpu = [delta for _, delta, _ in samples if delta is not None and delta >= 0]
            private = [process.private for process, _, _ in samples if process.private is not None]
            working = [process.working for process, _, _ in samples if process.working is not None]
            row = dict(utc=datetime.now(UTC).isoformat(timespec="seconds"),
                       elapsedSeconds=round(time.monotonic() - self.start, 3), activity=state,
                       busyAgents=busy, browserRoots=browsers, paneBootstraps=panes,
                       group=group, processes=len(samples),
                       cpuSeconds=round(sum(cpu), 6), privateBytes=sum(private), workingSetBytes=sum(working),
                       cpuObserved=len(cpu), privateObserved=len(private), workingSetObserved=len(working),
                       appeared=sum(appeared for _, _, appeared in samples),
                       disappeared=sum(old_group == group and key not in current
                                       for key, (_, old_group) in self.previous.items()))
            self.writer.writerow(row)
            total = self.totals[state, group]
            for field in ("cpuSeconds", "appeared", "disappeared"):
                total[field] += row[field]
            for field in ("processes", "privateBytes", "workingSetBytes", "cpuObserved",
                          "privateObserved", "workingSetObserved"):
                total[field] += row[field] * seconds
            total["peakPrivateBytes"] = max(total["peakPrivateBytes"], sum(private))
            total["peakWorkingSetBytes"] = max(total["peakWorkingSetBytes"], sum(working))
        self.previous = current
        self.stream.flush()
        self.checkpoint()

    def checkpoint(self, state="running"):
        intervals = {}
        for mode, seconds in self.time.items():
            if seconds <= 0:
                continue
            groups = {}
            for group in GROUPS:
                record = self.totals[mode, group]
                groups[group] = {
                    field: round(value if field.startswith("peak") or field in {
                        "cpuSeconds", "appeared", "disappeared"
                    } else value / seconds, 3)
                    for field, value in record.items()
                }
            shares = {}
            for field in ("cpuSeconds", "privateBytes", "workingSetBytes"):
                observed = sum(row[field] for row in groups.values())
                shares[field] = {name: round(100 * value / observed, 2) if observed else None
                                 for name, value in {
                                     "bootstrap": groups["bootstrap"][field],
                                     "wrapper": groups["wrapper"][field],
                                     "helpers": groups["bootstrap"][field] + groups["wrapper"][field],
                                     "agent": groups["agent"][field],
                                 }.items()}
            intervals[mode] = {"seconds": round(seconds, 3), "groups": groups, "percentOfObserved": shares}
        result = self.summary | {
            "state": state, "elapsedSeconds": round(time.monotonic() - self.start, 3), "intervals": intervals,
            "coverage": ("Memory is a weighted mean of observations, with missing values omitted from each sum. "
                         "CPU is a lower bound from consecutive samples of the same PID and creation time. "
                         "Processes that start and exit between samples are invisible. Detached or inaccessible "
                         "processes without a verified parent or Chrome profile are outside the observed scope. "
                         "Working-set totals can count shared pages more than once."),
        }
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, self.path)

    def finish(self, state):
        self.stream.close()
        self.checkpoint(state)


def live(recording, data, port, interval, target, expected_agents, expected_panes):
    instances = list(live_records(data, time.monotonic() + 3))
    if len(instances) != 1:
        raise RuntimeError("Expected exactly one verified live TermGrid instance")
    instance = instances[0]
    server_pid = listener(instance.port)
    server = snapshot().get(server_pid)
    if server is None or not instance.is_live(1):
        raise RuntimeError("Could not verify the TermGrid listener process")
    recording.summary.update(instanceId=instance.instance_id, serverPid=server.pid,
                             targetSeconds=target, expectedAgents=expected_agents, expectedPanes=expected_panes)
    previous_time, previous_activity = time.monotonic(), None
    while True:
        processes = snapshot()
        current_server = processes.get(server.pid)
        if current_server is None or current_server.key != server.key:
            return "partial-termgrid-ended"
        if not instance.is_live(2):
            return "partial-termgrid-unverified"
        browsers = chrome_roots(processes, data / "browser-profile")
        selected, names = scope(processes, [(server, "server"), *((browser, "chrome") for browser in browsers)],
                                exclude=sampler_processes(processes))
        ready = len(browsers) == 1 and bootstrap_roots(selected) == expected_panes and len(names) == expected_agents
        status = activity(port, names) if ready else None
        now = time.monotonic()
        seconds = now - previous_time
        state = "waiting"
        for mode in ("idle", "active"):
            if (recording.time[mode] < target and seconds <= interval * 2
                    and qualification(previous_activity, status, seconds, mode)):
                state = mode
                break
        recording.sample(selected, state, seconds, status[1] if status else None, len(browsers))
        if all(recording.time[mode] >= target for mode in ("idle", "active")):
            return "complete"
        previous_time, previous_activity = now, status
        time.sleep(max(0, interval - (time.monotonic() - now)))


def sampler_processes(processes):
    return {process.pid for process in processes.values() if process.name in PYTHONS
            and ("tooling.process_sampler" in (process.args or ()) or "process_sampler.py" in process.scripts)}


def synthetic(recording, browser, interval):
    from tests._test_paths import TEMP

    command = [sys.executable, "-B", "-m", "tests.benchmark_screen_parser", "--panes", "21",
               "--expect-unbridged-disabled"]
    if browser:
        command.extend(("--browser", browser))
    with (
        tempfile.TemporaryDirectory(prefix="termgrid-process-browser-", dir=TEMP) as scratch,
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env=os.environ | {"TEMP": scratch, "TMP": scratch},
                         creationflags=subprocess.CREATE_NO_WINDOW) as benchmark,
    ):
        print(f"Started disposable 21-pane benchmark (PID {benchmark.pid})", flush=True)
        previous = time.monotonic()
        while benchmark.poll() is None:
            processes = snapshot()
            if (owner := processes.get(benchmark.pid)) is not None:
                tree, _ = scope(processes, [(owner, "other")])
                members = [process for process, _ in tree.values()]
                servers = [process for process in members if "backend.service" in (process.args or ())]
                parent_ids = {process.parent for process in servers}
                servers = [process for process in servers if process.pid not in parent_ids]
                browsers = [process for process in members if process.name == "chrome.exe"
                            and option(process.args, "--type") is None and any(
                                arg == "--headless" or arg.startswith("--headless=") for arg in process.args or ()
                            )]
                now = time.monotonic()
                if len(servers) == 1:
                    selected, _ = scope(processes, [(servers[0], "server"),
                                                    *((process, "chrome") for process in browsers)])
                    recording.sample(selected, "synthetic", now - previous, None, len(browsers))
                previous = now
            time.sleep(interval)
        output = benchmark.communicate()[0]
        recording.summary["benchmarkExitCode"] = benchmark.returncode
        if benchmark.returncode != 0:
            return "partial-benchmark-failed"
        result = json.loads(output)
        recording.summary["benchmark"] = {key: result[key] for key in
                                          ("paneCount", "browser", "resizeFrames", "input", "liveOutput")}
        groups = recording.totals["synthetic", "chrome"], recording.totals["synthetic", "bootstrap"]
        return "complete" if all(group["processes"] > 0 for group in groups) else "partial-missing-process-groups"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--app-root", type=Path, required=True, help="TermGrid install containing the profile data")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--aichat-port", type=int)
    parser.add_argument("--expected-agents", type=int, default=11)
    parser.add_argument("--expected-panes", type=int, default=13)
    parser.add_argument("--seconds", type=float, default=600, help="Target for each live activity condition")
    parser.add_argument("--interval", type=float, help="Sample interval. Default is 5s live and 1s synthetic.")
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--browser", help="Chrome executable override for the headless benchmark")
    args = parser.parse_args()
    if psutil is None:
        parser.error("Install psutil >= 6 to run the sampler")
    durations = (args.seconds,) if args.interval is None else (args.seconds, args.interval)
    if os.name != "nt" or not all(math.isfinite(duration) and duration > 0 for duration in durations):
        parser.error("Windows and positive sample durations are required")
    if not args.synthetic and (args.aichat_port is None or not 0 < args.aichat_port < 65536
                               or not 3 <= args.expected_agents <= args.expected_panes):
        parser.error("Live mode requires the aiChat port and at least three expected agent panes")
    data = profile_data_dir(args.app_root.resolve(), args.profile)
    if not data.is_dir():
        parser.error("The selected TermGrid profile data directory does not exist")
    output = data / "process-samples"
    output.mkdir(exist_ok=True)
    recording = Recording(output, "synthetic" if args.synthetic else "live", {"profile": data.name})
    state = "partial-error"
    print(f"Results: {recording.path}", flush=True)
    try:
        if args.synthetic:
            state = synthetic(recording, args.browser, args.interval or 1)
        else:
            state = live(recording, data, args.aichat_port, args.interval or 5,
                         args.seconds, args.expected_agents, args.expected_panes)
    except KeyboardInterrupt:
        state = "partial-interrupted"
    except (OSError, ValueError, RuntimeError, psutil.Error) as error:
        print(f"Sampling stopped: {type(error).__name__}", file=sys.stderr)
    finally:
        recording.finish(state)
    print(state, flush=True)
    return 0 if state == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(main())
