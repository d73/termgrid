"""UAC-launched terminal helper. Only the verified TermGrid process can connect."""
import ctypes
import os
import secrets
import sys
import threading
from ctypes import wintypes
from pathlib import Path

from backend.elevated_ipc import connect_to_parent, receive, send


def require_elevation():
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    security = ctypes.WinDLL('advapi32', use_last_error=True)
    api.GetCurrentProcess.restype = wintypes.HANDLE
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    security.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    security.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    token = wintypes.HANDLE()
    elevation = wintypes.DWORD()
    length = wintypes.DWORD()
    if not security.OpenProcessToken(api.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not security.GetTokenInformation(token, 20, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(length)):
            raise ctypes.WinError(ctypes.get_last_error())
        if elevation.value != 1:
            raise PermissionError('Administrator permission was not granted')
    finally:
        api.CloseHandle(token)


def run(address, parent_pid, bootstrap_exe, bootstrap_script, package_path=''):
    require_elevation()
    if package_path:
        sys.path.append(package_path)
    from winpty import PtyProcess
    from backend.winjob import Gate, Job

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    parent = kernel.OpenProcess(0x00100000, False, int(parent_pid))
    if not parent:
        raise ctypes.WinError(ctypes.get_last_error())
    conn = connect_to_parent(address, int(parent_pid))
    lock = threading.Lock()
    job = gate = process = None
    ended = threading.Event()
    def emit(frame):
        with lock:
            send(conn, frame)
    try:
        request = receive(conn)
        if request.get('type') != 'start':
            raise ValueError('Expected terminal start request')
        command, cwd, env = request['command'], request['cwd'], request['env']
        if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
            raise ValueError('Invalid terminal command')
        if not isinstance(cwd, str) or not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
            raise ValueError('Invalid terminal environment')
        event_name = 'Local\\termgrid-admin-' + secrets.token_hex(16)
        job, gate = Job(), Gate(event_name)
        process = PtyProcess.spawn([bootstrap_exe, '-I', bootstrap_script, event_name, *command], cwd=cwd, dimensions=(30, 100), env=env)
        job.assign(process.pid)
        gate.release()
        emit({'type': 'ready'})
        def read_output():
            try:
                while True:
                    text = process.read(4096)
                    if text:
                        emit({'type': 'output', 'text': text})
            except (EOFError, OSError, RuntimeError):
                pass
            finally:
                ended.set()
        threading.Thread(target=read_output, daemon=True).start()
        while not ended.is_set():
            if kernel.WaitForSingleObject(parent, 0) != 0x102:
                break
            if not conn.poll(0.1):
                continue
            frame = receive(conn)
            kind = frame['type']
            if kind == 'input' and isinstance(frame.get('text'), str):
                process.write(frame['text'])
            elif kind == 'resize' and type(frame.get('rows')) is int and type(frame.get('cols')) is int and 1 <= frame['rows'] <= 1000 and 1 <= frame['cols'] <= 1000:
                process.setwinsize(frame['rows'], frame['cols'])
            elif kind == 'interrupt':
                process.sendintr()
            elif kind == 'stop':
                break
            else:
                raise ValueError('Invalid terminal control request')
        if ended.is_set():
            try:
                process.wait()
                emit({'type': 'exit', 'code': process.exitstatus})
            except (OSError, EOFError, RuntimeError):
                pass
    except Exception as exc:
        try:
            emit({'type': 'error', 'message': str(exc)[:500]})
        except (OSError, EOFError):
            pass
        raise
    finally:
        if job:
            job.close()
        if gate:
            gate.close()
        if process:
            try:
                process.close(force=True)
            except (OSError, EOFError, RuntimeError):
                pass
        conn.close()
        kernel.CloseHandle(parent)


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    if len(args) != 5:
        raise SystemExit(2)
    run(*args)

if __name__ == '__main__':
    main()
