#Requires AutoHotkey v2.0
#Include ..\config\launch-termgrid-aichat.ahk

; Run with AutoHotkey64.exe /ErrorStdOut tests\test_ahk_launcher.ahk <empty scratch directory>.
try {
    RunLauncherTests(A_Args[1], A_Args.Length >= 2 && A_Args[2] = "--headless")
    FileAppend "AutoHotkey launcher checks passed.`n", "*"
    ExitApp 0
} catch Error as err {
    FileAppend err.Message " (line " err.Line ")`n" err.Stack "`n", "**"
    ExitApp 1
}

RunLauncherTests(root, headless) {
    termGrid := root "\TermGrid"
    configDir := termGrid "\config"
    restartDir := root "\aiChat\windows"
    DirCreate configDir
    DirCreate restartDir
    FileAppend "{}", configDir "\default.jsonc"

    restart := AiChatRestartController(root)
    Check(restart = restartDir "\server_ctl.ps1", "Uses the sibling aiChat controller")
    start := termGrid "\start.bat"
    trace := root "\trace.txt"
    argv := root "\argv.txt"
    restartArgs := root "\restart-argv.txt"
    savedRules := root "\saved-rules.txt"
    FileAppend "
    (
    param([string]$Action, [string]$RulesFile = '')
    if ($Action -ne 'restart' -or $args.Count -ne 0 -or
        ($PSBoundParameters.ContainsKey('RulesFile') -and !$RulesFile)) { exit 98 }
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot '..\..\restart-argv.txt'), $RulesFile)
    [IO.File]::AppendAllText((Join-Path $PSScriptRoot '..\..\trace.txt'), 'restart' + [Environment]::NewLine)
    if ([int]$env:PICKER_TEST_RESTART_EXIT) { exit [int]$env:PICKER_TEST_RESTART_EXIT }
    if ($RulesFile) {
        $contents = [IO.File]::ReadAllText($RulesFile)
        if (!$contents.StartsWith('rules for ')) { exit 8 }
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot '..\..\saved-rules.txt'), $contents)
    }
    exit 0
    )", restart
    rulesName := "rules.txt"
    lookup := LookupRulesFile.Bind(A_ScriptDir "\..")
    FileAppend "
    (
    @echo off
    powershell -NoProfile -NonInteractive -Command "if (-not [Console]::IsInputRedirected) { exit 99 }"
    if errorlevel 1 exit /b 99
    setlocal DisableDelayedExpansion
    echo termgrid>> ..\trace.txt
    set "PICKER_TEST_ARG1=%~1"
    set "PICKER_TEST_ARG2=%~2"
    set "PICKER_TEST_ARG3=%~3"
    set PICKER_TEST_ARG> ..\argv.txt
    exit /b %PICKER_TEST_START_EXIT%
    )", start

    errors := []
    expectedFailure := (message, details) => errors.Push([message, details])
    fakeBrowser := () => FileAppend("browser`n", trace)
    url := "http://192.168.1.181:8338/"
    launched := []
    cancelled := []
    newPicker := () => ShowConfigPicker(configDir, url,
        (profile) => launched.Push(profile), () => cancelled.Push(true))

    confirmed := []
    wasDetectingHidden := A_DetectHiddenWindows
    DetectHiddenWindows true
    pendingPicker := ShowConfigPicker(configDir, url, CheckImmediateFeedback,
        () => ExitApp(1), true, "Hide")
    ClickButton(pendingPicker["Launch"])
    Await(() => confirmed.Length = 1, "Launch feedback before background work")
    Check(WinGetClass(pendingPicker.Hwnd) = "AutoHotkeyGUI", "Picker window class for display handoff")
    Check(WinGetTitle(pendingPicker.Hwnd) = "Launch TermGrid + aiChat", "Canonical picker title")
    displayed := []
    message := DllCall("RegisterWindowMessageW", "Str", "TermGrid.Startup.SplashDisplayed.v1", "UInt")
    receiver := (wParam, lParam, messageId, hwnd) =>
        (hwnd = pendingPicker.Hwnd && wParam = 0 && lParam = 0) ? displayed.Push(true) : 0
    OnMessage message, receiver
    try {
        python := RulesLookupPython(A_ScriptDir "\\..")
        notify := "import sys; from backend.launcher import picker_notifier; notify=picker_notifier(sys.argv[1]); notify() if notify else sys.exit(1)"
        context := DllCall("GetCurrentProcessId", "UInt") ":" pendingPicker.Hwnd
        command := python " -B -c " QuoteFileArg(notify)
        Check(RunWait(command " " QuoteFileArg("1:" pendingPicker.Hwnd), A_ScriptDir "\\..", "Hide") = 1,
            "Display hint rejects a foreign process ID")
        Check(displayed.Length = 0, "The foreign process did not signal the picker")
        Check(RunWait(command " " QuoteFileArg(context), A_ScriptDir "\\..", "Hide") = 0,
            "The real picker may receive the display hint")
        Await(() => displayed.Length = 1, "One-way display message reached the hidden picker")
    } finally {
        OnMessage message, receiver, 0
        pendingPicker.Destroy()
        DetectHiddenWindows wasDetectingHidden
    }

    CheckImmediateFeedback(profile, surface, setStatus) {
        Check(!surface["Profiles"].Visible && !surface["Launch"].Enabled, "Picker disables extra launches")
        Check(InStr(surface["StartupStatus"].Text, "Starting TermGrid") &&
            InStr(surface["StartupStatus"].Text, "Profile: " profile.Name), "Selected profile shown immediately")
        setStatus("Looking up rules…")
        Check(InStr(surface["StartupStatus"].Text, "Looking up rules…"), "Picker status updates live")
        confirmed.Push(profile)
    }

    Check(FindProfiles(configDir).Length = 1, "Default-only discovery")
    if !headless {
        picker := newPicker()
        Check(picker["Profiles"].GetCount() = 1, "Default-only list")
        PostMessage 0x0010, 0, 0, picker.Hwnd ; WM_CLOSE is the title-bar close action.
        Await(() => cancelled.Length = 1, "Window close")
        Check(launched.Length = 0 && !FileExist(trace), "Window close ran nothing")
    }

    adversarial := "z & ^ %PATH% !PATH! (one)"
    for name in ["dChatroom - 4 Leaders", adversarial, "dChatroom"] {
        DirCreate configDir "\" name
        FileAppend "{}", configDir "\" name "\start.jsonc", "UTF-8"
        FileAppend "rules for " name, configDir "\" name "\" rulesName, "UTF-8"
    }
    DirCreate configDir "\Ignored\Nested"
    FileAppend "{}", configDir "\Ignored\Nested\start.jsonc"
    DirCreate configDir "\FolderOnly\start.jsonc"

    expected := ["Default", "dChatroom", "dChatroom - 4 Leaders", adversarial]
    if !headless {
        picker := newPicker()
        list := picker["Profiles"]
        Check(list.GetCount() = 4, "Immediate folders with a real start.jsonc only")
        Check(list.GetNext() = 1 && picker.FocusedCtrl = list, "Default selected and list focused")
        for index, name in expected {
            Check(list.GetText(index, 2) = name, "Sorted entries, row " index)
            relativePath := index = 1 ? "default.jsonc" : name "\start.jsonc"
            Check(list.GetText(index, 3) = relativePath, "Relative path, row " index)
        }
        Check(picker["Hint"].Text = "1–9, ↑/↓ select · Enter launch · Esc cancel", "Number-key hint")
        Check(picker["Target"].Text = "Target: " configDir "\default.jsonc", "Default target preview")
        ControlSend "{Down}", list.Hwnd
        Await(() => picker["Target"].Text = "Target: " configDir "\dChatroom\start.jsonc", "Selection preview")
        ClickButton(picker["Cancel"])
        Await(() => cancelled.Length = 2, "Cancel button")
        Check(launched.Length = 0 && !FileExist(trace), "Cancel button ran nothing")

        picker := newPicker()
        ControlSend "{Tab}", picker["Profiles"].Hwnd
        Await(() => picker.FocusedCtrl = picker["Cancel"], "Tab from list to Cancel")
        ControlSend "{Tab}", picker["Cancel"].Hwnd
        Await(() => picker.FocusedCtrl = picker["Launch"], "Tab from Cancel to Launch")
        ControlSend "{Tab}", picker["Launch"].Hwnd
        Await(() => picker.FocusedCtrl = picker["Profiles"], "Tab from Launch to list")
        ControlSend "{Esc}", picker["Profiles"].Hwnd
        Await(() => cancelled.Length = 3, "Escape key")
        Check(launched.Length = 0 && !FileExist(trace), "Escape key ran nothing")

        ; Exercise both physical key locations with focus on each interactive control.
        picker := newPicker()
        list := picker["Profiles"]
        for name in ["Profiles", "Cancel", "Launch"] {
            control := picker[name]
            for firstKey in [0x31, 0x61] {
                Loop 9 {
                    digit := Mod(A_Index, 9) + 1 ; Start at 2 so each valid digit changes selection.
                    key := "{vk" Format("{:02X}", firstKey + digit - 1) "}"
                    target := ""
                    if digit <= expected.Length
                        target := "Target: " configDir "\" (digit = 1 ? "default.jsonc" : expected[digit] "\start.jsonc")
                    CheckDigit(picker, control, key, digit, target)
                    Check(launched.Length = 0 && cancelled.Length = 3 && !FileExist(trace),
                        "Digit did not launch or cancel from " name)
                }
            }
        }
        ClickButton(picker["Cancel"])
        Await(() => cancelled.Length = 4, "Cancel after digits")

    } else {
        launched := FindProfiles(configDir)
    }

    EnvSet "PICKER_TEST_RESTART_EXIT", "0"
    EnvSet "PICKER_TEST_START_EXIT", "0"
    for index, name in expected {
        if !headless {
            picker := newPicker()
            if index = 3 {
                ControlSend "{vk63}", picker["Profiles"].Hwnd
                Await(() => picker["Profiles"].GetNext() = 3, "Numpad selects profile before Enter")
                ControlSend "{Enter}", picker["Profiles"].Hwnd
            } else {
                picker["Profiles"].Modify(index, "Select Focus Vis")
                if index = 1
                    ControlSend "{Enter}", picker["Profiles"].Hwnd
                else if index = 2
                    DoubleClickRow(picker["Profiles"], index)
                else
                    ClickButton(picker["Launch"])
            }
            Await(((records, count) => records.Length = count).Bind(launched, index), "Launch " name)
        }
        profile := launched[index]
        expectedPath := configDir "\" (index = 1 ? "default.jsonc" : name "\start.jsonc")
        Check(profile.Name = name && profile.Path = expectedPath, "Selected absolute path for " name)
        stages := []
        Check(LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup,
            (text) => stages.Push(text), "100:200"), "Launch sequence for " name)
        Check(stages.Length = 5 && stages[1] = "Looking up rules…" && stages[2] = "Rules ready"
            && stages[3] = "Restarting aiChat…" && stages[4] = "aiChat ready"
            && stages[5] = "Opening TermGrid…", "Sanitized progress order")
        Check(EnvGet("TERMGRID_PICKER_WINDOW") = "", "Picker handoff is removed from the parent")
        Check(NormalizedFile(trace) = "restart`ntermgrid`nbrowser`n", "Successful step order for " name)
        Check(NormalizedFile(argv) = "PICKER_TEST_ARG1=--config`nPICKER_TEST_ARG2=" expectedPath "`n",
            "Exact batch arguments for " name)
        expectedRules := index = 1 ? "" : configDir "\" name "\" rulesName
        Check(FileRead(restartArgs, "UTF-8") == expectedRules, "Exact restart argument for " name)
        if expectedRules != ""
            Check(FileRead(savedRules, "UTF-8") == "rules for " name, "Selected rules imported for " name)
        Check(errors.Length = 0, "Unexpected failure for " name)
        FileDelete trace
        FileDelete argv
    }

    profile := launched[3]
    EnvSet "PICKER_TEST_RESTART_EXIT", "7"
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Fail step 1")
    Check(NormalizedFile(trace) = "restart`n" && !FileExist(argv), "Step 1 failure stopped launch")
    Check(errors[1][1] = "aiChat restart failed (exit code 7)", "Step 1 error title")
    Check(InStr(errors[1][2], "Step 1 of 3 failed for " profile.Name) && InStr(errors[1][2], profile.Path)
        && InStr(errors[1][2], "Check aiChat output"), "Step 1 error details")
    FileDelete trace

    EnvSet "PICKER_TEST_RESTART_EXIT", "0"
    EnvSet "PICKER_TEST_START_EXIT", "13"
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Fail step 2")
    Check(NormalizedFile(trace) = "restart`ntermgrid`n", "Step 2 failure stopped launch")
    Check(errors[2][1] = "TermGrid failed to start (exit code 13)", "Step 2 error title")
    Check(InStr(errors[2][2], "Step 2 of 3 failed for " profile.Name) && InStr(errors[2][2], profile.Path)
        && InStr(errors[2][2], "Fix the config or check TermGrid output"), "Step 2 error details")

    FileDelete trace
    FileDelete argv
    EnvSet "PICKER_TEST_START_EXIT", "0"
    FileMove restart, restart ".disabled"
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Missing restart batch")
    CheckMissingBatch(errors[3], 1, 2, restart)
    Check(!FileExist(trace) && !FileExist(argv), "Missing restart batch ran no steps")
    FileMove restart ".disabled", restart

    FileMove start, start ".disabled"
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Missing TermGrid batch")
    CheckMissingBatch(errors[4], 2, 2, start)
    Check(NormalizedFile(trace) = "restart`n" && !FileExist(argv),
        "Missing TermGrid batch stopped before TermGrid and browser")
    FileDelete trace
    FileMove start ".disabled", start

    missingParentBatch := restartDir "\missing\server_ctl.ps1"
    Check(!LaunchProfile(profile, missingParentBatch, start, fakeBrowser, expectedFailure, lookup), "Missing batch directory")
    CheckMissingBatch(errors[5], 1, 3, missingParentBatch)
    Check(!FileExist(trace) && !FileExist(argv), "Missing batch directory ran no steps")

    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, FailedRulesLookup),
        "Failed lookup stopped the launcher")
    Check(errors[6][1] = "TermGrid rules-file lookup failed" && !FileExist(trace) && !FileExist(argv),
        "Failed lookup ran no steps")

    rulesBefore := FileRead(savedRules, "UTF-8")
    Check(LaunchProfile(launched[1], restart, start, fakeBrowser, expectedFailure, lookup),
        "Launch without a rules file after importing another profile")
    Check(FileRead(restartArgs, "UTF-8") == "" && FileRead(savedRules, "UTF-8") == rulesBefore,
        "Absent rules file preserves the room's current rules")
    FileDelete trace
    FileDelete argv

    invalidRules := configDir "\" profile.Name "\" rulesName
    FileDelete invalidRules
    FileAppend "invalid rules", invalidRules, "UTF-8"
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Invalid rules failed")
    Check(errors[7][1] = "aiChat restart failed (exit code 8)" && NormalizedFile(trace) = "restart`n"
        && !FileExist(argv) && FileRead(savedRules, "UTF-8") == rulesBefore,
        "Invalid rules stopped panes and preserved the room's current rules")
    FileDelete trace
    FileDelete invalidRules

    DirCreate invalidRules
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Rules directory failed")
    Check(errors[8][1] = "TermGrid rules-file lookup failed" && !FileExist(trace) && !FileExist(argv),
        "Directory stopped the launcher before restart")
    DirDelete invalidRules

    FileDelete profile.Path
    FileAppend '{"dchatroom_rules_file": "old.txt"}', profile.Path, "UTF-8"
    Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Legacy field failed")
    Check(errors[9][1] = "TermGrid rules-file lookup failed" && InStr(errors[9][2], "Place rules.txt beside the layout")
        && !FileExist(trace) && !FileExist(argv), "Legacy field stopped the launcher before restart")
    FileDelete profile.Path
    FileAppend "{}", profile.Path, "UTF-8"
    FileAppend "rules for lock check", invalidRules, "UTF-8"
    lock := DllCall("Kernel32\CreateFileW", "Str", invalidRules, "UInt", 0x80000000,
        "UInt", 0, "Ptr", 0, "UInt", 3, "UInt", 0, "Ptr", 0, "Ptr")
    Check(lock != -1, "Lock rules file for the read-access check")
    try {
        Check(!LaunchProfile(profile, restart, start, fakeBrowser, expectedFailure, lookup), "Inaccessible rules failed")
        Check(errors[10][1] = "TermGrid rules-file lookup failed" && !FileExist(trace) && !FileExist(argv),
            "Read-access error stopped the launcher before restart")
    } finally {
        DllCall("Kernel32\CloseHandle", "Ptr", lock)
    }

    if headless
        return

    Loop 7 {
        extraProfile := configDir "\Fixture " A_Index
        DirCreate extraProfile
        FileAppend "{}", extraProfile "\start.jsonc"
    }
    picker := newPicker()
    list := picker["Profiles"]
    Check(list.GetCount() = 11, "Picker with more than nine profiles")
    Loop list.GetCount() {
        keyLabel := A_Index <= 9 ? String(A_Index) : ""
        Check(list.GetText(A_Index, 1) == keyLabel, "Key label on row " A_Index)
    }
    ControlSend "{vk39}", list.Hwnd
    Await(() => list.GetNext() = 9, "Digit selects the ninth row below the fold")
    ControlSend "{Down}", list.Hwnd
    Await(() => list.GetNext() = 10, "Arrows can select a row without a key label")
    ClickButton(picker["Cancel"])
    Await(() => cancelled.Length = 5, "Cancel after selecting a row without a key label")
}

