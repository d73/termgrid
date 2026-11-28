$ErrorActionPreference = 'Stop'
$path = $env:TERMGRID_LAUNCH_CONFIG
[Console]::Error.WriteLine("${path}:1:1: Configuration file not found.")

# A dashboard launch has no visible console and must never wait for input.
if ($env:TERMGRID_INTERACTIVE -eq '1') {
    [Console]::Error.WriteLine()
    [Console]::Error.Write('Press Enter to close. ')
    [void][Console]::ReadLine()
}
