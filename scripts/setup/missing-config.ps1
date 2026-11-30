$ErrorActionPreference = 'Stop'
$path = $env:TERMGRID_LAUNCH_CONFIG
$message = "${path}:1:1: Configuration file not found."
if ($message.Length -le 119) {
    [Console]::Error.WriteLine($message)
} else {
    [Console]::Error.WriteLine('Configuration file not found:')
    $location = "${path}:1:1"
    for ($offset = 0; $offset -lt $location.Length; $offset += 118) {
        [Console]::Error.WriteLine("`t" + $location.Substring($offset, [Math]::Min(118, $location.Length - $offset)))
    }
}

# A dashboard launch has no visible console and must never wait for input.
if ($env:TERMGRID_INTERACTIVE -eq '1') {
    [Console]::Error.WriteLine()
    [Console]::Error.Write('Press Enter to close. ')
    [void][Console]::ReadLine()
}
