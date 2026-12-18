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

The smoke test starts a disposable service, a ConPTY pane and a separate loopback
web form. It drives hidden native windows, checks interleaved layout and theme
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

- Each workspace loads once on first selection. Detach moves its existing controller
  to a new window and selects the most recent docked workspace. One stays docked.
- An arrow marks detached tabs. Select one to focus its window. Return and the
  detached window's close command put the same controller back in the main window.
  If a move fails, the host attempts to keep the detached window open.
- Closing the main window asks before closing all views. Save drafts first.
- The workspace list is fixed during a desktop session. Use the standard UI for
  adding, renaming, reordering or removing workspaces, moving panes between
  workspaces and changing teams. Reopen the host after changing the roster.
- Layout writes use a shared Web Lock and the service revision. Each view saves
  only its own workspace and changed preferences. Other open views may need
  reopening to display global preference changes. Tab selection is session-local.
  Every loaded view consumes memory until exit.
