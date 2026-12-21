# TermGrid WebView2 host for Windows

The launcher opens this host for workspaces marked `"type": "webview2"`
in [start.jsonc](../README.md#choose-a-window-host-per-workspace). It looks for
the Release build first, then Debug. Without explicit host types the launcher
opens Chrome, and this host can still attach manually to all workspaces. Use a dedicated test service and port.
Opening another client on the same service can affect terminal input ownership.

## Build and test

Install the .NET 8 SDK, WebView2 Runtime and the normal TermGrid Python dependencies.
From the repository root in PowerShell, run

```powershell
dotnet build desktop
dotnet build tests/desktop
python -B -m tests.desktop_smoke
```

Add `--mixed` to the Python command to include headless Chromium alongside
WebView2. This requires Playwright with Chromium installed.

Set `TERMGRID_VISIBLE_SMOKE=1` to exercise visible windows with simulated pointer
input, including drag cancellation, reordering, tear-off and docking.
The smoke test starts a disposable service, a ConPTY pane and a separate loopback
web form. By default it drives hidden native windows, checks interleaved layout and theme
writes, and exercises the Windows close command. It does not test physical
clicks, keyboard focus across visible windows, real sign-in or mixed-DPI displays.

To open the host manually, replace 8792 with the dedicated service port.

```powershell
.\desktop\bin\Debug\net8.0-windows\TermGrid.exe 8792
```

The host connects to IPv4 loopback only. Its WebView2 data lives under
`%LOCALAPPDATA%\TermGrid\WebView2\<port>`. A reused port shares that browser
storage, so reserve a distinct port for each profile. Chrome sign-ins are separate.

## Window behavior

- Drag a workspace tab away from the bar and release to open its own window.
  Drag the detached tab back to the main bar and release at the insertion marker.
  Escape cancels a drag. Dragging along the bar reorders tabs for this session.
  With the selected tab focused, Ctrl+Shift+D detaches or returns it.
  One workspace stays docked.
  The same live WebView moves between windows, preserving unsent text.
- An arrow marks detached tabs. Select one to focus its window. The shortcut and the
  detached window's close command put the same controller back in the main window.
  If a move fails, the host attempts to keep the detached window open.
- Closing the main window asks before closing all views. Save drafts first.
- The workspace list is fixed during a desktop session. Use the standard UI for
  adding, renaming, permanently reordering or removing workspaces, moving panes between
  workspaces and changing teams. Reopen the host after changing the roster.
- Layout writes use a shared Web Lock and the service revision. Each view saves
  only its own workspace and changed preferences. Other open views may need
  reopening to display global preference changes. Tab selection is session-local.
  Every loaded view consumes memory until exit.
