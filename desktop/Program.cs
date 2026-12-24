using Microsoft.Web.WebView2.Core;
using System.IO;

namespace TermGrid;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        bool builder = args.Length == 2 && args[1] == "--builder";
        if ((!builder && args.Length != 1) || !ushort.TryParse(args[0], out var port) || port == 0) return 2;
        var signal = Environment.GetEnvironmentVariable("DTU_WINDOW_READY");
        using var ready = signal == null ? null : EventWaitHandle.OpenExisting(signal);
        ApplicationConfiguration.Initialize();
        using var icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        using var main = new Form { Icon = icon, Text = WorkspaceHost.WindowTitle(null), ClientSize = new Size(1280, 800) };
        main.WindowState = FormWindowState.Maximized;
        if (builder) main.Text = "DTU • Team Builder";
        WorkspaceHost? host = null;
        bool running = false;
        main.Shown += async (_, _) => {
            try
            {
                var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "TermGrid", "WebView2", builder ? "TeamBuilder" : port.ToString());
                var env = await CoreWebView2Environment.CreateAsync(null, data);
                if (main.IsDisposed) return;
                var url = $"http://127.0.0.1:{port}/";
                if (builder)
                {
                    var page = new Microsoft.Web.WebView2.WinForms.WebView2 { Dock = DockStyle.Fill };
                    main.Controls.Add(page);
                    await page.EnsureCoreWebView2Async(env);
                    page.CoreWebView2.NavigationStarting += (_, e) => e.Cancel = e.Uri != url;
                    page.CoreWebView2.NewWindowRequested += (_, e) => e.Handled = true;
                    page.CoreWebView2.WebMessageReceived += (_, e) => {
                        if (e.Source == url && e.WebMessageAsJson == "\"exit-team-builder\"")
                            main.BeginInvoke(new Action(main.Close));
                    };
                    page.CoreWebView2.Navigate(url);
                    running = true;
                    return;
                }
                host = new WorkspaceHost(main, env, url);
                await host.Start();
                ready?.Set();
                running = true;
            }
            catch (Exception ex)
            {
                if (main.IsDisposed) return;
                if (ready == null) MessageBox.Show(main, ex.Message, "TermGrid could not open");
                main.Close();
            }
        };
        main.FormClosing += (_, e) => {
            if (!builder && running && host?.Empty != true && e.CloseReason == CloseReason.UserClosing)
                e.Cancel = MessageBox.Show(main, "Close all workspaces, including detached windows? Unsaved drafts will be lost.",
                    "Exit TermGrid", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes;
        };
        Application.Run(main);
        return running ? 0 : 1;
    }
}
