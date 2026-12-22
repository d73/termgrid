"""Start layout panes in dependency order once their required services respond."""

import asyncio
import logging
from graphlib import TopologicalSorter

from backend.error_report import format_error
from backend.pane_start import start_pane
from backend.panes import starts_automatically
from backend.service_readiness import ServiceUnavailable, wait_for_service


def record_start_failure(pane, exc):
    pane_id = pane.definition["id"]
    cwd = pane.definition.get("cwd", "not specified")
    reason = "".join(c if c.isprintable() else " " for c in str(exc))
    context = "".join(c if c.isprintable() else " " for c in f"Pane {pane_id}. Working directory: {cwd}")
    pane.lifecycle.failed(format_error("Startup failed:", reason, context))


async def wait_for_pane_bridge(pane):
    if pane.bridge:
        try:
            timeout = pane.definition.get("readyTimeout", 45)
            await asyncio.wait_for(pane.bridge.startup_finished.wait(), timeout)
        except TimeoutError:
            logging.getLogger(__name__).warning(
                "Pane %s did not connect to its bridge; continuing startup", pane.definition["id"],
            )


async def start_automatic(panes):
    """Start enabled panes in dependency order without blocking on pending service checks."""
    automatic = {pane.definition["id"]: pane for pane in panes if starts_automatically(pane.definition)}
    dependencies = {pane_id: [value for value in pane.definition.get("readyAfter", []) if value in automatic]
                    for pane_id, pane in automatic.items()}
    remaining = list(TopologicalSorter(dependencies).static_order())
    requirements = {pane_id: pane.definition.get("requiresServices", []) for pane_id, pane in automatic.items()}
    services = {service["name"]: service for entries in requirements.values() for service in entries}
    completed = set()
    waited = set()
    async with asyncio.TaskGroup() as group:
        checks = {name: group.create_task(wait_for_service(service)) for name, service in services.items()}
        while remaining:
            pending_checks = set()
            for pane_id in remaining:
                if any(value not in completed for value in dependencies[pane_id]):
                    continue
                pane_checks = [checks[service["name"]] for service in requirements[pane_id]]
                unfinished = {check for check in pane_checks if not check.done()}
                if unfinished:
                    pending_checks.update(unfinished)
                    continue
                pane = automatic[pane_id]
                error = next((check.result() for check in pane_checks if check.result()), None)
                try:
                    if error:
                        raise ServiceUnavailable(error)
                    for prerequisite in dependencies[pane_id]:
                        if prerequisite in waited:
                            continue
                        waited.add(prerequisite)
                        await wait_for_pane_bridge(automatic[prerequisite])
                    pane.lifecycle.clear_start_error()
                    await start_pane(pane)
                except Exception as exc:
                    record_start_failure(pane, exc)
                    logging.getLogger(__name__).error("Auto-start failed for pane %s: %s", pane_id, exc)
                completed.add(pane_id)
                remaining.remove(pane_id)
                if not error:
                    await asyncio.sleep(0.5)
                break
            else:
                await asyncio.wait(pending_checks, return_when=asyncio.FIRST_COMPLETED)


async def start_with_requirements(pane):
    pane.lifecycle.clear_start_error()
    requirements = pane.definition.get("requiresServices", [])
    if requirements:
        results = await asyncio.gather(*(wait_for_service(item) for item in requirements))
        for error in results:
            if error:
                raise ServiceUnavailable(error)
    await start_pane(pane)
