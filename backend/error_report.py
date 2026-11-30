"""Report early failures even when the browser window could not be opened."""
import ctypes
import os
import sys
from textwrap import wrap

MAX_ERROR_LINE = 119


def format_error(headline, *details):
    """Format an error for display, keeping every detail and continuation indented."""
    lines = []
    for part in (headline, *details):
        for line in str(part).splitlines():
            line = line.lstrip("\t")
            if not line:
                continue
            indent = "\t" if lines else ""
            if len(indent + line) <= MAX_ERROR_LINE:
                lines.append(indent + line)
            else:
                lines.extend(wrap(line, width=MAX_ERROR_LINE, initial_indent=indent,
                                  subsequent_indent="\t", break_on_hyphens=False, drop_whitespace=False,
                                  expand_tabs=False, replace_whitespace=False))
    return "\n".join(lines)


def report(message):
    message = str(message)
    if sys.stderr:
        print(message, file=sys.stderr, flush=True)
    if os.name == "nt" and os.environ.get("TERMGRID_INTERACTIVE") == "1":
        ctypes.windll.user32.MessageBoxW(None, message, "TermGrid error", 0x10)
