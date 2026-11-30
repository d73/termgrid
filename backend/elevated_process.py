"""Adapter for a per-pane UAC helper and its verified local pipe."""
import ctypes
import importlib.util
import os
import queue
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path

from backend.elevated_ipc import accept_helper, new_listener, receive, send

kernel = ctypes.WinDLL('kernel32', use_last_error=True)
shell = ctypes.WinDLL('shell32', use_last_error=True)
ole = ctypes.WinDLL('ole32')
ole.CoInitializeEx.restype = ctypes.c_long
kernel.GetProcessId.argtypes = [wintypes.HANDLE]
kernel.GetProcessId.restype = wintypes.DWORD
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel.WaitForSingleObject.restype = wintypes.DWORD
kernel.CloseHandle.argtypes = [wintypes.HANDLE]

class ShellExecuteInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', wintypes.HWND),
                ('lpVerb', wintypes.LPCWSTR), ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
                ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE),
                ('lpIDList', ctypes.c_void_p), ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIconOrMonitor', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]

shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
shell.ShellExecuteExW.restype = wintypes.BOOL


def launch_helper(address):
    root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
    bootstrap_exe = root / '_bootstrap' / 'python.exe' if getattr(sys, 'frozen', False) else Path(getattr(sys, '_base_executable', sys.executable))
    bootstrap_script = root / '_bootstrap' / 'pane_bootstrap.py' if getattr(sys, 'frozen', False) else root / 'backend' / 'pane_bootstrap.py'
    if getattr(sys, 'frozen', False):
        executable = Path(sys.executable)
        args = ['--elevated-helper', address, str(os.getpid()), str(bootstrap_exe), str(bootstrap_script), '']
    else:
        executable = bootstrap_exe
        spec = importlib.util.find_spec('winpty')
        if not spec or not spec.origin:
            raise RuntimeError('Administrator terminal requires pywinpty')
        site = str(Path(spec.origin).parent.parent)
        isolated_loader = "import runpy,sys;sys.path.append(sys.argv.pop(1));runpy.run_module('backend.elevated_helper',run_name='__main__')"
        args = ['-I', '-B', '-c', isolated_loader, str(root), address, str(os.getpid()), str(bootstrap_exe), str(bootstrap_script), site]
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000400  # NOCLOSEPROCESS, NO_UI
    info.lpVerb = 'runas'
    info.lpFile = str(executable)
    info.lpParameters = subprocess.list2cmdline(args)
    info.lpDirectory = str(root)
    info.nShow = 0  # hide the helper's console, not the Windows UAC prompt
    initialized = ole.CoInitializeEx(None, 2) >= 0
    try:
        if not shell.ShellExecuteExW(ctypes.byref(info)):
            code = ctypes.get_last_error()
            if code == 1223:
                raise RuntimeError('Administrator permission was declined')
            raise ctypes.WinError(code)
    finally:
        if initialized:
            ole.CoUninitialize()
    if not info.hProcess:
        raise RuntimeError('Windows did not return an administrator helper process')
    return info.hProcess

class ElevatedProcess:
    def __init__(self, definition, environment):
        self.connection = None
        self.handle = None
        self.exitstatus = None
        self._send_lock = threading.Lock()
        self._finished = threading.Event()
        self._output = queue.Queue(maxsize=512)
        address, listener = new_listener()
        try:
            self.handle = launch_helper(address)
            self.pid = kernel.GetProcessId(self.handle)
            if not self.pid:
                raise ctypes.WinError(ctypes.get_last_error())
            self.connection = accept_helper(listener, self.pid, self.isalive)
            send(self.connection, {'type': 'start', 'command': definition['command'], 'cwd': definition['cwd'], 'env': environment})
            if not self.connection.poll(15):
                raise TimeoutError('Administrator terminal did not start')
            frame = receive(self.connection)
            if frame['type'] != 'ready':
                raise RuntimeError(frame.get('message', 'Administrator terminal failed to start'))
            threading.Thread(target=self._receive, daemon=True).start()
        except BaseException:
            listener.close()
            if self.connection:
                self.connection.close()
            if self.handle:
                kernel.CloseHandle(self.handle)
                self.handle = None
            raise

    def _receive(self):
        try:
            while True:
                frame = receive(self.connection)
                if frame['type'] == 'output' and isinstance(frame.get('text'), str):
                    self._output.put(frame['text'])
                elif frame['type'] == 'exit':
                    self.exitstatus = frame.get('code')
                    break
                elif frame['type'] == 'error':
                    self._output.put('\r\nAdministrator terminal error: ' + str(frame.get('message', 'unknown error')) + '\r\n')
                    break
                else:
                    raise ValueError('Invalid administrator terminal output')
        except (EOFError, OSError, ValueError):
            pass
        finally:
            self._finished.set()
            self._output.put(None)

    def _send(self, frame):
        with self._send_lock:
            if not self.connection or self._finished.is_set():
                raise EOFError('Administrator terminal is closed')
            send(self.connection, frame)
    def read(self, _size):
        text = self._output.get()
        if text is None:
            raise EOFError()
        return text
    def write(self, text):
        self._send({'type': 'input', 'text': text})
    def setwinsize(self, rows, cols):
        self._send({'type': 'resize', 'rows': rows, 'cols': cols})
    def sendintr(self):
        self._send({'type': 'interrupt'})
    def isalive(self):
        return bool(self.handle) and kernel.WaitForSingleObject(self.handle, 0) == 0x102
    def wait(self):
        self._finished.wait()
    def close(self, force=False):
        if not self._finished.is_set():
            try:
                self._send({'type': 'stop'})
            except (OSError, EOFError):
                pass
    def __del__(self):
        if self.handle:
            kernel.CloseHandle(self.handle)
            self.handle = None

class HelperJob:
    def __init__(self, process):
        self.process = process
    def close(self):
        self.process.close(force=True)

class NoGate:
    def close(self):
        pass
