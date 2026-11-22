"""A kernel-released lock prevents concurrent servers from replacing control state."""

import msvcrt
import os


class InstanceLock:
    def __init__(self, path):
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
            detail = f" (last recorded PID {owner}; may be stale, verify before taking action)" if owner.isdecimal() else " (owner PID unavailable)"
            raise RuntimeError("Another termgrid instance is starting or running" + detail) from None
        # Advisory only: the kernel lock, not this PID, determines ownership.
        try:
            self.file.seek(1)
            self.file.truncate()
            self.file.write(str(os.getpid()).encode('ascii'))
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
