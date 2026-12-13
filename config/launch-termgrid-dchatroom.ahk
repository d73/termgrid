#Requires AutoHotkey v2.0

if A_LineFile = A_ScriptFullPath
    Main()

Main() {
    configDir := A_ScriptDir
    SplitPath configDir, , &termGridDir
    SplitPath termGridDir, , &workspaceDir
    restartController := workspaceDir "\dChatroom\windows\server_ctl.ps1"
    url := "http://192.168.1.181:8338/"

    ShowConfigPicker(configDir, url, LaunchSelected, (*) => ExitApp())

    LaunchSelected(profile) {
        completed := LaunchProfile(profile, restartController, termGridDir "\start.bat",
            () => Run(url), ReportLaunchFailure, LookupRulesFile.Bind(termGridDir))
        ExitApp completed ? 0 : 1
    }
}

FindProfiles(configDir) {
    profiles := [{Name: "Default", RelativePath: "default.jsonc", Path: configDir "\default.jsonc"}]
    folders := ""
    Loop Files configDir "\*", "D" {
        attributes := FileExist(A_LoopFileFullPath "\start.jsonc")
        if attributes && !InStr(attributes, "D")
            folders .= A_LoopFileName "`n"
    }
    if folders != "" {
        for folder in StrSplit(Sort(RTrim(folders, "`n")), "`n") {
            relativePath := folder "\start.jsonc"
            profiles.Push({Name: folder, RelativePath: relativePath, Path: configDir "\" relativePath})
        }
    }
    return profiles
}

ShowConfigPicker(configDir, url, onLaunch, onCancel) {
    profiles := FindProfiles(configDir)
    picker := Gui("-MinimizeBox", "Launch TermGrid + dChatroom")
    picker.MarginX := 18
    picker.MarginY := 16
    picker.SetFont("s10", "Segoe UI")
    picker.AddText("xm", "Select a TermGrid config:")
    list := picker.AddListView("xm w540 r7 -Hdr -Multi +LV0x20 vProfiles", ["Key", "Config", "File"])
    for index, profile in profiles {
        keyLabel := index <= 9 ? String(index) : ""
        list.Add("", keyLabel, profile.Name, profile.RelativePath)
    }
    list.ModifyCol(1, 24)
    list.ModifyCol(2, 218)
    list.ModifyCol(3, "Right 270")

    target := picker.AddEdit("xm y+12 w540 r3 ReadOnly -TabStop -VScroll vTarget", "Target: " profiles[1].Path)
    picker.AddText("xm w540", "Sequence: dChatroom restart → TermGrid → open " url)
    picker.AddText("xm y+26 w320 vHint", "1–9, ↑/↓ select · Enter launch · Esc cancel")
    cancel := picker.AddButton("x+12 yp-6 w98 h32 vCancel", "Cancel")
    launch := picker.AddButton("x+12 yp w98 h32 Default vLaunch", "Launch")

    list.OnEvent("ItemSelect", UpdateTarget)
    list.OnEvent("DoubleClick", (control, row) => row ? Confirm() : 0)
    cancel.OnEvent("Click", Dismiss)
    launch.OnEvent("Click", Confirm)
    picker.OnEvent("Escape", Dismiss)
    picker.OnEvent("Close", Dismiss)
    OnMessage 0x0102, SelectByDigit ; WM_CHAR handles both the number row and numeric keypad.
    list.Modify(1, "Select Focus Vis")
    picker.Show()
    list.Focus()
    return picker

    UpdateTarget(control, row, selected) {
        if selected
            target.Text := "Target: " profiles[row].Path
    }

    SelectByDigit(character, lParam, message, hwnd) {
        if character < 0x31 || character > 0x39
            return
        if hwnd != list.Hwnd && hwnd != cancel.Hwnd && hwnd != launch.Hwnd
            return

        row := character - 0x30
        if row <= profiles.Length {
            list.Modify(row, "Select Focus Vis")
            UpdateTarget(list, row, true)
        }
        return 0
    }

    Confirm(*) {
        row := list.GetNext()
        if !row
            return
        OnMessage 0x0102, SelectByDigit, 0
        picker.Destroy()
        onLaunch(profiles[row])
        return true
    }

    Dismiss(*) {
        OnMessage 0x0102, SelectByDigit, 0
        picker.Destroy()
        onCancel()
        return true
    }
}

LaunchProfile(profile, restartController, termGridBatch, openBrowser, onFailure, lookupRules) {
    try rulesFile := lookupRules(profile.Path)
    catch Error as err {
        onFailure("TermGrid rules-file lookup failed",
            FailedStepDetails(1, profile, err.Message))
        return false
    }

    steps := [
        {Path: restartController, Run: RunChatroomRestart.Bind(restartController, rulesFile),
            Message: "dChatroom restart failed",
            Recovery: "Check dChatroom output, then run the launcher again."},
        {Path: termGridBatch, Run: RunHiddenBatch.Bind(termGridBatch, profile.Path),
            Message: "TermGrid failed to start",
            Recovery: "Fix the config or check TermGrid output, then run the launcher again."}
    ]
    for index, step in steps {
        try result := step.Run.Call()
        catch OSError as err {
            onFailure(step.Message " (Windows error " err.Number ")",
                FailedStepDetails(index, profile, "File: " step.Path "`n" err.Message "`n`n" step.Recovery))
            return false
        }
        catch ValueError as err {
            onFailure(step.Message, FailedStepDetails(index, profile, err.Message))
            return false
        }
        if result != 0 {
            onFailure(step.Message " (exit code " result ")",
                FailedStepDetails(index, profile, step.Recovery))
            return false
        }
    }
    try openBrowser()
    catch OSError as err {
        onFailure("Failed to open the browser (Windows error " err.Number ")",
            "Step 3 of 3 failed for " profile.Name ". Check the default browser, then open dChatroom.")
        return false
    }
    return true
}

LookupRulesFile(termGridDir, configPath) {
    command := RulesLookupPython(termGridDir)
    outputName := Buffer(520, 0)
    if !DllCall("Kernel32\GetTempFileNameW", "Str", A_Temp, "Str", "tgr", "UInt", 0, "Ptr", outputName)
        throw OSError()
    output := StrGet(outputName, "UTF-16")
    try {
        exitCode := RunWait(command " -B -m backend.rules_file_lookup --config " QuoteFileArg(configPath)
            . " --output " QuoteFileArg(output), termGridDir, "Hide")
        result := FileRead(output, "UTF-8")
        if exitCode != 0
            throw Error(result != "" ? result : "Could not read the profile (exit code " exitCode ").")
        return result
    }
    finally FileDelete output
}

RulesLookupPython(termGridDir) {
    for python in [EnvGet("TERMGRID_PYTHONW"), termGridDir "\data\.venv\Scripts\pythonw.exe",
        EnvGet("TERMGRID_SETUP_PYTHONW")] {
        if python != "" && FileExist(python) && !DirExist(python)
            return QuoteFileArg(python)
    }
    for executable in ["pythonw.exe", "pyw.exe"] {
        for directory in StrSplit(EnvGet("PATH"), ";", ' "') {
            if directory = ""
                continue
            python := directory "\" executable
            if FileExist(python) && !DirExist(python)
                return QuoteFileArg(python) (executable = "pyw.exe" ? " -3" : "")
        }
    }
    throw Error("Could not find Python for the TermGrid profile lookup.")
}

QuoteFileArg(path) {
    if InStr(path, '"')
        throw ValueError("A Windows file path cannot contain a double quote.")
    return '"' RegExReplace(path, "\\+$", "$0$0") '"'
}

RunChatroomRestart(controller, rulesFile) {
    CheckLaunchFile(controller)
    SplitPath controller, , &workingDir
    command := QuoteFileArg(A_WinDir "\System32\WindowsPowerShell\v1.0\powershell.exe")
        . " -NoProfile -NonInteractive -ExecutionPolicy Bypass -File " QuoteFileArg(controller) " restart"
    if rulesFile != ""
        command .= " -RulesFile " QuoteFileArg(rulesFile)
    return RunWait(command, workingDir, "Hide")
}

CheckLaunchFile(path) {
    attributes := DllCall("Kernel32\GetFileAttributesW", "Str", path, "UInt")
    if attributes = 0xFFFFFFFF ; INVALID_FILE_ATTRIBUTES
        throw OSError()
    if attributes & 0x10 ; FILE_ATTRIBUTE_DIRECTORY
        throw OSError(267) ; ERROR_DIRECTORY
}

RunHiddenBatch(batchPath, configPath) {
    CheckLaunchFile(batchPath)
    SplitPath batchPath, , &workingDir
    ; cmd expands each quoted value once. Disable delayed expansion and invoke
    ; the batch directly so CALL cannot re-expand percent signs in a profile name.
    EnvSet "TERMGRID_PICKER_BATCH", batchPath
    EnvSet "TERMGRID_PICKER_CONFIG", configPath
    configArgument := configPath = "" ? "" : ' --config "%TERMGRID_PICKER_CONFIG%"'
    ; Redirect input so the batch files cannot wait for input in a hidden window.
    command := '"' A_WinDir '\System32\cmd.exe" /d /v:off /s /c ""%TERMGRID_PICKER_BATCH%"' configArgument ' <NUL"'
    try return RunWait(command, workingDir, "Hide")
    catch ValueError as err {
        ; The working directory may have disappeared since the attributes check.
        if !DirExist(workingDir)
            throw OSError(3) ; ERROR_PATH_NOT_FOUND
        throw err
    }
    finally {
        EnvSet "TERMGRID_PICKER_BATCH", ""
        EnvSet "TERMGRID_PICKER_CONFIG", ""
    }
}

FailedStepDetails(index, profile, recovery) {
    return "Step " index " of 3 failed for " profile.Name ". The browser was not opened."
        . "`n" profile.Path "`n`n" recovery
}

ReportLaunchFailure(message, details) {
    MsgBox message "`n`n" details, "Launch Failed", "Iconx OK"
}
