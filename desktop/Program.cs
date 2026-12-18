using Microsoft.Web.WebView2.Core;
using System.IO;

namespace TermGrid;

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length != 1 || !ushort.TryParse(args[0], out var port) || port == 0) return 2;
        ApplicationConfiguration.Initialize();
        using var main = new Form { Text = "TermGrid", ClientSize = new Size(1280, 800) };
        bool running = false;
        main.Shown += async (_, _) => {
            try
            {
                var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "TermGrid", "WebView2", port.ToString());
                var env = await CoreWebView2Environment.CreateAsync(null, data);
                if (main.IsDisposed) return;
                await new WorkspaceHost(main, env, $"http://127.0.0.1:{port}/").Start();
                running = true;
            }
            catch (Exception ex)
            {
                if (main.IsDisposed) return;
                MessageBox.Show(main, ex.Message, "TermGrid could not open");
                main.Close();
            }
        };
        main.FormClosing += (_, e) => {
            if (running && e.CloseReason == CloseReason.UserClosing)
                e.Cancel = MessageBox.Show(main, "Close all workspaces, including detached windows? Unsaved drafts will be lost.",
                    "Exit TermGrid", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2) != DialogResult.Yes;
        };
        Application.Run(main);
        return running ? 0 : 1;
    }
}
