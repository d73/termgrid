"""Mutable runtime state for one TermGrid ASGI application."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass, field

from backend.core import Presence
from backend.diagnostics import Diagnostics, ParserDiagnostics
from backend.layout_runtime import LayoutRuntime
from backend.lifecycle import ApplicationLifecycle
from backend.panes import Pane
from backend.shutdown_progress import ShutdownProgress
from backend.tickets import Tickets


@dataclass
class AppState:
    panes: dict[str, Pane] = field(default_factory=dict)
    layout: LayoutRuntime | None = None
    selected_layout: LayoutRuntime | None = None
    lifecycle: ApplicationLifecycle = field(default_factory=ApplicationLifecycle)
    notice: str = ""
    port: int | None = None
    token: str = field(default_factory=lambda: secrets.token_urlsafe(32), repr=False)
    instance_id: str = field(default_factory=lambda: secrets.token_hex(16))
    shutdown: Callable[[], None] | None = None
    control_token: str | None = field(default=None, repr=False)
    tickets: Tickets = field(default_factory=Tickets)
    diagnostics: Diagnostics = field(default_factory=Diagnostics)
    restart_clients: set = field(default_factory=set)
    workspace: object | None = None
    restarting: bool = False
    presence: Presence = field(default_factory=Presence)
    parser_diagnostics: ParserDiagnostics | None = None
    progress: ShutdownProgress = field(default_factory=ShutdownProgress)
