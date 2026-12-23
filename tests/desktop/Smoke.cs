using System.IO;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using TermGrid;

static class Smoke
{
    [DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr hwnd, uint msg, IntPtr command, IntPtr data);

    [STAThread]
    static void Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        async void Start(object? sender, EventArgs args2)
        {
            Application.Idle -= Start;
            try { await Test(args[0], args[1], args.Contains("--teams")); Console.WriteLine("PASS"); }
            catch (Exception e) { Console.Error.WriteLine(e); Environment.ExitCode = 1; }
            finally { Application.ExitThread(); }
        }
        Application.Idle += Start;
        Application.Run();
    }

    static async Task Until(Func<Task<bool>> condition, string name)
    {
        for (int attempt = 0; attempt < 100; attempt++)
        {
            if (await condition()) return;
            await Task.Delay(80);
        }
        throw new Exception(name);
    }

    static async Task TeamTabs(WorkspaceHost host, Form main)
    {
        var builder = host.Active!;
        async Task Click(string selector)
        {
            var query = $"document.querySelector({JsonSerializer.Serialize(selector)})";
            await Until(async () => await builder.Web.ExecuteScriptAsync($"!!{query}") == "true", selector);
            await builder.Web.ExecuteScriptAsync($"{query}.click()");
        }
        foreach (var name in new[] { "Alpha", "Beta" })
        {
            await Click($"[aria-label='Deploy {name}']");
            if (name == "Beta") await Click(".shutdown [data-do=stop]");
            await Until(() => Task.FromResult(main.Text.Contains($"- {name} v") && host.Active != builder), name);
            var chat = host.Active!;
            await chat.Web.ExecuteScriptAsync("document.querySelector('[data-workspace=team-builder]').click()");
            await Until(() => Task.FromResult(host.Active == builder), "same Builder after " + name);
        }
        await Click(".team-entry [data-do=stop]");
        await Click(".shutdown [data-do=stop]");
        await Until(async () => await builder.Web.ExecuteScriptAsync(
            "document.querySelectorAll('.tabs .tab').length===1 && !!document.querySelector('[data-do=deploy]')"
        ) == "true", "Builder after Stop");
        if (host.Active != builder || main.Text.Contains("Beta")) throw new Exception("Builder replaced");
    }

    static async Task Test(string port, string directory, bool teams)
    {
        using var main = new Form { ClientSize = new Size(1280, 800) };
        var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(directory, "webview"));
        bool visible = Environment.GetEnvironmentVariable("TERMGRID_VISIBLE_SMOKE") == "1";
        if (visible)
        {
            main.Text = "TermGrid drag test";
            main.Show();
        }
        var host = new WorkspaceHost(main, env, $"http://127.0.0.1:{ushort.Parse(port)}/", hidden: !visible);
        await host.Start();
        if (teams) { await TeamTabs(host, main); return; }
        var version = typeof(Smoke).Assembly.GetName().Version!.ToString(3);
        if (main.Text != $"Derek's TeamUp v{version}" ||
            WorkspaceHost.WindowTitle("X-Men") != $"Derek's TeamUp - X-Men v{version}")
            throw new Exception("Unexpected desktop title");
        var initial = host.Active!;
        await initial.Web.ExecuteScriptAsync("""
            window.chrome.webview.postMessage({action:'sessionChanged',
              target:document.querySelector('.tab[aria-selected=true]').dataset.workspace})
            """);
        await Until(() => Task.FromResult(host.Active != null && host.Active != initial), "session replacement");
        var shell = host.Active!;
        const string button = "document.querySelector('.tab[aria-selected=true]')";
        const string shortcut = button + ".dispatchEvent(new KeyboardEvent('keydown',{ctrlKey:true,shiftKey:true,code:'KeyD'}))";
        const string floating = "document.querySelectorAll('.tab').length===1 && " + button + ".classList.contains('movable')";
        async Task Click(WorkspaceHost.View view)
        {
            await Until(async () => await view.Web.ExecuteScriptAsync($"{button}.classList.contains('movable')") == "true", "enabled");
            await view.Web.ExecuteScriptAsync(shortcut);
            await Until(() => Task.FromResult(view.Window != null), "detached " + view.Id);
            await Until(async () => await view.Web.ExecuteScriptAsync(floating) == "true", "floating shortcut");
            if (view.Controller.ParentWindow != view.Window!.Handle) throw new Exception("wrong parent");
        }
        async Task Home(WorkspaceHost.View view)
        {
            var pop = view.Window!;
            await view.Web.ExecuteScriptAsync(shortcut);
            await Until(() => Task.FromResult(pop.IsDisposed && host.Active == view &&
                view.Controller.ParentWindow == main.Handle), "return");
        }
        await shell.Web.ExecuteScriptAsync("""
            window.capture = '';
            const write = Terminal.prototype.write;
            Terminal.prototype.write = function(data, ...rest) {
              capture += typeof data === 'string' ? data : new TextDecoder().decode(data);
              return write.call(this, data, ...rest);
            };
            """);
        async Task Tick()
        {
            await shell.Web.ExecuteScriptAsync("capture=''");
            await Until(async () => await shell.Web.ExecuteScriptAsync("capture.includes('tick385')") == "true", "ConPTY output");
        }
        await Tick();
        await Click(shell);
        await Tick();
        var chat = host.Active!;
        if (chat.Id != "chat") throw new Exception("Web workspace missing from native roster");
        await Until(async () => await chat.Web.ExecuteScriptAsync(
            "!!document.querySelector('.web-workspace:not([hidden]) iframe[data-workspace-id=chat]')") == "true",
            "native web workspace");
        if (Environment.GetEnvironmentVariable("TERMGRID_LAUNCH_SMOKE") == "1")
        {
            main.Close();
            return;
        }
        async Task SettingsOrder(WorkspaceHost.View view, string expected)
        {
            const string open = "document.querySelector('.suite-trigger').click()";
            await view.Web.ExecuteScriptAsync(open);
            const string sections = "[...document.querySelectorAll('.suite-settings:not([hidden]) nav [data-section^=\"app:\"]')].map(x=>x.dataset.section.slice(4)).join(',')";
            await Until(async () => await view.Web.ExecuteScriptAsync(sections) == JsonSerializer.Serialize(expected),
                "Settings workspace order: " + expected);
            await view.Web.ExecuteScriptAsync(open);
        }
        await SettingsOrder(shell, "tools");
        await SettingsOrder(chat, "chat");
        await Until(async () => await chat.Web.ExecuteScriptAsync($"!{button}.classList.contains('movable') && document.querySelector('.tab').innerText.includes('↗')") == "true", "last docked");
        await Task.WhenAll(
            shell.Web.ExecuteScriptAsync("document.querySelectorAll('.layout-styles button')[1].click()"),
            chat.Web.ExecuteScriptAsync("document.querySelector('[data-action=theme]').click()"));
        async Task Saved(string layout)
        {
            await Until(async () => {
                await chat.Web.ExecuteScriptAsync("""
                    fetch('/api/bootstrap').then(r=>r.json()).then(({settings})=>{
                      window.savedStyle=settings.theme==='light' && settings.workspaces[0].layoutStyle;
                    });
                    """);
                return await chat.Web.ExecuteScriptAsync($"window.savedStyle==='{layout}'") == "true";
            }, "merged settings " + layout);
        }
        await Saved("columns");
        await shell.Web.ExecuteScriptAsync("document.querySelectorAll('.layout-styles button')[2].click()");
        await Saved("rows");
        Console.WriteLine("Concurrent layout and theme persisted across a follow-up edit");
        await Home(shell);
        await SettingsOrder(shell, "tools,chat");
        await Tick();
        Console.WriteLine("Terminal output before, during and after Return");
        var second = JsonSerializer.Deserialize<double[]>(await shell.Web.ExecuteScriptAsync("""
            (() => { const r = document.querySelectorAll('.tab')[1].getBoundingClientRect();
                return [r.left+r.width/2, r.top+r.height/2]; })()
            """))!;
        foreach (string type in new[] { "mousePressed", "mouseReleased" })
            await shell.Web.CallDevToolsProtocolMethodAsync("Input.dispatchMouseEvent",
                JsonSerializer.Serialize(new { type, x = second[0], y = second[1], button = "left",
                    buttons = type == "mousePressed" ? 1 : 0, clickCount = 1 }));
        await Until(() => Task.FromResult(host.Active == chat), "switch");
        var sample = Path.Combine(directory, "sample.txt");
        File.WriteAllText(sample, "sample385");
        await chat.Web.CallDevToolsProtocolMethodAsync("DOM.enable", "{}");
        var tree = await chat.Web.CallDevToolsProtocolMethodAsync("DOM.getDocument", "{\"depth\":-1,\"pierce\":true}");
        int Find(JsonElement element)
        {
            if (element.ValueKind == JsonValueKind.Object)
            {
                if (element.TryGetProperty("nodeName", out var tag) && tag.GetString() == "INPUT")
                    return element.GetProperty("nodeId").GetInt32();
                foreach (var p in element.EnumerateObject()) if (Find(p.Value) is > 0 and var id) return id;
            }
            else if (element.ValueKind == JsonValueKind.Array)
                foreach (var item in element.EnumerateArray()) if (Find(item) is > 0 and var id) return id;
            return 0;
        }
        using var doc = JsonDocument.Parse(tree);
        int nodeId = Find(doc.RootElement);
        if (nodeId == 0) throw new Exception("file input");
        await chat.Web.CallDevToolsProtocolMethodAsync("DOM.setFileInputFiles",
            JsonSerializer.Serialize(new { nodeId, files = new[] { sample } }));
        async Task Draft()
        {
            await chat.Web.ExecuteScriptAsync("""
                window.ok=false; window.onmessage=e=>{if(e.source===frames[0])window.ok=e.data===true};
                frames[0].postMessage("check","*");
                """);
            await Until(async () => await chat.Web.ExecuteScriptAsync("window.ok") == "true", "draft and File identity");
        }
        await Draft();
        async Task Drag(WorkspaceHost.View view, Point destination, bool cancel = false, bool inactive = false)
        {
            var web = view.Web;
            var start = JsonSerializer.Deserialize<double[]>(await web.ExecuteScriptAsync("""
                (() => { const r = document.querySelector('.tab[aria-selected=true]').getBoundingClientRect();
                    return [r.left+r.width/2, r.top+r.height/2, devicePixelRatio]; })()
                """.Replace("selected=true", inactive ? "selected=false" : "selected=true")))!;
            var end = (view.Window ?? main).PointToClient(main.PointToScreen(destination));
            double x = end.X / start[2], y = end.Y / start[2];
            Task Mouse(string type, double x, double y, int buttons) =>
                web.CallDevToolsProtocolMethodAsync("Input.dispatchMouseEvent", JsonSerializer.Serialize(new {
                    type, x, y, button = "left", buttons, clickCount = 1
                }));
            await Mouse("mousePressed", start[0], start[1], 1);
            await Mouse("mouseMoved", start[0], start[1] + 20, 1);
            if (visible) await Task.Delay(250);
            if (await web.ExecuteScriptAsync("!!document.querySelector('.drag-pill') && !document.querySelector('[data-action=detach]')") != "true")
                throw new Exception("Drag preview missing or old Detach button still present");
            await Mouse("mouseMoved", x, y, 1);
            if (visible) await Task.Delay(250);
            if (cancel) await web.CallDevToolsProtocolMethodAsync("Input.dispatchKeyEvent",
                """{"type":"keyDown","key":"Escape","code":"Escape","windowsVirtualKeyCode":27}""");
            await Mouse("mouseReleased", x, y, 0);
        }
        await Drag(chat, new Point(300, 240), cancel: true);
        await Drag(chat, new Point(14, 22));
        await Until(async () => await chat.Web.ExecuteScriptAsync("document.querySelector('.tab').dataset.workspace") == "\"chat\"", "reorder after Escape");
        if (chat.Window != null || host.Active != chat) throw new Exception("Escape or reorder detached the tab");
        await SettingsOrder(chat, "chat,tools");
        await Drag(chat, new Point(320, 22));
        await Until(async () => await chat.Web.ExecuteScriptAsync("document.querySelector('.tab').dataset.workspace") == "\"tools\"", "reorder last");
        await Drag(chat, new Point(300, 240));
        await Until(() => Task.FromResult(chat.Window != null && host.Active == shell), "drag out");
        await Until(async () => await chat.Web.ExecuteScriptAsync(floating) == "true", "floating tab");
        await SettingsOrder(chat, "chat");
        await SettingsOrder(shell, "tools");
        await Draft();
        await Drag(chat, new Point(14, 22));
        await Until(() => Task.FromResult(chat.Window == null && host.Active == chat), "drop back");
        await Until(async () => await chat.Web.ExecuteScriptAsync("document.querySelector('.tab').dataset.workspace") == "\"chat\"", "insert first");
        await Draft();
        Console.WriteLine("Dragged out and back into first position with draft and file intact");
        await Drag(chat, new Point(310, 260), inactive: true);
        await Until(() => Task.FromResult(shell.Window != null && host.Active == chat), "tear inactive tab");
        if (!shell.Controller.IsVisible || !chat.Controller.IsVisible)
            throw new Exception("Inactive tear-off left a window with a hidden WebView");
        await Until(async () => await shell.Web.ExecuteScriptAsync(floating) == "true", "inactive return");
        await Home(shell);
        await Drag(shell, new Point(320, 280), inactive: true);
        await Until(() => Task.FromResult(chat.Window != null && host.Active == shell), "tear inactive web tab");
        if (!chat.Controller.IsVisible || !shell.Controller.IsVisible)
            throw new Exception("Inactive web tab stayed hidden after detach");
        await Until(async () => await chat.Web.ExecuteScriptAsync(floating) == "true", "inactive web return");
        await Draft();
        await Home(chat);
        await Draft();
        await chat.Web.ExecuteScriptAsync("document.querySelectorAll('.tab')[1].click()");
        await Until(() => Task.FromResult(host.Active == shell), "switch to shell after web return");
        await shell.Web.ExecuteScriptAsync("document.querySelector('.tab').click()");
        await Until(() => Task.FromResult(host.Active == chat), "select reordered chat");
        await Click(chat);
        await Draft();
        await Home(chat);
        await Draft();
        await Click(chat);
        var detached = chat.Window!;
        SendMessage(detached.Handle, 0x112, (IntPtr)0xf060, 0);
        await Until(() => Task.FromResult(detached.IsDisposed && host.Active == chat &&
            chat.Controller.ParentWindow == main.Handle), "SC_CLOSE");
        await Draft();
        Console.WriteLine("Cross-origin draft and File identity after Return and SC_CLOSE");
        main.Close();
    }
}
