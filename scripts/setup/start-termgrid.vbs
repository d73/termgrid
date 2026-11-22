Option Explicit
Dim fs, shell, root, pythonw, command, dataDir, logFile, bootstrap, marker, entry, candidate
Set fs = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fs.GetParentFolderName(fs.GetParentFolderName(fs.GetParentFolderName(WScript.ScriptFullName)))
pythonw = fs.BuildPath(root, ".venv\Scripts\pythonw.exe")
If shell.Environment("PROCESS")("TERMGRID_PYTHONW") <> "" Then
    pythonw = shell.Environment("PROCESS")("TERMGRID_PYTHONW")
End If
marker = fs.BuildPath(root, ".termgrid-setup-pending")
If Not fs.FileExists(pythonw) Or fs.FileExists(marker) Then
    dataDir = fs.BuildPath(root, "data")
    If Not fs.FolderExists(dataDir) Then fs.CreateFolder dataDir
    bootstrap = shell.Environment("PROCESS")("TERMGRID_SETUP_PYTHONW")
    If bootstrap = "" Then
        For Each entry In Split(shell.Environment("PROCESS")("PATH"), ";")
            If entry <> "" Then
                candidate = fs.BuildPath(entry, "pythonw.exe")
                If fs.FileExists(candidate) And InStr(1, LCase(candidate), "\windowsapps\", vbTextCompare) = 0 Then
                    bootstrap = candidate
                    Exit For
                End If
            End If
        Next
    End If
    If bootstrap = "" Then bootstrap = fs.BuildPath(fs.GetParentFolderName(root), "agentchattr\.venv\Scripts\pythonw.exe")
    If Not fs.FileExists(bootstrap) Then
        Set logFile = fs.OpenTextFile(fs.BuildPath(dataDir, "launcher.log"), 8, True)
        logFile.WriteLine "Setup needs Python 3.12 or newer; checked: " & bootstrap
        logFile.Close
        shell.Environment("PROCESS")("TERMGRID_NOTICE") = "Setup needs Python 3.12 or newer. See " & fs.BuildPath(dataDir, "launcher.log")
        If shell.Environment("PROCESS")("TERMGRID_INTERACTIVE") = "1" Then
            shell.Popup "Setup needs Python 3.12 or newer. Checked: " & bootstrap & vbCrLf & "Log: " & fs.BuildPath(dataDir, "launcher.log"), 0, "TermGrid error", 16
        End If
        WScript.Quit 1
    End If
    shell.CurrentDirectory = root
    shell.Run Chr(34) & bootstrap & Chr(34) & " " & Chr(34) & fs.BuildPath(root, "scripts\setup\setup-termgrid.pyw") & Chr(34), 0, False
    WScript.Quit 0
End If
shell.CurrentDirectory = root
command = Chr(34) & pythonw & Chr(34) & " -m backend.launch_entry"
shell.Run command, 0, False
