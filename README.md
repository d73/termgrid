# termgrid

Local-only terminal grid, under development. The cmd-pane server core is ready for
integration testing; real agent injection and screen-based activity remain unfinished.
Do not use it as a replacement for ConsoleZ yet. The frontend lives in a separate draft PR.

Install a Windows Python environment with `uv sync --group dev`, then use `start.bat`.
The server listens only on `127.0.0.1:8791` (`TERMGRID_PORT` overrides the port).
`stop.bat` refuses to stop running panes; `stop.bat --force` stops them. The control
scripts stop only a server that proves ownership using its per-instance control file.

The data directory defaults to `data/` and may be changed with `TERMGRID_DATA_DIR`.
Pane definitions are local-only in `data/panes.json`; the browser cannot define commands.
For an isolated integration test, create a file with content like:

```json
[{"id":"test","title":"Test","role":"cmd","command":["C:\\Windows\\System32\\cmd.exe","/Q","/K"],"cwd":"C:\\Windows"}]
```

Agent panes can opt into the experimental authenticated PTY injection bridge with
`"ptyBridge": true` and a command that runs the matching agentchattr wrapper branch.
Bridge secrets are passed to the wrapper in its environment and removed before the
agent CLI starts. Screen-based agent activity is not implemented yet.

Run unit tests with `python -m unittest discover -s tests`. On Windows,
`TERMGRID_TEST_CONPTY=1` opts into hidden tests using a disposable command shell,
temporary data under `C:\Users\DL\Documents\Github\Temp`, and a spare loopback port.
The frontend must be present in `static/`; `TERMGRID_STATIC_DIR` can point to a
separate frontend worktree during integration.
