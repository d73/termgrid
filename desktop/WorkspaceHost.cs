using Microsoft.Web.WebView2.Core;
using System.Text.Json;
using System.IO;

namespace TermGrid;

internal sealed class WorkspaceHost(Form main, CoreWebView2Environment environment, string url, bool hidden = false)
{
    static readonly string Release = typeof(WorkspaceHost).Assembly.GetName().Version!.ToString(3);

    internal static string WindowTitle(string? team) =>
        string.IsNullOrWhiteSpace(team) ? $"Derek's TeamUp v{Release}" : $"{team} - Derek's TeamUp";

    internal sealed record View(string Id, CoreWebView2Controller Controller)
    {
        public Form? Window;
        public TaskCompletionSource<JsonElement>? Probe;
        public CoreWebView2 Web => Controller.CoreWebView2;
    }

    readonly Dictionary<Form, (FormBorderStyle Style, FormWindowState State, Rectangle Bounds)> fullscreen = new();

    void ToggleFullscreen(Form form)
    {
        if (fullscreen.Remove(form, out var saved))
        {
            form.WindowState = FormWindowState.Normal;
            form.FormBorderStyle = saved.Style;
            form.Bounds = saved.Bounds;
            form.WindowState = saved.State;
            return;
        }
        var bounds = Screen.FromControl(form).Bounds;
        fullscreen[form] = (form.FormBorderStyle, form.WindowState,
            form.WindowState == FormWindowState.Normal ? form.Bounds : form.RestoreBounds);
        form.WindowState = FormWindowState.Normal;
        form.FormBorderStyle = FormBorderStyle.None;
        form.Bounds = bounds;
    }

    readonly Dictionary<string, View> views = new();
    string[] roster = [];
    readonly List<string> order = new();
    // Closed positions include the gaps left by earlier closes, so restore order is arbitrary.
    readonly SortedDictionary<int, string> closedSlots = new();
    Point dropPoint;
    bool busy, closing;
    internal View? Active { get; private set; }
    readonly List<string> recent = new();

    public async Task Start()
    {
        main.Resize += (_, _) => Resize(main, Active);
        main.Move += (_, _) => Active?.Controller.NotifyParentWindowPositionChanged();
        main.FormClosed += (_, _) => {
            closing = true;
            foreach (var view in views.Values)
            {
                view.Controller.Close();
                view.Window?.Dispose();
            }
        };
        Select(await Load(""));
        Publish();
    }

    static void Resize(Form host, View? view)
    {
        if (view != null && host.WindowState != FormWindowState.Minimized)
            view.Controller.Bounds = host.ClientRectangle;
    }

