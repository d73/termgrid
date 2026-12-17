"""Windows process-tree lifetime and gated ConPTY startup."""

import contextlib
import ctypes
import secrets
import threading
from ctypes import wintypes

from backend.pane_session import close_terminal_process

k = ctypes.WinDLL("kernel32", use_last_error=True)


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in (
            "ReadOperationCount",
            "WriteOperationCount",
            "OtherOperationCount",
            "ReadTransferCount",
            "WriteTransferCount",
            "OtherTransferCount",
        )
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits),
        ("IoInfo", IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
k.CreateJobObjectW.restype = wintypes.HANDLE
k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
k.SetInformationJobObject.restype = wintypes.BOOL
k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k.OpenProcess.restype = wintypes.HANDLE
k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
k.AssignProcessToJobObject.restype = wintypes.BOOL
k.CloseHandle.argtypes = [wintypes.HANDLE]
k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
k.CreateEventW.restype = wintypes.HANDLE
k.SetEvent.argtypes = [wintypes.HANDLE]
k.SetEvent.restype = wintypes.BOOL


def check(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


class Job:
    def __init__(self):
        self.lock = threading.Lock()
        self.handle = check(k.CreateJobObjectW(None, None))
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        try:
            check(k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        except Exception:
            self.close()
            raise

    def assign(self, pid):
        process = check(k.OpenProcess(0x100 | 0x1, False, pid))  # SET_QUOTA, TERMINATE
        try:
            check(k.AssignProcessToJobObject(self.handle, process))
        finally:
            k.CloseHandle(process)

    def close(self):
        with self.lock:
            if self.handle:
                k.CloseHandle(self.handle)
                self.handle = None


class Gate:
    def __init__(self, name):
        self.handle = check(k.CreateEventW(None, True, False, name))

    def release(self):
        check(k.SetEvent(self.handle))

    def close(self):
        if self.handle:
            k.CloseHandle(self.handle)
            self.handle = None


def spawn_gated(spawn, stop, bootstrap, command, *, event_prefix):
    """Release the bootstrap only after Windows contains its process tree."""
    name = "Local\\" + event_prefix + secrets.token_hex(16)
    job = gate = process = None
    try:
        job = Job()
        gate = Gate(name)
        process = spawn([*bootstrap, name, *command])
        job.assign(process.pid)
        gate.release()
    except Exception:
        if job is not None:
            with contextlib.suppress(Exception):
                job.close()
        if process is not None:
            with contextlib.suppress(Exception):
                stop(process)
        if gate is not None:
            with contextlib.suppress(Exception):
                gate.close()
        raise
    return process, job, gate


def spawn_gated_pty(spawn, bootstrap, command, *, cwd, env, event_prefix):
    return spawn_gated(
        lambda argv: spawn(argv, cwd=cwd, dimensions=(30, 100), env=env),
        close_terminal_process,
        bootstrap, command, event_prefix=event_prefix,
    )
