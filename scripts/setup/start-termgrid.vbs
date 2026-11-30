Option Explicit
Dim fs, shell, env, root, pythonw, command, dataDir, logFile, bootstrap, marker, legacyMarker, entry, candidate
Dim validationFile, validationResult, diagnostics, needsSetup, candidateName, pythonOptions, popupText, logPath, offset
Set fs = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
Set env = shell.Environment("PROCESS")
root = fs.GetParentFolderName(fs.GetParentFolderName(fs.GetParentFolderName(WScript.ScriptFullName)))
dataDir = fs.BuildPath(root, "data")
pythonw = fs.BuildPath(dataDir, ".venv\Scripts\pythonw.exe")
env("PYTHONDONTWRITEBYTECODE") = "1"
If env("TERMGRID_PYTHONW") <> "" Then
    pythonw = env("TERMGRID_PYTHONW")
End If
marker = fs.BuildPath(dataDir, ".termgrid-setup-pending")
legacyMarker = fs.BuildPath(root, ".termgrid-setup-pending")
needsSetup = Not fs.FileExists(pythonw) Or fs.FileExists(marker) Or fs.FileExists(legacyMarker)
If needsSetup Then
    bootstrap = env("TERMGRID_SETUP_PYTHONW")
    If bootstrap = "" Then
        candidate = fs.BuildPath(root, ".venv\Scripts\pythonw.exe")
        If fs.FileExists(candidate) Then
            If SupportsSetup(candidate, "") Then bootstrap = candidate
        End If
    End If
    If bootstrap = "" Then
        For Each candidateName In Array("pythonw.exe", "pyw.exe")
            If candidateName = "pyw.exe" Then pythonOptions = " -3"
            For Each entry In Split(env("PATH"), ";")
                If entry <> "" Then
                    candidate = fs.BuildPath(entry, candidateName)
                    If fs.FileExists(candidate) And InStr(1, LCase(candidate), "\windowsapps\", vbTextCompare) = 0 Then
                        If SupportsSetup(candidate, pythonOptions) Then
                            bootstrap = candidate
                            Exit For
                        End If
                    End If
                End If
            Next
            If bootstrap <> "" Then Exit For
        Next
    End If
    If bootstrap = "" Or Not fs.FileExists(bootstrap) Or Not SupportsSetup(bootstrap, pythonOptions) Then
        ' Another launcher may have created the directory after the check.
        On Error Resume Next
        If Not fs.FolderExists(dataDir) Then fs.CreateFolder dataDir
        On Error GoTo 0
        Set logFile = fs.OpenTextFile(fs.BuildPath(dataDir, "launcher.log"), 8, True)
        logFile.WriteLine "Setup needs Python 3.12 or newer on PATH or in TERMGRID_SETUP_PYTHONW."
        logFile.Close
        WScript.StdErr.WriteLine "Setup needs Python 3.12 or newer on PATH or in TERMGRID_SETUP_PYTHONW."
        If env("TERMGRID_INTERACTIVE") = "1" Then
            popupText = "Setup needs Python 3.12 or newer:" & vbCrLf & vbTab & "Log: "
            logPath = fs.BuildPath(dataDir, "launcher.log")
            If Len(logPath) <= 113 Then
                popupText = popupText & logPath
            Else
                For offset = 1 To Len(logPath) Step 118
                    popupText = popupText & vbCrLf & vbTab & Mid(logPath, offset, 118)
                Next
            End If
            shell.Popup popupText, 0, "TermGrid error", 16
        End If
        WScript.Quit 1
    End If
    pythonw = bootstrap
End If
shell.CurrentDirectory = root
validationFile = fs.BuildPath(fs.GetSpecialFolder(2), fs.GetTempName())
env("TERMGRID_VALIDATION_FILE") = validationFile
validationResult = shell.Run(Quoted(pythonw) & pythonOptions & " -I -B -c " & Quoted(ValidateCode()) & " " & Quoted(root), 0, True)
env.Remove "TERMGRID_VALIDATION_FILE"
If validationResult <> 0 Then
    If fs.FileExists(validationFile) Then
        Set diagnostics = fs.OpenTextFile(validationFile, 1, False, -1)
        WScript.StdErr.WriteLine diagnostics.ReadAll()
        diagnostics.Close
        fs.DeleteFile validationFile
    Else
        WScript.StdErr.WriteLine "Could not validate the TermGrid configuration. Check the Python installation."
    End If
    WScript.Quit 1
End If
If needsSetup Then
    command = Quoted(pythonw) & pythonOptions & " " & Quoted(fs.BuildPath(root, "scripts\setup\setup-termgrid.pyw"))
Else
    command = Quoted(pythonw) & " -m backend.launch_entry"
End If
shell.Run command, 0, False

Function Quoted(value)
    Quoted = Chr(34) & value & Chr(34)
End Function

Function ValidateCode()
    ValidateCode = "import sys; sys.path.insert(0, sys.argv[1]); from backend.launch_entry import main; sys.exit(main(['--validate']))"
End Function

Function SupportsSetup(path, options)
    Dim result
    On Error Resume Next
    result = shell.Run(Quoted(path) & options & " -I -c " & Quoted("import sys; sys.exit(sys.version_info < (3, 12))"), 0, True)
    SupportsSetup = (Err.Number = 0 And result = 0)
    On Error GoTo 0
End Function
