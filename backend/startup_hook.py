"""Run the selected profile's trusted pre-spawn command."""

import os
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryFile
from typing import Protocol

HOOK_TIMEOUT = 30
HOOK_ACTIVE = "TERMGRID_STARTUP_HOOK_ACTIVE"
MAX_OUTPUT = 4000


def reject_recursive_launch():
    if os.environ.get(HOOK_ACTIVE) == "1":
        raise RuntimeError("startup_cmd cannot start or restart TermGrid from inside a startup hook")


class FileDescriptor(Protocol):
    def fileno(self) -> int: ...


def run_command(argv, root, env, output, *, cwd=None, stdin: int | FileDescriptor = subprocess.DEVNULL,
                stderr=subprocess.STDOUT, timeout=None, cancel=None):
    input_fd = stdin if isinstance(stdin, int) else stdin.fileno()

    def launch(command, *, startupinfo=None, flags=0):
        return subprocess.Popen(command, cwd=cwd or root, env=env, shell=False, stdin=input_fd, stdout=output,
                                stderr=stderr, startupinfo=startupinfo, creationflags=flags)

    limit = HOOK_TIMEOUT if timeout is None else timeout

    def wait(process):
        if cancel is None:
            return process.wait(timeout=limit)
        deadline = time.monotonic() + limit
        while process.poll() is None:
            if cancel.wait(0.15):
                raise RuntimeError("Draft cancelled.")
            if time.monotonic() >= deadline:
                raise subprocess.TimeoutExpired(argv, limit)
        return process.returncode

    if os.name != "nt":
        with launch(argv) as process:
            try:
                return wait(process)
            finally:
                if process.poll() is None:
                    process.kill()

    from backend.winjob import spawn_gated

    if getattr(sys, "frozen", False):
        python = root / "_bootstrap" / "python.exe"
        script = root / "_bootstrap" / "pane_bootstrap.py"
    else:
        # Avoid a venv redirector spawning the bootstrap outside the Job Object.
        python = Path(getattr(sys, "_base_executable", sys.executable)).with_name("python.exe")
        script = Path(__file__).with_name("pane_bootstrap.py")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    process, job, gate = spawn_gated(
        lambda command: launch(command, startupinfo=startup, flags=subprocess.CREATE_NO_WINDOW),
        lambda child: child.kill(),
        [str(python), "-I", str(script)], ["--hidden", *argv], event_prefix="termgrid-startup-",
    )
    try:
        return wait(process)
    finally:
        job.close()
        gate.close()
        if process.returncode is None:
            process.wait(timeout=2)


def run_startup_hook(layout, root):
    executable, *args = layout.startup_cmd
    path = Path(executable)
    if path.anchor and not path.is_absolute():
        raise RuntimeError("startup_cmd executable must use an absolute or app-relative path")
    path = (root / path).resolve()
    if os.name == "nt" and (len(path.drive) != 2 or path.suffix.lower() != ".exe"):
        raise RuntimeError(f"startup_cmd requires a local .exe on Windows: {path}")
    if not path.is_file():
        raise RuntimeError(f"startup_cmd executable does not exist: {path}")

    env = os.environ | {HOOK_ACTIVE: "1", "TERMGRID_INSTANCE_CONFIG": str(layout.path)}
    # A child retaining an output handle cannot keep the launcher waiting on a pipe after timeout.
    with TemporaryFile(dir=layout.data_dir) as output:
        try:
            returncode = run_command([str(path), *args], root, env, output)
        except subprocess.TimeoutExpired:
            reason = f"timed out after {HOOK_TIMEOUT:g} seconds"
        except OSError as exc:
            raise RuntimeError(f"Could not start startup_cmd ({path}): {exc}") from exc
        else:
            if returncode == 0:
                print(f"startup_cmd completed ({path}).", flush=True)
                return
            reason = f"exited with code {returncode}"
        end = output.seek(0, os.SEEK_END)
        output.seek(max(0, end - MAX_OUTPUT))
        details = output.read(MAX_OUTPUT).decode("utf-8", errors="replace").strip()
    message = f"startup_cmd {reason} ({path})."
    if details:
        message += f"\nCommand output:\n{details}"
    raise RuntimeError(message)
