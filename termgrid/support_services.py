"""Start the existing dashboard and Gateway tray helper without opening a window."""

import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from termgrid.paths import app_root, data_root

LOG = logging.getLogger(__name__)
OPENER = build_opener(ProxyHandler({}))
_dashboard_child = None
_dashboard_started_at = 0.0
_dashboard_lock = threading.Lock()


def dashboard_ready(port):
    """Recognize the existing dashboard, not merely any listener on the port."""
    try:
        with OPENER.open(f"http://127.0.0.1:{port}/api/services", timeout=2) as response:
            data = json.loads(response.read(1024 * 1024))
        return data.get("local") is True and isinstance(data.get("services"), list)
    except (OSError, ValueError, TypeError, AttributeError, URLError):
        return False


def listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def start_gateway_tray(root, env):
    """Start the single-instance helper only; never launch or sign in to Gateway."""
    helper = Path(env.get("TERMGRID_GATEWAY_HELPER") or root.parent / "ibkr-launcher" / "gateway-tray.ahk")
    port_check = helper.with_name("gateway-port-check.ps1")
    ahk = Path(env.get("TERMGRID_AHK_EXE") or r"C:\Apps\AutoHotkey\v2\AutoHotkey64.exe")
    missing = [str(path) for path in (ahk, helper, port_check) if not path.is_file()]
    if missing:
        LOG.warning("Gateway tray helper was not started; check the missing paths: %s", ", ".join(missing))
        return
    subprocess.Popen(
        [str(ahk), str(helper)],
        cwd=helper.parent,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
    )


def start_dashboard(root, env):
    """Reuse a running dashboard or launch its existing headless Node entry point."""
    with _dashboard_lock:
        _start_dashboard(root, env)


def _start_dashboard(root, env):
    global _dashboard_child, _dashboard_started_at
    try:
        port = int(env.get("DASHBOARD_PORT", "4100"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        LOG.warning("Dashboard was not started; set DASHBOARD_PORT to a valid TCP port.")
        return
    if dashboard_ready(port):
        return
    if _dashboard_child is not None and (
        _dashboard_child.poll() is None or time.monotonic() - _dashboard_started_at < 10
    ):
        return
    if listening(port):
        LOG.warning("Dashboard port %s is in use by an unrecognized service; nothing was started.", port)
        return
    dashboard = Path(env.get("TERMGRID_DASHBOARD_DIR") or root.parent / "localhost-dashboard")
    script = dashboard / "launch.js"
    node = env.get("TERMGRID_NODE_EXE") or shutil.which("node")
    if not node:
        fallback = root.parent / ".tools" / "node24" / "node.exe"
        node = str(fallback) if fallback.is_file() else None
    if not script.is_file() or not node or Path(node).suffix.lower() != ".exe" or not Path(node).is_file():
        LOG.warning("Dashboard was not started; check %s and the Node executable %s.", script, node or "(missing)")
        return
    log_path = data_root() / "launcher-support.log"
    with log_path.open("ab") as log:
        _dashboard_child = subprocess.Popen(
            [str(node), str(script)],
            cwd=dashboard,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        )
        _dashboard_started_at = time.monotonic()


def start_support_services():
    """Attempt both independent helpers, reporting failures without stopping agents."""
    root = app_root()
    env = os.environ.copy()
    env.pop("TERMGRID_BRIDGE_TOKEN", None)
    env.pop("TERMGRID_BRIDGE_PORT", None)
    for name, action in (("Gateway tray helper", start_gateway_tray), ("dashboard", start_dashboard)):
        try:
            action(root, env)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            LOG.warning("%s was not started: %s", name, exc)
