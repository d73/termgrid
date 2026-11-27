OnError(TermGridLogAhkError)

TermGridLogAhkError(thrown, mode) {
    try {
        detail := thrown is Error ? Format("{1}:{2}: {3}", thrown.File, thrown.Line, thrown.Message) : String(thrown)
        FileAppend(Format("Gateway tray error ({1}): {2}`n", mode, detail), "**", "UTF-8")
    }
    return 1
}