FailedRulesLookup(path) {
    throw Error("Profile cannot be read.")
}

CheckDigit(picker, control, key, digit, target) {
    list := picker["Profiles"]
    previousRow := list.GetNext()
    previousTarget := picker["Target"].Text
    expected := DescribeFocus(control)
    detail := ""
    Loop 3 {
        if !WinActive(picker.Hwnd)
            WinActivate picker.Hwnd
        control.Focus()
        afterFocus := ReadFocus(picker)
        beforeKey := ReadFocus(picker)
        detail := key " expected " expected "; after Focus(): " afterFocus.Description
            . "; before digit: " beforeKey.Description

        if afterFocus.Active && beforeKey.Active {
            Check(afterFocus.Control = control && beforeKey.Control = control, "Digit focus setup: " detail)
            ControlSend key, control.Hwnd
            if target != "" {
                Await(() => list.GetNext() = digit && picker["Target"].Text = target,
                    "Digit " digit " from " control.Name " using " key)
            } else {
                Sleep 50 ; Let the posted key be processed before asserting no change.
                Check(list.GetNext() = previousRow && picker["Target"].Text = previousTarget,
                    "Missing row for " key " from " control.Name)
            }
            afterKey := ReadFocus(picker)
            detail .= "; after digit: " afterKey.Description
            if afterKey.Active {
                Check(afterKey.Control = control, "Digit changed focus: " detail)
                return
            }
        } else {
            detail .= "; after digit: key withheld"
        }

        ; Foreground loss clears the observed focus. Retry only after reactivating the fixture.
        FileAppend "Picker deactivated during focus check: " detail "`n", "*"
    }
    throw Error("Could not verify digit focus with the picker active: " detail)
}