    async Task<View> Load(string id)
    {
        if (views.TryGetValue(id, out var existing)) return existing;
        var controller = await environment.CreateCoreWebView2ControllerAsync(main.Handle);
        try
        {
            controller.IsVisible = false;
            controller.Bounds = main.ClientRectangle;
            var web = controller.CoreWebView2;
            var source = new Uri(url + "#desktop=" + Uri.EscapeDataString(id));
            var ready = new TaskCompletionSource<View>(TaskCreationOptions.RunContinuationsAsynchronously);
            web.Settings.AreBrowserAcceleratorKeysEnabled = false;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.Settings.IsZoomControlEnabled = false;
            // Keep app accelerators out of browser and OS handlers even when a child frame has focus.
            controller.AcceleratorKeyPressed += (_, e) => {
                var key = ((Keys)e.VirtualKey, Control.ModifierKeys) switch
                {
                    (>= Keys.F1 and <= Keys.F24, Keys.Alt) => "Alt+" + (Keys)e.VirtualKey,
                    (Keys.F11 or Keys.F12 or Keys.F5, Keys.None) => ((Keys)e.VirtualKey).ToString(),
                    (Keys.F5, Keys.Control) => "Ctrl+F5",
                    (Keys.R, Keys.Control) => "Ctrl+R",
                    (Keys.R, Keys.Control | Keys.Shift) => "Ctrl+Shift+R",
                    (Keys.W, Keys.Control) => "Ctrl+W",
                    (Keys.W, Keys.Alt) => "Alt+W",
                    _ => null
                };
                if (key == null) return;
                e.Handled = true;
                if (e.PhysicalKeyStatus.WasKeyDown != 0 || closing) return;
                main.BeginInvoke(() => {
                    if (!closing && controller.IsVisible)
                        web.PostWebMessageAsJson(JsonSerializer.Serialize(new { accelerator = key }));
                });
            };
            web.NavigationStarting += (_, e) => {
                if (!Trusted(e.Uri) || (ready.Task.IsCompleted && e.NavigationKind != CoreWebView2NavigationKind.Reload))
                    e.Cancel = true;
            };
            bool Trusted(string address) => Uri.TryCreate(address, UriKind.Absolute, out var uri)
                && uri.AbsoluteUri == source.AbsoluteUri;
            web.WebMessageReceived += (_, e) => {
                if (!Trusted(e.Source) || closing) return;
                try
                {
                    using var doc = JsonDocument.Parse(e.WebMessageAsJson);
                    var root = doc.RootElement;
                    var action = root.GetProperty("action").GetString();
                    var target = root.GetProperty("target").GetString();
                    if (string.IsNullOrEmpty(target)) return;
                    if (action == "ready" && !ready.Task.IsCompleted)
                    {
                        var ids = root.GetProperty("ids").Deserialize<string[]>();
                        if (ids == null || !ids.Contains(target) || (id != "" && id != target)
                            || (roster.Length > 0 && !roster.SequenceEqual(ids)))
                            throw new InvalidOperationException("Workspace list changed. Reopen the host.");
                        if (id == "")
                            main.Text = WindowTitle(root.TryGetProperty("team", out var team) ? team.GetString() : null);
                        roster = ids;
                        if (order.Count == 0) order.AddRange(ids);
                        ready.SetResult(new View(target, controller));
                    }
                    else if (ready.Task.IsCompletedSuccessfully && roster.Contains(target))
                    {
                        var sender = ready.Task.Result;
                        if (action == "inputStatus" && sender.Id == target)
                            sender.Probe?.TrySetResult(root.Clone());
                        else if (action == "teamTabs" && sender.Id == target)
                        {
                            var ids = root.GetProperty("ids").Deserialize<string[]>();
                            var selected = root.GetProperty("selected").GetString();
                            var team = root.GetProperty("team").GetString();
                            if (ids != null && ids.Contains(target) && selected != null && ids.Contains(selected))
                                _ = UpdateTeamTabs(sender, ids, selected, team,
                                    root.TryGetProperty("deployment", out var request) ? request.GetString() : null);
                        }
                        else if (action is "drag" or "drop" or "cancelDrag")
                            Track(sender, action, target, root);
                        else
                            _ = Dispatch(sender, action, target,
                                root.TryGetProperty("before", out var before) ? before.GetString() : null);
                    }
                }
                catch (Exception ex) { ready.TrySetException(ex); }
            };
            web.Navigate(source.AbsoluteUri);
            var view = await ready.Task.WaitAsync(TimeSpan.FromSeconds(20));
            if (closing) throw new OperationCanceledException();
            views.Add(view.Id, view);
            return view;
        }
        catch { controller.Close(); throw; }
    }

