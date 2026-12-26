"""Shared Inspector endpoints behind the TermGrid loopback guard."""

import sys
from pathlib import Path

from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from backend.inspector_handoff import connected_counts

from backend.api.dependencies import ServiceState, layout_runtime
from backend.paths import managed_team

REPO = Path(__file__).resolve().parents[3]
STATIC = REPO / "object_kernel" / "static"


def register_inspector(app, *, builder_root=None):
    # Source launches normally put only TermGrid on the module search path.
    if str(REPO) not in sys.path:
        sys.path.append(str(REPO))

    @app.get("/inspector/")
    def inspector():
        return FileResponse(STATIC / "index.html")

    @app.get("/inspector/inspector.css")
    def stylesheet():
        return FileResponse(STATIC / "inspector.css")

    @app.get("/inspector/inspector.js")
    def script():
        return FileResponse(STATIC / "inspector.js")

    @app.post("/api/inspector/{operation}")
    async def invoke(operation: str, data: dict, state: ServiceState):
        from object_kernel.live import dispatch

        try:
            profile = None
            if builder_root is None:
                runtime = layout_runtime(state)
                root = runtime.root
                if managed_team(root, runtime.path) is not None:
                    profile = runtime.path.parent.parent
                host = "builder" if profile is None or data.get("directory") is True else "termgrid"
            else:
                root = Path(builder_root)
                host = "builder"
            extra = {}
            if host == "termgrid" and operation == "dump" and str(data.get("ref", "")).startswith("Workspace:"):
                extra["presence"] = connected_counts(state)
            return await run_in_threadpool(dispatch, profile, root / "config" / "teams.jsonc",
                                           operation, data, host=host, **extra)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
