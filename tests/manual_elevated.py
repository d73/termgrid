"""Manual test. Run in your own terminal; this intentionally requests UAC.

Example: python tests/manual_elevated.py approve --shell cmd
         python tests/manual_elevated.py decline --shell powershell
Add --portable <directory containing termgrid-service.exe> to test a portable build.
"""
import argparse
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import winreg
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.elevated_helper import require_elevation
from backend.elevated_process import ElevatedProcess


def plain_terminal(text):
    text = re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)
    return re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)


def refusal_test_unavailable():
    try:
        require_elevation()
    except PermissionError:
        pass
    else:
        return 'The test is already running as administrator.'
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System') as key:
            enabled = winreg.QueryValueEx(key, 'EnableLUA')[0]
            behavior = winreg.QueryValueEx(key, 'ConsentPromptBehaviorAdmin')[0]
    except OSError:
        return 'Windows UAC policy could not be read.'
    if enabled == 0 or behavior == 0:
        return 'Windows policy may elevate administrators without a prompt.'
    return None


def main():
    parser = argparse.ArgumentParser(description='Manual UAC test; run only when ready for a Windows consent prompt.')
    parser.add_argument('decision', choices=('approve', 'decline'))
    parser.add_argument('--shell', choices=('cmd', 'powershell'), required=True)
    parser.add_argument('--portable', type=Path)
    args = parser.parse_args()
    try:
        require_elevation()
        caller_elevated = True
    except PermissionError:
        caller_elevated = False
    print(f'Test runner administrator token: {caller_elevated}', flush=True)
    if args.decision == 'decline':
        reason = refusal_test_unavailable()
        if reason:
            raise SystemExit(f'SKIPPED: {reason} A real decline test needs a non-elevated terminal and a policy that prompts.')
    shell = os.environ.get('COMSPEC') if args.shell == 'cmd' else shutil.which('powershell.exe')
    if not shell or not Path(shell).is_file():
        raise RuntimeError('Selected shell is not installed')
    expression = ("$p=[Security.Principal.WindowsPrincipal]"
                  "[Security.Principal.WindowsIdentity]::GetCurrent();"
                  "if($p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator))"
                  "{Write-Output 'TERMGRID_ADMIN_TRUE'}else{Write-Output 'TERMGRID_ADMIN_FALSE'}")
    environment = os.environ.copy()
    environment.pop('TERMGRID_CMD_RAW', None)
    if args.shell == 'cmd':
        powershell = shutil.which('powershell.exe')
        if not powershell:
            raise RuntimeError('PowerShell is required to verify the administrator token')
        environment['TERMGRID_CMD_RAW'] = subprocess.list2cmdline([powershell, '-NoProfile', '-Command', expression])
        command = [shell, '/d', '/s', '/q', '/k']
    else:
        command = [shell, '-NoLogo', '-NoProfile', '-NoExit', '-Command', expression]
    definition = {'command': command, 'cwd': str(ROOT)}
    original_executable = sys.executable
    had_frozen = hasattr(sys, 'frozen')
    original_frozen = getattr(sys, 'frozen', None)
    process = None
    try:
        if args.portable:
            service = args.portable.resolve() / 'termgrid-service.exe'
            if not service.is_file():
                raise RuntimeError('Portable directory does not contain termgrid-service.exe')
            sys.executable = str(service)
            sys.frozen = True
        print(f'If Windows requests administrator permission, choose {args.decision.upper()} for the {args.shell} test.', flush=True)
        try:
            process = ElevatedProcess(definition, environment)
        except RuntimeError as exc:
            if args.decision == 'decline' and 'declined' in str(exc).lower():
                print('PASS: Windows refusal was reported and no shell was started.')
                return
            raise
        if args.decision == 'decline':
            raise RuntimeError('Elevation unexpectedly succeeded; the decline test failed')
        chunks = queue.Queue()
        def consume():
            try:
                while True:
                    chunks.put(process.read(4096))
            except EOFError:
                chunks.put(None)
        threading.Thread(target=consume, daemon=True).start()
        output = ''
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                chunk = chunks.get(timeout=1)
            except queue.Empty:
                continue
            if chunk is None:
                break
            output += chunk
            plain = plain_terminal(output)
            if re.search(r'(?m)^TERMGRID_ADMIN_TRUE\s*$', plain):
                print('PASS: the shell reports an administrator token.')
                break
            if re.search(r'(?m)^TERMGRID_ADMIN_FALSE\s*$', plain):
                raise RuntimeError('The launched shell is not an administrator')
        else:
            raise RuntimeError('Timed out waiting for the shell token check')
        if not re.search(r'(?m)^TERMGRID_ADMIN_TRUE\s*$', plain_terminal(output)):
            raise RuntimeError('Shell ended without reporting its administrator token')
    finally:
        if process:
            process.close(force=True)
            deadline = time.monotonic() + 10
            while process.isalive() and time.monotonic() < deadline:
                time.sleep(0.1)
            if process.isalive():
                raise RuntimeError('Helper did not stop within 10 seconds')
        sys.executable = original_executable
        if had_frozen:
            sys.frozen = original_frozen
        elif hasattr(sys, 'frozen'):
            del sys.frozen

if __name__ == '__main__':
    main()
