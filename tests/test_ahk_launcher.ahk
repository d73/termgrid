#Requires AutoHotkey v2.0
#Include ..\config\launch-termgrid.ahk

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
    DirCreate configDir
    FileAppend '{"profile":"fixture","workspaces":[{"workspace":"Test","panes":[]}]}', configDir "\default.jsonc"
    start := termGrid "\start.bat"
    trace := root "\trace.txt"
    argv := root "\argv.txt"
    teams := root "\profiles"
    suffix := " [team-1234567890abcdef1234]\TermGrid"
    DirCreate configDir "\Legacy"
    FileAppend "{}", configDir "\Legacy\start.jsonc"
    FileAppend "{}", configDir "\Legacy\config.jsonc"
    Check(!FindProfiles(configDir).Length, "Ignore default and legacy configs")
    DirCreate teams "\Incomplete"
    FileAppend "{}", teams "\Incomplete\start.jsonc"
    empty := ShowConfigPicker(configDir, (*) => ExitApp(1), (*) => 0, false, "Hide")
    Check(!empty["Profiles"].GetCount() && !empty["Launch"].Enabled, "No incomplete teams")
    empty.Destroy()
    AddTeam(name) {
        DirCreate teams "\" name suffix
        FileAppend "{}", teams "\" name suffix "\start.jsonc"
        FileAppend "{}", teams "\" name suffix "\config.jsonc"
    }
    AddTeam("Alpha")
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
    if not "%PICKER_TEST_START_EXIT%"=="0" echo executable not found 1>&2
    exit /b %PICKER_TEST_START_EXIT%
    )", start
    ; Exercise the real hidden progress reader against an isolated stub.
    DirCreate termGrid "\backend"
    FileAppend "", termGrid "\backend\__init__.py"
    FileAppend "
    (
    import pathlib, sys, time
    output = pathlib.Path(sys.argv[sys.argv.index('--output') + 1])
    output.write_text('Waiting for aiChat', encoding='utf-8')
    time.sleep(0.35)
    with output.open('a', encoding='utf-8') as log:
        log.write(' Test error')
    sys.exit(1)
    )", termGrid "\backend\picker.py"
    updates := []
    try {
        PrepareChat(termGrid, {Path: configDir "\default.jsonc"}, (text) => updates.Push(text))
        throw Error("Failed startup was accepted")
    } catch Error as err {
        Check(InStr(err.Message, "Startup stopped"), "Failure stops TermGrid handoff")
    }
    Check(updates.Length = 2 && updates[1] = "Waiting for aiChat" && updates[2] = "Test error",
        "Progress and error shown during launch")
    launched := []
    cancelled := []
    newPicker := () => ShowConfigPicker(configDir,
        (profile) => launched.Push(profile), () => cancelled.Push(true))

    confirmed := []
    wasDetectingHidden := A_DetectHiddenWindows
    DetectHiddenWindows true
    failures := []
    testPicker := ShowConfigPicker(configDir, FailLaunch, () => ExitApp(1), true, "Hide")
    Check(testPicker["Launch"].Enabled, "Launch enabled immediately")
    ClickButton(testPicker["Launch"])
    Await(() => failures.Length = 1, "Failure shown")
    Check(InStr(testPicker["StartupStatus"].Text, "Test failure"), "Specific error displayed")
    ClickButton(testPicker["Retry"])
    Await(() => failures.Length = 2, "Retry")
    ClickButton(testPicker["Back"])
    Await(() => testPicker["Launch"].Enabled, "Back to picker")
    Check(testPicker["Profiles"].GetNext() = 1, "Back preserves selection")
    testPicker.Destroy()

    FailLaunch(profile, surface, setStatus) {
        setStatus("Test failure", true)
        failures.Push(profile.Name)
    }

    pendingPicker := ShowConfigPicker(configDir, CheckImmediateFeedback,
        () => ExitApp(1), true, "Hide")
    Check(pendingPicker["ChatFirst"].Value = 1, "aiChat defaults to first")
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
        python := PickerPython(A_ScriptDir "\\..")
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
        Check(InStr(surface["StartupStatus"].Text, "Starting…") &&
            InStr(surface["StartupStatus"].Text, "Profile: " profile.Name), "Selected profile shown immediately")
        setStatus("Starting aiChat…")
        Check(InStr(surface["StartupStatus"].Text, "Starting aiChat…"), "Picker status updates live")
        confirmed.Push(profile)
    }

    Check(FindProfiles(configDir).Length = 1, "Single team discovery")
    if !headless {
        picker := newPicker()
        Check(picker["Profiles"].GetCount() = 1, "Single team list")
        PostMessage 0x0010, 0, 0, picker.Hwnd ; WM_CLOSE is the title-bar close action.
        Await(() => cancelled.Length = 1, "Window close")
        Check(launched.Length = 0 && !FileExist(trace), "Window close ran nothing")
    }

    adversarial := "z & ^ %PATH% !PATH! (one)"
    for name in ["Team - 4 Leaders", adversarial, "Team", "Ignored\Nested"]
        AddTeam(name)
    DirCreate teams "\FolderOnly\start.jsonc"
    FileAppend "{}", teams "\FolderOnly\config.jsonc"

    expected := ["Alpha", "Team", "Team - 4 Leaders", adversarial]
    Check(FindProfiles(configDir).Length = expected.Length, "Only complete direct team folders")
    if !headless {
        picker := newPicker()
        list := picker["Profiles"]
        Check(list.GetCount() = 4, "Immediate folders with a real start.jsonc only")
        Check(list.GetNext() = 1 && picker.FocusedCtrl = list, "First team selected and list focused")
        for index, name in expected {
            Check(list.GetText(index, 2) = name, "Sorted entries, row " index)
            relativePath := "profiles\" name suffix "\start.jsonc"
            Check(list.GetText(index, 3) = relativePath, "Relative path, row " index)
        }
        Check(picker["Hint"].Text = "1–9, ↑/↓ select · Enter launch · Esc cancel", "Number-key hint")
        Check(picker["Target"].Text = "Target: " teams "\Alpha" suffix "\start.jsonc", "First target preview")
        ControlSend "{Down}", list.Hwnd
        Await(() => picker["Target"].Text = "Target: " teams "\Team" suffix "\start.jsonc", "Selection preview")
        ClickButton(picker["Cancel"])
        Await(() => cancelled.Length = 2, "Cancel button")
        Check(launched.Length = 0 && !FileExist(trace), "Cancel button ran nothing")

        picker := newPicker()
        ControlSend "{Tab}", picker["Profiles"].Hwnd
        Await(() => picker.FocusedCtrl = picker["Cancel"], "Tab to Cancel")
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
                        target := "Target: " teams "\" expected[digit] suffix "\start.jsonc"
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
        expectedPath := teams "\" name suffix "\start.jsonc"
        Check(profile.Name = name && profile.Path = expectedPath, "Selected absolute path for " name)
        Check(RunHiddenBatch(start, profile.Path, "100:200") = 0, "Launch " name)
        Check(EnvGet("TERMGRID_PICKER_WINDOW") = "", "Picker handoff is removed from the parent")
        Check(NormalizedFile(trace) = "termgrid`n", "Successful step order for " name)
        Check(NormalizedFile(argv) = "PICKER_TEST_ARG1=--config`nPICKER_TEST_ARG2=" expectedPath "`n",
            "Exact batch arguments for " name)
        FileDelete trace
        FileDelete argv
    }
    EnvSet "PICKER_TEST_START_EXIT", "7"
    Check(RunHiddenBatch(start, launched[2].Path, "", &diagnostics) = 7, "Forward batch failure")
    Check(diagnostics = "executable not found", "Forward hidden startup diagnostics")
    try {
        RunHiddenBatch(start ".missing", launched[2].Path)
        throw Error("Missing batch was accepted")
    } catch OSError as err {
        Check(err.Number = 2, "Missing batch error")
    }
    if headless
        return

    Loop 7
        AddTeam("Fixture " A_Index)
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
