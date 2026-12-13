"""Run the selected profile's trusted pre-spawn command."""

import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryFile


HOOK_TIMEOUT = 30
RULES_IMPORT_TIMEOUT = 30
# Match the dChatroom startup importer protocol limit.
RULES_IMPORT_MAX_BYTES = 256 * 1024
HOOK_ACTIVE = "TERMGRID_STARTUP_HOOK_ACTIVE"
MAX_OUTPUT = 4000


def reject_recursive_launch():
    if os.environ.get(HOOK_ACTIVE) == "1":
        raise RuntimeError("startup_cmd cannot start or restart TermGrid from inside a startup hook")


def run_command(argv, root, env, output, *, timeout, stdin=subprocess.DEVNULL, cwd=None):
    options = dict(cwd=root if cwd is None else cwd, env=env, shell=False, stdin=stdin,
                   stdout=output, stderr=subprocess.STDOUT)
    if os.name != "nt":
        return subprocess.run(argv, timeout=timeout, **options).returncode

    from backend.winjob import spawn_gated

    if getattr(sys, "frozen", False):
        python = root / "_bootstrap" / "python.exe"
        script = root / "_bootstrap" / "pane_bootstrap.py"
    else:
        # Avoid a venv redirector spawning the bootstrap outside the Job Object.
        python = Path(sys._base_executable).with_name("python.exe")
        script = Path(__file__).with_name("pane_bootstrap.py")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    process, job, gate = spawn_gated(
        lambda command: subprocess.Popen(
            command, startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW, **options,
        ),
        lambda child: child.kill(),
        [str(python), "-I", str(script)], ["--hidden", *argv], event_prefix="termgrid-startup-",
    )
    try:
        return process.wait(timeout=timeout)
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
            returncode = run_command([str(path), *args], root, env, output, timeout=HOOK_TIMEOUT)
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


def import_dchatroom_rules(layout, root):
    rules_file = layout.dchatroom_rules_file
    if rules_file is None:
        return

    install = layout.dchatroom_install_dir
    room = layout.dchatroom_data_dir
    program = install / "run.py"
    python = install / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    if not python.is_file() or not program.is_file():
        raise RuntimeError(f"dChatroom rules import: installation is incomplete at {install}")
    if not room.is_dir():
        raise RuntimeError(f"dChatroom rules import: room data directory does not exist: {room}")
    if not rules_file.is_file():
        raise RuntimeError(f"dChatroom rules import: rules file does not exist or is not a regular file: {rules_file}")
    try:
        with rules_file.open("rb") as source:
            rules = source.read(RULES_IMPORT_MAX_BYTES + 1)
    except OSError as exc:
        raise RuntimeError(f"dChatroom rules import: could not read rules file: {rules_file}") from exc
    if len(rules) > RULES_IMPORT_MAX_BYTES:
        raise RuntimeError(f"dChatroom rules import: rules file exceeds {RULES_IMPORT_MAX_BYTES} bytes: {rules_file}")

    argv = [str(python), str(program), "--data-dir", str(room), "--import-rules-stdin"]
    # The dChatroom CLI owns target authentication, rules validation and redaction.
    # A file-backed stdin lets the timeout fire even when the child stops reading.
    with TemporaryFile(dir=layout.data_dir) as stdin, TemporaryFile(dir=layout.data_dir) as output:
        stdin.write(rules)
        stdin.seek(0)
        try:
            returncode = run_command(argv, root, os.environ.copy(), output,
                                     timeout=RULES_IMPORT_TIMEOUT, stdin=stdin, cwd=install)
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"dChatroom rules import timed out after {RULES_IMPORT_TIMEOUT:g} seconds for {room}. "
                "The import outcome is unknown."
            ) from None
        except OSError as exc:
            raise RuntimeError(f"dChatroom rules import: could not start the importer at {install}") from exc
        if returncode == 0:
            return
        output.seek(0)
        details = output.read(MAX_OUTPUT).decode("utf-8", errors="replace").strip()
    message = f"dChatroom rules import failed for {room} (exit code {returncode})."
    if details:
        message += f"\n{details}"
    raise RuntimeError(message)
