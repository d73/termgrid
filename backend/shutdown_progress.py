"""Read-only shutdown observer. The child never owns cleanup or any team locks."""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from typing import NamedTuple

STEPS = {
    "freeze": "Block new terminal actions",
    "cancel": "Cancel background tasks",
    "request": "Request graceful agent exits",
    "stop": "Stop remaining terminals",
    "connections": "Close connections",
    "readers": "Wait for output readers",
    "parser": "Stop the parser",
    "verify": "Verify terminal exits",
    "control": "Clear the control record",
    "chat": "Stop chat",
    "team": "Release team lock",
    "profile": "Release profile lock",
}


class TeamInfo(NamedTuple):
    team: str
    room: str
    pid: int
    owned: bool
    team_lock: str
    profile_lock: str


class ShutdownProgress:
    def __init__(self):
        self.child = None
        self.metadata = None
        self.failed = set()

    @property
    def shared_chat(self):
        return self.metadata is not None and not self.metadata.owned

    def start(self, state):
        if self.child or not self.metadata or os.name != "nt" or getattr(sys, "frozen", False):
            return
        try:
            self.failed.clear()
            team, room, pid, owned, team_lock, profile_lock = self.metadata
            details = [f"TermGrid    PID {os.getpid()}",
                       f"{room}    PID {pid}" + ("" if owned else "    (shared, left running)")]
            spaces = {key: space["name"] for space in state.layout.config.workspaces
                      for key in space.get("layout", {})}
            for key, pane in state.panes.items():
                number = getattr(pane.process, "pid", None)
                status = f"PID {number}" if number else "PID unavailable"
                details.append(f"{spaces.get(key, team)}   /   {pane.definition['title']}    {status}")
            details.extend(["", f"Team lock\n{team_lock}", f"Profile lock\n{profile_lock}"])
            steps = dict(STEPS)
            if owned:
                steps["chat"] = f"Stop {room}"
            else:
                del steps["chat"]
            self.child = subprocess.Popen(
                [sys.executable, "-I", "-B", __file__], creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0)
            self.send([team, steps, details])
        except Exception:
            # Missing UI support must never interrupt shutdown.
            self.close()

    def fail(self, key, reason):
        self.failed.add(key)
        self.send([key, reason])

    def send(self, event):
        if self.child:
            try:
                self.child.stdin.write((json.dumps(event) + "\n").encode("ascii"))
            except (OSError, ValueError):
                self.close()

    def close(self):
        if self.child:
            child, self.child = self.child, None
            try:
                child.stdin.close()
            except OSError:
                pass

    @contextmanager
    def step(self, key):
        try:
            yield
        except BaseException as error:
            self.fail(key, str(error) or type(error).__name__)
            raise
        else:
            if key not in self.failed:
                self.send([key, None])

    def run(self, key, action, *args, **kwargs):
        if not self.child:
            return action(*args, **kwargs)
        with self.step(key):
            action(*args, **kwargs)


def window():
    import queue
    import threading
    import tkinter as tk
    from tkinter import ttk
    from tkinter.scrolledtext import ScrolledText

    team, steps, details = json.loads(sys.stdin.readline())
    groups = [("Prepare for shutdown", ["freeze", "cancel"]),
              ("Close agent terminals", list(steps)[2:8]),
              ("Clear the control record", ["control"])]
    if "chat" in steps:
        groups.append((steps["chat"], ["chat"]))
    groups.append(("Release team and profile locks", ["team", "profile"]))
    events = queue.Queue()

    def receive():
        try:
            for line in sys.stdin:
                events.put(json.loads(line))
        finally:
            events.put(None)

    threading.Thread(target=receive, daemon=True).start()
    root = tk.Tk()
    root.withdraw()
    root.title("DTU")
    root.configure(bg="white", padx=22, pady=16)
    root.option_add("*Font", "{Segoe UI} 11")
    root.option_add("*Label.Background", "white")
    root.option_add("*Label.Foreground", "#102b4c")
    header = tk.Frame(root, bg="white")
    header.pack(fill="x")
    count = tk.Label(header)
    count.pack(side="right")
    tk.Label(header, text=f"Shutting down {team}", font=("Segoe UI", 15),
             wraplength=370, justify="left").pack(side="left")
    bar = ttk.Progressbar(root, maximum=len(steps), length=465)
    bar.pack(fill="x", pady=10)
    labels = [tk.Label(root, anchor="w", wraplength=450, justify="left") for _ in groups]
    for label in labels:
        label.pack(fill="x", pady=2)
    error = tk.Label(root, fg="#a32222", wraplength=455, justify="left")
    panel = ScrolledText(root, width=60, height=14, bg="#eff7ff", fg="#102b4c",
                         relief="flat", padx=10, pady=8, wrap="char", font=("Segoe UI", 10))

    def toggle():
        if panel.frame.winfo_manager():
            panel.pack_forget()
            button.config(text="Show details")
        else:
            panel.pack(fill="both", expand=True, pady=6)
            button.config(text="Hide details")

    button = ttk.Button(root, text="Show details", command=toggle)
    button.pack(anchor="w", pady=6)
    done = set()
    failed = set()

    def show_error(reason):
        if not error.winfo_manager():
            error.config(text=reason)
            error.pack(before=button, anchor="w")
            ttk.Button(root, text="Close", command=root.destroy).pack(anchor="e")

    def mark(keys):
        if failed.intersection(keys):
            return "✕"
        return "✓" if done.issuperset(keys) else "○"

    def render():
        count.config(text=f"{len(done)} of {len(steps)}")
        bar["value"] = len(done)
        for label, (title, keys) in zip(labels, groups):
            symbol = mark(keys)
            label.config(text=f"{symbol}    {title}", fg={"✓": "#007563", "✕": "#a32222"}.get(symbol, "#102b4c"))
        pos = panel.yview()[0]
        panel.config(state="normal")
        panel.delete("1.0", "end")
        panel.insert("end", "\n".join([f"{mark([k])}   {v}" for k, v in steps.items()] + [""] + details))
        panel.config(state="disabled")
        panel.yview_moveto(pos)

    def poll():
        try:
            item = events.get_nowait()
        except queue.Empty:
            root.after(60, poll)
            return
        if item is None:
            if len(done) == len(steps):
                root.after(300, root.destroy)
            else:
                show_error("Shutdown ended before all steps could be verified.")
            return
        key, reason = item
        if reason:
            failed.add(key)
            show_error(f"{steps[key]} — {reason}")
        else:
            done.add(key)
        render()
        root.after(55, poll)

    render()
    root.update_idletasks()
    x = max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2)
    y = max(0, (root.winfo_screenheight() - 640) // 2)
    root.geometry(f"+{x}+{y}")
    root.deiconify()
    root.after(60, poll)
    root.mainloop()


if __name__ == "__main__":
    window()
