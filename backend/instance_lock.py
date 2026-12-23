"""A kernel-released lock prevents concurrent servers from replacing control state."""

import json
import msvcrt
import os
import time
from contextlib import closing, contextmanager

from backend.paths import DATA_LOCK_NAME, runtime_dir

SERVICE_LOCK_NAME = ".termgrid-service.lock"


class InstanceBusy(RuntimeError):
    pass


def lock_owner(path):
    try:
        with path.open("rb") as stream:
            stream.seek(1)
            owner = json.loads(stream.read(8192))
            return owner if isinstance(owner, dict) else {}
    except (OSError, ValueError):
        return {}


class InstanceLock:
    def __init__(self, path, owner=None, *, record_owner=True):
        self.file = open(path, "a+b")  # noqa: SIM115 -- lock must remain open for the instance lifetime
        try:
            if self.file.seek(0, 2) == 0:
                self.file.write(b"0")
                self.file.flush()
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
        except Exception:
            try:
                self.file.seek(1)
                owner = self.file.read(32).decode('ascii').strip()
            except (OSError, UnicodeError):
                owner = ''
            self.file.close()
            detail = (
                f" (last recorded PID {owner}; may be stale, verify before taking action)"
                if owner.isdecimal() else " (owner PID unavailable)"
            )
            raise InstanceBusy("Another termgrid instance is starting or running" + detail) from None
        # Advisory only: the kernel lock, not this PID, determines ownership.
        try:
            if record_owner:
                payload = str(os.getpid()) if owner is None else json.dumps({"pid": os.getpid(), **owner})
                self.file.seek(1)
                self.file.truncate()
                self.file.write(payload.encode("utf-8"))
                self.file.flush()
        except OSError:
            self.close()
            raise

    @classmethod
    def wait(cls, path, timeout, owner=None, *, record_owner=True, interval=0.02):
        """Retry until the lock is free, raising InstanceBusy once *timeout* seconds have passed."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                return cls(path, owner, record_owner=record_owner)
            except InstanceBusy:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(interval)

    def close(self):
        if self.file:
            self.file.seek(0)
            try:
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self.file.close()
                self.file = None


def locked(path):
    if not path.is_file():
        return False
    try:
        probe = InstanceLock(path, record_owner=False)
    except InstanceBusy:
        return True
    probe.close()
    return False


def service_lock_path(root):
    return runtime_dir(root) / SERVICE_LOCK_NAME


def workspace_lock_path(root, slot="1"):
    if slot != "1":
        if not slot.isascii() or not slot.isdecimal() or len(slot) > 6:
            raise ValueError("Invalid DTU workspace slot")
        return runtime_dir(root) / f".termgrid-workspace-{slot}.lock"
    return runtime_dir(root) / ".termgrid-workspace.lock"


def service_busy(path):
    pid = lock_owner(path).get("pid", "unknown")
    return InstanceBusy(f"TermGrid is already running (service PID {pid}). Close it before starting another layout.")


def check_service_available(root):
    path = service_lock_path(root)
    if locked(path):
        raise service_busy(path)


@contextmanager
def service_lock(root):
    """Own the installation across startup, all layout switches and final shutdown."""
    path = service_lock_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        lock = InstanceLock(path, {})
    except InstanceBusy as exc:
        raise service_busy(path) from exc
    with closing(lock):
        # Older releases only took the per-profile lock.
        legacy = root / "data"
        workspace_busy = any(locked(item) for item in path.parent.glob(".termgrid-workspace*.lock"))
        if workspace_busy or locked(legacy / path.name) or any(
            locked(item) for base in (path.parent, legacy) for item in base.glob(f"*/{DATA_LOCK_NAME}")
        ):
            raise InstanceBusy("Close the existing TermGrid profile before starting TermGrid.")
        yield
