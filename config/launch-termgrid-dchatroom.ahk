#Requires AutoHotkey v2.0
; Compatibility entry point for shortcuts using the previous launcher name.
#Include %A_ScriptDir%\launch-termgrid-aichat.ahk

if A_LineFile = A_ScriptFullPath
    Main()
