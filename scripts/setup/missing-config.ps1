$ErrorActionPreference = 'Stop'
$path = $env:TERMGRID_LAUNCH_CONFIG
[Console]::Error.WriteLine("Unable to find configuration file:")
[Console]::Error.WriteLine($path)

# A dashboard launch has no visible console and must never wait for input.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class TermGridConsole {
    [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr window);
}
'@
$window = [TermGridConsole]::GetConsoleWindow()
if ($window -ne [IntPtr]::Zero -and [TermGridConsole]::IsWindowVisible($window) -and -not [Console]::IsInputRedirected) {
    [Console]::Error.WriteLine()
    [Console]::Error.Write('Press Enter to close. ')
    [void][Console]::ReadLine()
}
