"""A kernel-released lock prevents concurrent servers from replacing control state."""

import json
import msvcrt
import os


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
