using Microsoft.Web.WebView2.Core;
using System.Text.Json;
using System.IO;

namespace TermGrid;

internal sealed class WorkspaceHost(Form main, CoreWebView2Environment environment, string url, bool hidden = false)
{
    internal sealed record View(string Id, CoreWebView2Controller Controller)
    {
        public Form? Window;
        public CoreWebView2 Web => Controller.CoreWebView2;
    }

    readonly Dictionary<string, View> views = new();
    string[] roster = [];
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
            web.NavigationStarting += (_, e) => {
                if (ready.Task.IsCompleted || !Trusted(e.Uri)) e.Cancel = true;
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
                        roster = ids;
                        ready.SetResult(new View(target, controller));
                    }
                    else if (ready.Task.IsCompletedSuccessfully && roster.Contains(target))
                        _ = Dispatch(ready.Task.Result, action, target);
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

    void Publish()
    {
        var json = JsonSerializer.Serialize(new {
            detached = views.Values.Where(v => v.Window != null).Select(v => v.Id)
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

    void Detach(View view, View next)
    {
        var window = new Form { Text = "TermGrid — " + view.Id, ClientSize = main.ClientSize };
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

    async Task Dispatch(View sender, string? action, string target)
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
            if (action == "return" && sender.Window != null && target == sender.Id)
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
            else if (sender == Active && action == "detach" && target == sender.Id)
            {
                var next = recent.Concat(roster).FirstOrDefault(key =>
                    key != target && views.GetValueOrDefault(key)?.Window == null);
                if (next != null) Detach(sender, await Load(next));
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
