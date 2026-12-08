#Requires AutoHotkey v2.0

if A_LineFile = A_ScriptFullPath
    Main()

Main() {
    configDir := A_ScriptDir
    SplitPath configDir, , &termGridDir
    SplitPath termGridDir, , &workspaceDir
    restartBatch := workspaceDir "\dChatroom\windows\restart.bat"
    url := "http://192.168.1.181:8338/"

    ShowConfigPicker(configDir, url, LaunchSelected, (*) => ExitApp())

    LaunchSelected(profile) {
        completed := LaunchProfile(profile, restartBatch, termGridDir "\start.bat",
            () => Run(url), ReportLaunchFailure)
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

LaunchProfile(profile, restartBatch, termGridBatch, openBrowser, onFailure) {
    steps := [
        {Batch: restartBatch, Config: "", Message: "dChatroom restart failed",
            Recovery: "Check dChatroom output, then run the launcher again."},
        {Batch: termGridBatch, Config: profile.Path, Message: "TermGrid failed to start",
            Recovery: "Fix the config or check TermGrid output, then run the launcher again."}
    ]
    for index, step in steps {
        try result := RunHiddenBatch(step.Batch, step.Config)
        catch OSError as err {
            onFailure(step.Message " (Windows error " err.Number ")",
                FailedStepDetails(index, profile, "Batch: " step.Batch "`n" err.Message "`n`n" step.Recovery))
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

RunHiddenBatch(batchPath, configPath) {
    ; Check before launching cmd so an absent batch has a Win32 error,
    ; distinct from the exit code returned by a batch that actually ran.
    attributes := DllCall("Kernel32\GetFileAttributesW", "Str", batchPath, "UInt")
    if attributes = 0xFFFFFFFF ; INVALID_FILE_ATTRIBUTES
        throw OSError()
    if attributes & 0x10 ; FILE_ATTRIBUTE_DIRECTORY
        throw OSError(267) ; ERROR_DIRECTORY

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
