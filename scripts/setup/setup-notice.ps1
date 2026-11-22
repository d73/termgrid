Add-Type -AssemblyName System.Windows.Forms
$notice = New-Object System.Windows.Forms.NotifyIcon
$notice.Icon = [System.Drawing.SystemIcons]::Information
$notice.Visible = $true
$notice.ShowBalloonTip(8000, 'Termgrid setup', $env:TERMGRID_NOTICE, [System.Windows.Forms.ToolTipIcon]::Info)
Start-Sleep -Seconds 9
$notice.Dispose()
