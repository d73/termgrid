"""Local, process-bound named-pipe transport for elevated terminals."""
import _winapi
import contextlib
import ctypes
import json
import secrets
import time
from ctypes import wintypes
from multiprocessing.connection import Client, PipeConnection
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # CPython's Windows-only base is absent from typeshed. accept_helper also
    # checks its private queue at runtime before taking ownership of a handle.
    class PipeListener:
        _address: str
        _handle_queue: list[int]

        def __init__(self, address: str, backlog: int | None = None) -> None: ...
        def close(self) -> None: ...
else:
    from multiprocessing.connection import PipeListener

MAX_FRAME = 2 * 1024 * 1024
_k = ctypes.WinDLL('kernel32', use_last_error=True)
for _name in ('GetNamedPipeClientProcessId', 'GetNamedPipeServerProcessId'):
    _fn = getattr(_k, _name)
    _fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
    _fn.restype = wintypes.BOOL

class LocalPipeListener(PipeListener):
    def _new_handle(self, first=False):
        flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
        if first:
            flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
        return _winapi.CreateNamedPipe(self._address, flags,
            _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE | _winapi.PIPE_WAIT | 0x8,
            _winapi.PIPE_UNLIMITED_INSTANCES, 65536, 65536, _winapi.NMPWAIT_WAIT_FOREVER, _winapi.NULL)

def peer_pid(connection, server=False):
    value = wintypes.ULONG()
    fn = _k.GetNamedPipeServerProcessId if server else _k.GetNamedPipeClientProcessId
    if not fn(connection.fileno(), ctypes.byref(value)):
        raise ctypes.WinError(ctypes.get_last_error())
    return value.value

def connect_to_parent(address, expected_pid):
    connection = Client(address, family='AF_PIPE')
    if peer_pid(connection, server=True) != expected_pid:
        connection.close()
        raise PermissionError('Administrator terminal pipe server identity mismatch')
    return connection

def send(connection, frame):
    data = json.dumps(frame, ensure_ascii=True, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_FRAME:
        raise ValueError('Administrator terminal frame too large')
    connection.send_bytes(data)

def receive(connection):
    data = connection.recv_bytes(MAX_FRAME)
    frame = json.loads(data.decode('utf-8'))
    if not isinstance(frame, dict) or not isinstance(frame.get('type'), str):
        raise ValueError('Invalid administrator terminal frame')
    return frame

def new_listener():
    address = r'\\.\pipe\termgrid-elevated-' + secrets.token_hex(24)
    return address, LocalPipeListener(address)

def accept_helper(listener, expected_pid, alive, timeout=15):
    """Accept only the exact process created by ShellExecute; never trust pipe names."""
    # CPython's PipeListener exposes no cancellable accept API. Check its
    # private handle layout explicitly so an incompatible Python fails closed.
    handles = getattr(listener, '_handle_queue', None)
    if not isinstance(handles, list) or len(handles) != 1:
        listener.close()
        raise RuntimeError('Unsupported Python named-pipe listener implementation')
    handle = handles.pop(0)
    operation = None
    deadline = time.monotonic() + timeout
    try:
        operation = _winapi.ConnectNamedPipe(handle, overlapped=True)
        while time.monotonic() < deadline:
            if not alive():
                raise RuntimeError('Administrator terminal helper exited during startup')
            if _winapi.WaitForSingleObject(operation.event, 100) == _winapi.WAIT_TIMEOUT:
                continue
            _, error = operation.GetOverlappedResult(True)
            if error:
                raise OSError(error, 'Administrator terminal pipe connection failed')
            connection = PipeConnection(handle)
            handle = None
            if peer_pid(connection) != expected_pid:
                connection.close()
                raise PermissionError('Administrator terminal pipe client identity mismatch')
            return connection
        raise TimeoutError('Administrator terminal helper did not connect')
    finally:
        if handle is not None:
            if operation is not None:
                with contextlib.suppress(OSError):
                    operation.cancel()
                    operation.GetOverlappedResult(True)
            _winapi.CloseHandle(handle)
        listener.close()
