Option Explicit
Dim fs, shell, root, pythonw, command, dataDir, logFile
Set fs = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fs.GetParentFolderName(WScript.ScriptFullName)
pythonw = fs.BuildPath(root, ".venv\Scripts\pythonw.exe")
If shell.Environment("PROCESS")("TERMGRID_PYTHONW") <> "" Then
    pythonw = shell.Environment("PROCESS")("TERMGRID_PYTHONW")
End If
If Not fs.FileExists(pythonw) Then
    dataDir = fs.BuildPath(root, "data")
    If Not fs.FolderExists(dataDir) Then fs.CreateFolder dataDir
    Set logFile = fs.OpenTextFile(fs.BuildPath(dataDir, "launcher.log"), 8, True)
    logFile.WriteLine "Python environment not found. Run uv sync --group dev."
    logFile.Close
    WScript.Quit 1
End If
shell.CurrentDirectory = root
command = Chr(34) & pythonw & Chr(34) & " -m termgrid.launcher"
shell.Run command, 0, False
