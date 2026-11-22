Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ConsoleVisibility {
    [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr window);
}
'@
$visible = [ConsoleVisibility]::IsWindowVisible([ConsoleVisibility]::GetConsoleWindow())
if (($visible -and -not [Console]::IsInputRedirected) -or ($env:WT_SESSION -and -not [Console]::IsInputRedirected)) { '1' } else { '0' }
