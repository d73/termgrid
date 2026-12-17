"""Bounded terminal screen reconstruction for agent activity."""

import codecs
import threading


def _switching_screen_type(pyte):
    """Route pyte's parsed events to the active primary or alternate buffer."""

    class SwitchingScreen(pyte.Screen):
        def __init__(self, cols, rows):
            # Each buffer is a normal pyte Screen; this subclass is the event listener.
            self.primary = pyte.Screen(cols, rows)
            self.alternate = pyte.Screen(cols, rows)
            self.current = self.primary
            self.alternate_mode = None
            self.uncertain = False

        def set_mode(self, *modes, **kwargs):
            if not kwargs.get("private"):
                self.current.set_mode(*modes, **kwargs)
                return
            for mode in modes:
                if mode not in (47, 1047, 1049):
                    self.current.set_mode(mode, **kwargs)
                    continue
                if self.alternate_mode is not None:
                    self.uncertain = True
                    continue
                if mode == 1049:
                    self.primary.save_cursor()
                    self.alternate.reset()
                self.alternate_mode = mode
                self.current = self.alternate

        def reset_mode(self, *modes, **kwargs):
            if not kwargs.get("private"):
                self.current.reset_mode(*modes, **kwargs)
                return
            for mode in modes:
                if mode not in (47, 1047, 1049):
                    self.current.reset_mode(mode, **kwargs)
                    continue
                if self.alternate_mode != mode:
                    self.uncertain = True
                    continue
                self.current = self.primary
                self.alternate_mode = None
                if mode == 1049:
                    self.primary.restore_cursor()
                if mode == 1047:
                    self.alternate.reset()

        def reset(self):
            self.primary.reset()
            self.alternate.reset()
            self.current = self.primary
            self.alternate_mode = None
            self.uncertain = False

        def resize_both(self, cols, rows):
            self.primary.resize(lines=rows, columns=cols)
            self.alternate.resize(lines=rows, columns=cols)

    # pyte caches event bindings when the stream attaches, so each generated
    # method looks up the active buffer at call time rather than at attach time.
    def forward(name):
        def dispatch(self, *args, **kwargs):
            return getattr(self.current, name)(*args, **kwargs)

        return dispatch

    for name in pyte.Stream.events - {"set_mode", "reset_mode", "reset"}:
        setattr(SwitchingScreen, name, forward(name))
    return SwitchingScreen


class ScreenModel:
    """Keep bounded visible rows in memory; uncertain reconstruction is unknown."""

    def __init__(self, cols=100, rows=30):
        self.lock = threading.Lock()
        self.cols, self.rows = cols, rows
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.valid = False
        self.failed = False
        try:
            import pyte
        except (ImportError, OSError):
            self.screen = self.stream = None
        else:
            self.screen = _switching_screen_type(pyte)(cols, rows)
            self.stream = pyte.Stream(self.screen)

    def feed(self, data):
        with self.lock:
            if self.stream is None or self.screen is None:
                return
            try:
                text = self.decoder.decode(data)
                if not text:
                    return
                self.stream.feed(text)
                # Parser failure is sticky; a fresh model is needed after an exception.
                self.valid = not self.failed and not self.screen.uncertain
            except Exception:
                # Parser failures make the state unknown; never log screen bytes.
                self.valid = False
                self.failed = True

    def resize(self, cols, rows):
        with self.lock:
            if not (2 <= cols <= 500 and 1 <= rows <= 300):
                self.valid = False
                self.failed = True
                return
            self.cols, self.rows = cols, rows
            if self.screen is not None:
                try:
                    self.screen.resize_both(cols, rows)
                except Exception:
                    self.valid = False
                    self.failed = True

    def snapshot(self):
        with self.lock:
            if not self.valid or self.screen is None:
                return {"type": "screen", "valid": False, "rows": []}
            return {
                "type": "screen",
                "valid": True,
                "rows": [row[: self.cols] for row in self.screen.current.display[: self.rows]],
            }
