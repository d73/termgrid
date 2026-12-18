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
            try { await Test(args[0], args[1]); Console.WriteLine("PASS"); }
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

    static async Task Test(string port, string directory)
    {
        using var main = new Form { ClientSize = new Size(1280, 800) };
        var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(directory, "webview"));
        var host = new WorkspaceHost(main, env, $"http://127.0.0.1:{ushort.Parse(port)}/", hidden: true);
        await host.Start();
        var shell = host.Active!;
        const string button = "document.querySelector('[data-action=detach]')";
        async Task Click(WorkspaceHost.View view)
        {
            await Until(async () => await view.Web.ExecuteScriptAsync($"!{button}.disabled") == "true", "enabled");
            await view.Web.ExecuteScriptAsync($"{button}.click()");
            await Until(() => Task.FromResult(view.Window != null), "detached " + view.Id);
            await Until(async () => await view.Web.ExecuteScriptAsync($"{button}.innerText.startsWith('Return')") == "true", "return button");
            if (view.Controller.ParentWindow != view.Window!.Handle) throw new Exception("wrong parent");
        }
        async Task Home(WorkspaceHost.View view)
        {
            var pop = view.Window!;
            await view.Web.ExecuteScriptAsync($"{button}.click()");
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
        await Until(async () => await chat.Web.ExecuteScriptAsync($"{button}.disabled && document.querySelector('.tab').innerText.includes('↗')") == "true", "last docked");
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
        await Tick();
        Console.WriteLine("Terminal output before, during and after Return");
        await shell.Web.ExecuteScriptAsync("document.querySelectorAll('.tab')[1].click()");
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