    void Track(View sender, string phase, string target, JsonElement data)
    {
        if (Active == null || (sender != Active && (sender.Window == null || sender.Id != target))) return;
        var point = Point.Empty;
        if (phase != "cancelDrag")
        {
            var source = sender.Window ?? main;
            var screen = source.PointToScreen(new Point(data.GetProperty("x").GetInt32(), data.GetProperty("y").GetInt32()));
            point = main.PointToClient(screen);
            if (phase == "drop") dropPoint = screen;
        }
        Active.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { phase, target, x = point.X, y = point.Y }));
    }

    void Publish()
    {
        var json = JsonSerializer.Serialize(new {
            teamTabs = true, deploymentReady = true, order, closed = closedSlots.Values, detached = views.Values.Where(v => v.Window != null).Select(v => v.Id)
        });
        foreach (var view in views.Values) view.Web.PostWebMessageAsJson(json);
    }

    void Select(View view)
    {
        if (Active != null && Active != view && Active.Window == null)
            Active.Controller.IsVisible = false;
        Active = view;
        recent.Remove(view.Id);
        recent.Insert(0, view.Id);
        Resize(main, view);
        view.Controller.IsVisible = true;
        if (!hidden && main.ContainsFocus) view.Controller.MoveFocus(CoreWebView2MoveFocusReason.Programmatic);
    }

    static void Move(View view, Form target)
    {
        view.Controller.ParentWindow = target.Handle;
        Resize(target, view);
        view.Controller.NotifyParentWindowPositionChanged();
    }

    void Return(View view)
    {
        var window = view.Window!;
        try
        {
            Move(view, main);
            view.Window = null;
            Select(view);
        }
        catch
        {
            view.Window = window;
            Move(view, window);
            throw;
        }
        window.Dispose();
        if (!hidden)
        {
            if (main.WindowState == FormWindowState.Minimized) main.WindowState = FormWindowState.Normal;
            main.Activate();
        }
        Publish();
    }

    void Detach(View view, View next, Point? position = null)
    {
        var window = new Form { Icon = main.Icon, Text = main.Text, ClientSize = main.ClientSize };
        if (position is Point p)
        {
            var area = Screen.FromPoint(p).WorkingArea;
            window.StartPosition = FormStartPosition.Manual;
            // Leave part of the main window accessible even when it was maximized.
            window.Size = new Size(Math.Min(window.Width, area.Width * 4 / 5), Math.Min(window.Height, area.Height * 4 / 5));
            window.Location = new Point(Math.Clamp(p.X - 72, area.Left, area.Right - window.Width),
                Math.Clamp(p.Y - 42, area.Top, area.Bottom - window.Height));
        }
        window.Resize += (_, _) => { if (view.Window == window) Resize(window, view); };
        window.Move += (_, _) => { if (view.Window == window) view.Controller.NotifyParentWindowPositionChanged(); };
        window.FormClosing += (_, e) => {
            if (closing || view.Window != window) return;
            e.Cancel = true;
            // Leave the native close callback before disposing the empty host.
            main.BeginInvoke(() => { if (!closing && view.Window == window) _ = Dispatch(view, "return", view.Id); });
        };
        try
        {
            Move(view, window);
            view.Window = window;
            // An inactive tab was hidden in the main window. Reparenting alone
            // does not make its WebView visible in the new window.
            view.Controller.IsVisible = true;
            Select(next);
            if (!hidden)
            {
                window.Show();
                view.Controller.MoveFocus(CoreWebView2MoveFocusReason.Programmatic);
            }
        }
        catch
        {
            Move(view, main);
            view.Window = null;
            window.Dispose();
            Select(view);
            throw;
        }
        Publish();
    }

    async Task CheckInputs(View builder, string deployment, string[] targets)
    {
        // Recheck earlier workspaces while other terminals finish attaching.
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(90));
        while (!closing)
        {
            var checks = targets.Select(async id => {
                var view = views[id];
                view.Probe = new(TaskCreationOptions.RunContinuationsAsynchronously);
                try
                {
                    view.Web.PostWebMessageAsJson("{\"checkInput\":true}");
                    var result = await view.Probe.Task.WaitAsync(timeout.Token);
                    builder.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { deployment, result }));
                    return result.GetProperty("usable").GetBoolean();
                }
                finally { view.Probe = null; }
            });
            if ((await Task.WhenAll(checks)).All(ok => ok)) return;
            await Task.Delay(250, timeout.Token);
        }
        throw new OperationCanceledException();
    }

    async Task UpdateTeamTabs(View builder, string[] ids, string selected, string? team, string? deployment)
    {
        // A tab load can finish while the backend prepares the selected team.
        while (busy && !closing) await Task.Delay(20);
        if (closing || views.GetValueOrDefault(builder.Id) != builder) return;
        busy = true;
        string? failure = null;
        try
        {
            if (builder.Window != null) Return(builder);
            Select(builder);
            foreach (var old in views.Values.Where(view => view != builder).ToArray())
            {
                views.Remove(old.Id);
                old.Controller.Close();
                old.Window?.Dispose();
            }
            recent.Clear();
            roster = ids;
            closedSlots.Clear();
            order.Clear();
            order.AddRange(ids);
            main.Text = WindowTitle(team);
            Publish();
            if (deployment != null)
            {
                var targets = ids.Where(id => id != builder.Id).ToArray();
                foreach (var target in targets)
                {
                    builder.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { deployment, loading = target }));
                    await Load(target);
                }
                await CheckInputs(builder, deployment, targets);
            }
            if (selected != builder.Id) Select(await Load(selected));
            Publish();
        }
        catch (Exception ex) when (!closing)
        {
            failure = ex is OperationCanceledException ? "Timed out waiting for workspace input." : ex.Message;
            if (deployment == null)
                builder.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { error = failure }));
        }
        finally { busy = false; }
        if (deployment != null && !closing)
            builder.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { deployment, finished = true, failure }));
    }

    async Task ReplaceSession()
    {
        // The service keeps its port but every old view holds an obsolete session token.
        var previous = views.Values.ToArray();
        var previousRoster = roster;
        var previousOrder = order.ToArray();
        views.Clear();
        order.Clear();
        roster = [];
        View next;
        try { next = await Load(""); }
        catch
        {
            roster = previousRoster;
            order.Clear();
            order.AddRange(previousOrder);
            foreach (var view in previous) views.Add(view.Id, view);
            throw;
        }
        Active = null;
        closedSlots.Clear();
        recent.Clear();
        foreach (var view in previous)
        {
            view.Controller.Close();
            view.Window?.Dispose();
        }
        Select(next);
        Publish();
    }

    internal bool Empty => order.Count == 0;

    async Task CloseEmpty(View view)
    {
        if (order.Count == 1)
        {
            order.Clear();
            main.Close();
            return;
        }
        if (Active == view)
        {
            var remaining = recent.Concat(order).Where(id => id != view.Id && order.Contains(id));
            var next = await Load(remaining.FirstOrDefault(id => views.GetValueOrDefault(id)?.Window == null)
                ?? remaining.First());
            if (next.Window != null) Return(next);
            else Select(next);
        }
        var slot = order.IndexOf(view.Id);
        foreach (var gap in closedSlots.Keys)
            if (gap <= slot) slot++;
        closedSlots.Add(slot, view.Id);
        order.Remove(view.Id);
        recent.Remove(view.Id);
        views.Remove(view.Id);
        view.Controller.Close();
        view.Window?.Dispose();
        Publish();
    }

    async Task Dispatch(View sender, string? action, string target, string? before = null)
    {
        if (closing) return;
        if (busy)
        {
            sender.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { error = "Workspace is loading. Try again shortly." }));
            return;
        }
        busy = true;
        try
        {
            if (action == "restoreWorkspace" && sender.Controller.IsVisible &&
                views.GetValueOrDefault(sender.Id) == sender && closedSlots.ContainsValue(target))
            {
                var slot = closedSlots.First(pair => pair.Value == target).Key;
                var index = slot - closedSlots.Keys.Count(gap => gap < slot);
                var restored = await Load(target);
                order.Insert(index, target);
                closedSlots.Remove(slot);
                Select(restored);
                if (!hidden) main.Activate();
                Publish();
                return;
            }
            if (!order.Contains(target)) return;
            if (target == sender.Id && sender.Controller.IsVisible &&
                action is "fullscreen" or "close" or "refresh" or "reload" or "zoomIn" or "zoomOut")
            {
                await Task.Yield();
                if (closing || views.GetValueOrDefault(target) != sender) return;
                var form = sender.Window ?? main;
                switch (action)
                {
                    case "fullscreen": ToggleFullscreen(form); break;
                    case "close": form.Close(); break;
                    case "refresh": sender.Web.Reload(); break;
                    case "reload": await sender.Web.CallDevToolsProtocolMethodAsync("Page.reload", "{\"ignoreCache\":true}"); break;
                    default:
                        sender.Controller.ZoomFactor = Math.Clamp(sender.Controller.ZoomFactor +
                            (action == "zoomIn" ? 0.1 : -0.1), 0.5, 3.0);
                        break;
                }
                return;
            }
            if (action == "closeEmpty" && sender.Id == target && views.GetValueOrDefault(target) == sender)
            {
                // Leave the message callback before disposing its controller.
                await Task.Yield();
                if (!closing) await CloseEmpty(sender);
            }
            else if (action == "ready" && views.GetValueOrDefault(sender.Id) == sender)
                Publish();
            else if (action == "shutdown" && views.GetValueOrDefault(sender.Id) == sender)
            {
                await Task.Yield();
                if (closing) return;
                order.Clear();
                main.Close();
            }
            else if (action == "sessionChanged" && views.GetValueOrDefault(sender.Id) == sender)
                await ReplaceSession();
            else if (action == "return" && sender.Window != null && target == sender.Id)
                Return(sender);
            else if (sender == Active && action == "select")
            {
                var view = await Load(target);
                if (view.Window is Form window)
                {
                    if (window.WindowState == FormWindowState.Minimized) window.WindowState = FormWindowState.Normal;
                    if (!hidden) window.Activate();
                }
                else Select(view);
                Publish();
            }
            else if (sender == Active && action == "dock" && before != target && (before == null || order.Contains(before)))
            {
                order.Remove(target);
                order.Insert(before == null ? order.Count : order.IndexOf(before), target);
                if (views.TryGetValue(target, out var moved) && moved.Window != null) Return(moved);
                else Publish();
            }
            else if (sender == Active && (action == "tear" || (action == "detach" && target == sender.Id))
                && views.GetValueOrDefault(target)?.Window == null)
            {
                var next = sender.Id != target ? sender.Id : recent.Concat(order).FirstOrDefault(key =>
                    key != target && views.GetValueOrDefault(key)?.Window == null);
                if (next != null) Detach(await Load(target), await Load(next), action == "tear" ? dropPoint : null);
            }
        }
        catch (Exception) when (closing) { }
        catch (Exception ex)
        {
            sender.Web.PostWebMessageAsJson(JsonSerializer.Serialize(new { error = "Workspace action failed. " + ex.Message }));
        }
        finally { busy = false; }
    }
}
