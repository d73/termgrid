"""Claim the exact Windows loopback socket that the HTTP server will use."""

import errno
import json
import os
import socket
import subprocess
from pathlib import Path


def windows_port_owners():
    if os.name != "nt":
        return {}
    # Inspect listeners only after a bind failure. This snapshot is explanatory.
    command = (
        "ConvertTo-Json -Compress -InputObject @("
        "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
        "Where-Object LocalAddress -In '0.0.0.0','127.0.0.1','::','::1' | ForEach-Object { "
        "$name = (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName; "
        "@{port=$_.LocalPort; pid=$_.OwningProcess; image=$name} })"
    )
    try:
        executable = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / (
            "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        result = subprocess.run(
            [str(executable), "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, timeout=4, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return {
            item["port"]: f"PID {item['pid']} ({item['image'] or 'image unknown'})"
            for item in json.loads(result.stdout)
        }
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return {}


def claim_port(profile, layout, *, fixed, minimum, maximum, preferred=None, dynamic_fallback=False):
    if fixed is not None:
        candidates = (fixed,)
    else:
        automatic = range(minimum, maximum + 1)
        candidates = automatic
        if preferred is not None and preferred in automatic:
            candidates = (preferred, *(candidate for candidate in automatic if candidate != preferred))
    if dynamic_fallback and fixed is None:
        candidates = (*candidates, 0)  # Let Windows reserve a free port before checking occupants.
    for port in candidates:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
        except OSError as error:
            sock.close()
            unavailable = (errno.EADDRINUSE, errno.EACCES, 10013, 10048)
            if error.errno not in unavailable and getattr(error, "winerror", None) not in unavailable:
                raise
        else:
            return sock

    owners = {port: owner for port, owner in windows_port_owners().items() if port in candidates}
    details = [f"{port}: {owner}" for port, owner in sorted(owners.items())]
    missing = len(candidates) - len(owners)
    if missing:
        details.append(f"{missing} port(s) with owner unknown")
    selection = (
        f"fixed port {fixed} is unavailable" if fixed is not None else f"no ports available in {minimum}–{maximum}"
    )
    raise RuntimeError(f"TermGrid profile {profile!r} ({layout}): {selection}. Occupants: {', '.join(details)}.")
