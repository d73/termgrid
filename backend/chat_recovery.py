"""Allow automatic recovery only for the same Windows process that recorded the profile lock."""

import _winapi
import ctypes
import msvcrt
import os
import time
from contextlib import contextmanager

from backend.instance_lock import lock_owner, locked


@contextmanager
def verified_owner(lock, profile):
    owner = lock_owner(lock)
    pid = owner.get("pid")
    if (type(owner.get("created")) is not int or type(pid) is not int or not 0 < pid < 2**32 or pid == os.getpid()
            or owner.get("profile") != profile or not owner.get("created")):
        yield None
        return
    try:
        # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_DUP_HANDLE | PROCESS_TERMINATE | SYNCHRONIZE
        handle = _winapi.OpenProcess(0x101041, False, pid)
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


def owns_file(handle, owner, lock):
    source = owner.get("lockHandle")
    if type(source) is not int or source <= 0:
        return False
    try:
        copy = _winapi.DuplicateHandle(handle, source, _winapi.GetCurrentProcess(),
                                       0, False, _winapi.DUPLICATE_SAME_ACCESS)
        try:
            fd = msvcrt.open_osfhandle(copy, os.O_RDONLY)
        except OSError:
            _winapi.CloseHandle(copy)
            raise
        try:
            return os.path.samestat(os.fstat(fd), lock.stat())
        finally:
            os.close(fd)
    except (OSError, OverflowError):
        return False


def signal_shutdown(owner):
    """Ask a verified DTU server to exit even if its HTTP listener has closed."""
    name = f"Local\\DTU-chat-{owner['pid']}-{owner['created']}"
    try:
        stop = _winapi.OpenEventW(2, False, name)
    except FileNotFoundError:
        return False
    else:
        try:
            _winapi.SetEvent(stop)
        finally:
            _winapi.CloseHandle(stop)
    return True


def recover_chat(lock, identity, recovered, active):
    """Caller holds the per-profile launch gate. Never trust a PID or port alone."""
    with verified_owner(lock, identity) as target:
        if target is None:
            return
        handle, owner = target

        def orphan():
            return (not recovered() and not active() and locked(lock)
                    and lock_owner(lock) == owner and owns_file(handle, owner, lock))

        # A second launcher may have arrived while a server was still warming up.
        age = time.time() + 11644473600 - owner["created"] / 10_000_000
        if age < 60 or not orphan():
            return
        if _winapi.WaitForSingleObject(handle, 1500) == 0 or not orphan():
            return
        if signal_shutdown(owner):
            if _winapi.WaitForSingleObject(handle, 5000) == 0:
                return
        if orphan():
            _winapi.TerminateProcess(handle, 1)
            if _winapi.WaitForSingleObject(handle, 5000):
                raise RuntimeError("The previous chat server did not release this team.")
