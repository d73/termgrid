"""Pane state transitions shared by startup, process exit and shutdown."""


class PaneLifecycle:
    def __init__(self):
        self._status = "stopped"
        self._start_error = None
        self._exit_code = None
        self._team_stopping = False

    @property
    def status(self):
        return self._status

    @property
    def start_error(self):
        return self._start_error

    @property
    def exit_code(self):
        return self._exit_code

    @property
    def team_stopping(self):
        return self._team_stopping

    def begin_team_shutdown(self):
        self._team_stopping = True

    def starting(self):
        self._status = "starting"
        self.clear_start_error()

    def clear_start_error(self):
        self._start_error = None

    def failed(self, message):
        self._start_error = message
        self._status = "failed"

    def running(self):
        self.clear_start_error()
        self._exit_code = None
        self._status = "running"

    def stopped(self):
        self._status = "stopped"

    def exited(self, code):
        self._exit_code = code
        self._status = "exited" if self._status == "running" else "stopped"
