"""Confirm recovery only for the same Windows process that recorded the profile lock."""

import _winapi
import ctypes
import os
from contextlib import contextmanager

from backend.instance_lock import lock_owner, locked


@contextmanager
def verified_owner(lock, profile):
    owner = lock_owner(lock)
    pid = owner.get("pid")
    if (type(pid) is not int or not 0 < pid < 2**32 or pid == os.getpid()
            or owner.get("profile") != profile or not owner.get("created")):
        yield None
        return
    try:
        # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE | SYNCHRONIZE
        handle = _winapi.OpenProcess(0x101001, False, pid)
    except OSError:
        yield None
        return
    try:
        times = [ctypes.c_ulonglong() for _ in range(4)]
        ok = ctypes.windll.kernel32.GetProcessTimes(ctypes.c_void_p(handle), *map(ctypes.byref, times))
        if ok and times[0].value == owner["created"] and locked(lock) and lock_owner(lock) == owner:
            yield handle, owner
        else:
            yield None
    finally:
        _winapi.CloseHandle(handle)


def offer_stop(lock, env, recovered):
    with verified_owner(lock, env["DTU_CHAT_ID"]) as target:
        if target is None:
            return
        handle, owner = target
        pid = owner["pid"]
        message = (f'{env["DTU_CHAT_TEAM"]} already has an aiChat process that is not ready.\n\n'
                   f'Force quit aiChat (PID {pid})? Active work may be lost.')
        # Yes/No, warning, default No, foreground.
        if ctypes.windll.user32.MessageBoxW(None, message, "DTU – Team start blocked", 0x10134) != 6:
            return
        if recovered() or not locked(lock) or lock_owner(lock) != owner:
            raise RuntimeError("aiChat recovered or changed. Try starting the team again.")
        _winapi.TerminateProcess(handle, 1)
        if _winapi.WaitForSingleObject(handle, 5000):
            raise RuntimeError(f"Could not verify aiChat PID {pid} stopped.")
        raise RuntimeError(f"Stopped aiChat PID {pid}. Start the team again.")
