#Requires AutoHotkey v2.0

if A_LineFile = A_ScriptFullPath
    Main()

Main() {
    configDir := A_ScriptDir
    SplitPath configDir, , &termGridDir
    history := termGridDir "\logs\last-picker-profile.txt"
    last := ""
    try last := FileRead(history, "UTF-8")
    ShowConfigPicker(configDir, LaunchSelected, (*) => ExitApp(), true, "", last)

    LaunchSelected(profile, surface, setStatus) {
        message := DllCall("RegisterWindowMessageW", "Str", "TermGrid.Startup.SplashDisplayed.v1", "UInt")
        handoff := DllCall("GetCurrentProcessId", "UInt") ":" surface.Hwnd
        displayed := false
        launchFinished := false
        failed := false
        if message
            OnMessage message, SplashDisplayed
        try {
            batch := termGridDir "\start.bat"
            CheckLaunchFile(batch)
            PrepareChat(termGridDir, profile, setStatus)
            setStatus("Opening TermGrid…")
            code := RunHiddenBatch(batch, profile.Path, handoff, &diagnostics, surface["ChatFirst"].Value)
            if code
                throw Error("TermGrid failed to start (exit " code ")." Chr(10)
                    . (diagnostics != "" ? diagnostics : "No diagnostics returned. Check the TermGrid logs."))
            try {
                DirCreate termGridDir "\logs"
                file := FileOpen(history, "w", "UTF-8-RAW")
                file.Write(profile.RelativePath)
                file.Close()
            }
        } catch Error as err {
            failed := true
            surface.Show()
            setStatus(err.Message, true)
            return
        } finally {
            if failed && message
                OnMessage message, SplashDisplayed, 0
        }
        launchFinished := true
        if displayed
            ExitApp 0
        SetTimer (() => ExitApp(0)), -45000

        SplashDisplayed(wParam, lParam, messageId, hwnd) {
            ; This message only dismisses the visual handoff. It grants no readiness or privilege.
            if displayed || failed || hwnd != surface.Hwnd || wParam != 0 || lParam != 0
                return
            displayed := true
            surface.Hide()
            if launchFinished
                ExitApp 0
        }

    }
}

