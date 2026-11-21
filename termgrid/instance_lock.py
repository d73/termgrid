"""A kernel-released lock prevents concurrent servers from replacing control state."""

import msvcrt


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
            self.file.close()
            raise RuntimeError("Another termgrid instance is starting or running") from None

    def close(self):
        if self.file:
            self.file.seek(0)
            try:
                msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
            finally:
                self.file.close()
                self.file = None