ReadFocus(picker) {
    focused := picker.FocusedCtrl
    active := WinActive(picker.Hwnd) != 0
    return {Control: focused, Active: active,
        Description: DescribeFocus(focused) " (picker active=" (active ? "yes" : "no") ")"}
}

DescribeFocus(control) {
    return control ? control.Name " [" Format("0x{:X}", control.Hwnd) "]" : "none"
}

CheckMissingBatch(failure, step, code, batchPath) {
    Check(InStr(failure[1], "(Windows error " code ")"), "Windows error " code " for " batchPath)
    Check(InStr(failure[2], "Step " step " of 3") && InStr(failure[2], "File: " batchPath),
        "Missing-batch details for " batchPath)
}

DoubleClickRow(list, row) {
    rect := Buffer(16, 0)
    Check(SendMessage(0x100E, row - 1, rect.Ptr, list.Hwnd), "Read row bounds") ; LVM_GETITEMRECT
    point := (NumGet(rect, 4, "Int") + 3) << 16 | (NumGet(rect, 0, "Int") + 4)
    PostMessage 0x0201, 1, point, list.Hwnd ; WM_LBUTTONDOWN
    PostMessage 0x0202, 0, point, list.Hwnd ; WM_LBUTTONUP
    PostMessage 0x0203, 1, point, list.Hwnd ; WM_LBUTTONDBLCLK
    PostMessage 0x0202, 0, point, list.Hwnd
}

ClickButton(button) {
    PostMessage 0x00F5, 0, 0, button.Hwnd ; BM_CLICK
}

NormalizedFile(path) {
    return StrReplace(FileRead(path), "`r")
}

Await(condition, description) {
    deadline := A_TickCount + 2000
    while !condition() && A_TickCount < deadline
        Sleep 15
    Check(condition(), description)
}

Check(condition, description) {
    if !condition
        throw Error(description)
}