FindProfiles(configDir) {
    profiles := []
    folders := ""
    SplitPath configDir, , &gridRoot
    SplitPath gridRoot, , &dtuRoot
    Loop Files dtuRoot "\profiles\*", "D" {
        if !RegExMatch(A_LoopFileName, "^(.+) \[team-[0-9a-f]{20}\]$", &match)
            continue
        start := FileExist(A_LoopFileFullPath "\TermGrid\start.jsonc")
        catalog := FileExist(A_LoopFileFullPath "\TermGrid\config.jsonc")
        if start && catalog && !InStr(start catalog, "D")
            folders .= match[1] "`t" A_LoopFileName "`n"
    }
    if folders != "" {
        for line in StrSplit(Sort(RTrim(folders, "`n")), "`n") {
            parts := StrSplit(line, "`t")
            relativePath := "profiles\" parts[2] "\TermGrid\start.jsonc"
            profiles.Push({Name: parts[1], RelativePath: relativePath, Path: dtuRoot "\" relativePath})
        }
    }
    return profiles
}

ShowConfigPicker(configDir, onLaunch, onCancel, keepLoading := false, showOptions := "", last := "") {
    profiles := FindProfiles(configDir)
    picker := Gui("-MinimizeBox", "Launch TermGrid + aiChat")
    picker.MarginX := 18
    picker.MarginY := 16
    picker.SetFont("s10", "Segoe UI")
    prompt := picker.AddText("xm", "Select a TeamBuilder profile:")
    list := picker.AddListView("xm w540 r7 -Hdr -Multi +LV0x20 vProfiles", ["Key", "Config", "File"])
    for index, profile in profiles {
        keyLabel := index <= 9 ? String(index) : ""
        list.Add("", keyLabel, profile.Name, profile.RelativePath)
    }
    list.ModifyCol(1, 24)
    list.ModifyCol(2, 218)
    list.ModifyCol(3, "Right 270")

    target := picker.AddEdit("xm y+12 w540 r3 ReadOnly -TabStop -VScroll vTarget")
    chat := picker.AddCheckbox("xm y+12 w540 Checked vChatFirst", "Open aiChat as the first workspace")
    hint := picker.AddText("xm y+26 w320 vHint", "1–9, ↑/↓ select · Enter launch · Esc cancel")
    cancel := picker.AddButton("x+12 yp-6 w98 h32 vCancel", "Cancel")
    launch := picker.AddButton("x+12 yp w98 h32 Default vLaunch", "Launch")
    feedback := picker.AddEdit("xm y30 w540 r12 Hidden ReadOnly vStartupStatus", "")
    back := picker.AddButton("xm w110 Hidden vBack", "Back")
    logButton := picker.AddButton("x+12 w110 Hidden vLog", "View log")
    retry := picker.AddButton("x+12 w110 Hidden vRetry", "Retry")
    controls := [prompt, list, target, chat, hint, cancel, launch]
    logPath := configDir "\..\logs\picker.log"
    back.OnEvent("Click", Restore)
    retry.OnEvent("Click", (*) => (Restore(), Confirm()))
    logButton.OnEvent("Click", (*) => Run("notepad.exe " QuoteFileArg(logPath)))
    launching := false
    failed := false

    list.OnEvent("ItemSelect", UpdateTarget)
    list.OnEvent("DoubleClick", (control, row) => row ? Confirm() : 0)
    cancel.OnEvent("Click", Dismiss)
    launch.OnEvent("Click", Confirm)
    picker.OnEvent("Escape", Dismiss)
    picker.OnEvent("Close", Dismiss)
    OnMessage 0x0102, SelectByDigit ; WM_CHAR handles both the number row and numeric keypad.
    selected := 1
    for index, profile in profiles
        if profile.RelativePath = last
            selected := index
    if profiles.Length {
        list.Modify(selected, "Select Focus Vis")
        UpdateTarget(list, selected, true)
    } else {
        target.Text := "No profiles found. Save a team in TeamBuilder, then reopen this launcher."
        hint.Text := "Esc cancel"
        launch.Enabled := false
    }
    picker.Show(showOptions)
    list.Focus()
    return picker

    UpdateTarget(control, row, selected) {
        if !selected || launching
            return
        target.Text := "Target: " profiles[row].Path
    }

    Restore(*) {
        launching := failed := false
        for control in [feedback, back, logButton, retry]
            control.Visible := false
        for control in controls
            control.Enabled := control.Visible := true
        OnMessage 0x0102, SelectByDigit
        list.Focus()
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
        if launching || !row
            return
        OnMessage 0x0102, SelectByDigit, 0
        if !keepLoading {
            picker.Destroy()
            onLaunch(profiles[row])
            return true
        }

        launching := true
        for control in controls {
            control.Enabled := false
            control.Visible := false
        }
        feedback.Visible := true
        feedback.Text := "Starting…"
            . Chr(10) "Profile: " profiles[row].Name Chr(10) Chr(10)
        DllCall("UpdateWindow", "Ptr", picker.Hwnd)
        SetTimer (() => onLaunch(profiles[row], picker, SetStatus)), -1
        return true
    }

    SetStatus(text, failure := false) {
        failed := failure
        feedback.Text .= text Chr(10)
        if failure {
            back.Visible := retry.Visible := true
            try {
                DirCreate configDir "\..\logs"
                FileAppend FormatTime(, "yyyy-MM-dd HH:mm:ss") Chr(10) feedback.Text Chr(10), logPath, "UTF-8"
                logButton.Visible := true
            }
            back.Focus()
        }
        DllCall("UpdateWindow", "Ptr", picker.Hwnd)
    }

    Dismiss(*) {
        if launching && !failed
            return true
        OnMessage 0x0102, SelectByDigit, 0
        picker.Destroy()
        onCancel()
        return true
    }
}

PickerTempFile() {
    outputName := Buffer(520, 0)
    if !DllCall("Kernel32\GetTempFileNameW", "Str", A_Temp, "Str", "tgr", "UInt", 0, "Ptr", outputName)
        throw OSError()
    return StrGet(outputName, "UTF-16")
}

PrepareChat(termGridDir, profile, setStatus) {
    command := PickerPython(termGridDir)
    output := PickerTempFile()
    consumed := 0
    ReadProgress() {
        try {
            text := FileRead(output, "UTF-8")
            if StrLen(text) > consumed {
                update := Trim(SubStr(text, consumed + 1), " `t`r`n")
                consumed := StrLen(text)
                if update != ""
                    setStatus(update)
            }
        }
    }
    try {
        command .= " -B -m backend.picker --config " QuoteFileArg(profile.Path)
            . " --output " QuoteFileArg(output)
        SetTimer ReadProgress, 100
        code := RunWait(command, termGridDir, "Hide")
        ReadProgress()
        if code
            throw Error("Startup stopped before TermGrid (exit " code ").")
    } finally {
        SetTimer ReadProgress, 0
        try FileDelete output
    }
}

PickerPython(termGridDir) {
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
    throw Error("Could not find Python for the aiChat startup.")
}

QuoteFileArg(path) {
    if InStr(path, '"')
        throw ValueError("A Windows file path cannot contain a double quote.")
    return '"' RegExReplace(path, "\\+$", "$0$0") '"'
}

CheckLaunchFile(path) {
    attributes := DllCall("Kernel32\GetFileAttributesW", "Str", path, "UInt")
    if attributes = 0xFFFFFFFF ; INVALID_FILE_ATTRIBUTES
        throw OSError()
    if attributes & 0x10 ; FILE_ATTRIBUTE_DIRECTORY
        throw OSError(267) ; ERROR_DIRECTORY
}

RunHiddenBatch(batchPath, configPath, handoff := "", &diagnostics := "", chatFirst := false) {
    CheckLaunchFile(batchPath)
    SplitPath batchPath, , &workingDir
    output := PickerTempFile()
    previousErrors := EnvGet("TERMGRID_PICKER_ERRORS")
    EnvSet "TERMGRID_PICKER_ERRORS", output
    ; cmd expands each quoted value once. Disable delayed expansion and invoke
    ; the batch directly so CALL cannot re-expand percent signs in a profile name.
    EnvSet "TERMGRID_PICKER_BATCH", batchPath
    EnvSet "TERMGRID_PICKER_CONFIG", configPath
    previousHandoff := EnvGet("TERMGRID_PICKER_WINDOW")
    previousChat := EnvGet("TERMGRID_CHAT_FIRST")
    EnvSet "TERMGRID_CHAT_FIRST", chatFirst ? "1" : ""
    EnvSet "TERMGRID_PICKER_WINDOW", handoff
    configArgument := configPath = "" ? "" : ' --config "%TERMGRID_PICKER_CONFIG%"'
    ; Redirect input so the batch files cannot wait for input in a hidden window.
    command := '"' A_WinDir '\System32\cmd.exe" /d /v:off /s /c ""%TERMGRID_PICKER_BATCH%"' configArgument ' <NUL >"%TERMGRID_PICKER_ERRORS%" 2>&1"'
    try {
        code := RunWait(command, workingDir, "Hide")
        diagnostics := code ? Trim(FileRead(output, "CP0"), " `t`r`n") : ""
        return code
    }
    catch ValueError as err {
        ; The working directory may have disappeared since the attributes check.
        if !DirExist(workingDir)
            throw OSError(3) ; ERROR_PATH_NOT_FOUND
        throw err
    }
    finally {
        EnvSet "TERMGRID_PICKER_BATCH", ""
        EnvSet "TERMGRID_PICKER_CONFIG", ""
        EnvSet "TERMGRID_CHAT_FIRST", previousChat
        EnvSet "TERMGRID_PICKER_WINDOW", previousHandoff
        EnvSet "TERMGRID_PICKER_ERRORS", previousErrors
        try FileDelete output
    }
}
