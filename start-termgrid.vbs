Option Explicit
Dim fs, shell, root, pythonw, command, dataDir, logFile, bootstrap, marker
Set fs = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fs.GetParentFolderName(WScript.ScriptFullName)
pythonw = fs.BuildPath(root, ".venv\Scripts\pythonw.exe")
If shell.Environment("PROCESS")("TERMGRID_PYTHONW") <> "" Then
    pythonw = shell.Environment("PROCESS")("TERMGRID_PYTHONW")
End If
marker = fs.BuildPath(root, ".termgrid-setup-pending")
If Not fs.FileExists(pythonw) Or fs.FileExists(marker) Then
    dataDir = fs.BuildPath(root, "data")
    If Not fs.FolderExists(dataDir) Then fs.CreateFolder dataDir
    bootstrap = shell.Environment("PROCESS")("TERMGRID_SETUP_PYTHONW")
    If bootstrap = "" Then bootstrap = fs.BuildPath(fs.GetParentFolderName(root), "agentchattr\.venv\Scripts\pythonw.exe")
    If Not fs.FileExists(bootstrap) Then
        Set logFile = fs.OpenTextFile(fs.BuildPath(dataDir, "launcher.log"), 8, True)
        logFile.WriteLine "Setup needs agentchattr's Python environment: " & bootstrap
        logFile.Close
        shell.Environment("PROCESS")("TERMGRID_NOTICE") = "Setup needs agentchattr's Python environment. See " & fs.BuildPath(dataDir, "launcher.log")
        shell.Run "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & Chr(34) & fs.BuildPath(root, "setup-notice.ps1") & Chr(34), 0, False
        WScript.Quit 1
    End If
    shell.CurrentDirectory = root
    shell.Run Chr(34) & bootstrap & Chr(34) & " " & Chr(34) & fs.BuildPath(root, "setup-termgrid.pyw") & Chr(34), 0, False
    WScript.Quit 0
End If
shell.CurrentDirectory = root
command = Chr(34) & pythonw & Chr(34) & " -m termgrid.launcher"
shell.Run command, 0, False
