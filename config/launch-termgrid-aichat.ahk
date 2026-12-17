#Requires AutoHotkey v2.0
; Compatibility entry point for existing shortcuts.
#Include launch-termgrid.ahk
if A_LineFile = A_ScriptFullPath
    Main()
