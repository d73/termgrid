"""Poll catalog readiness endpoints without blocking pane startup."""

import asyncio
import ipaddress
import json
from urllib.parse import urlsplit

import h11

MAX_RESPONSE_BYTES = 16 * 1024
REQUEST_TIMEOUT = 3.0  # must exceed AgentChattr's 1 s listener probes so its 503 is seen


class ServiceUnavailable(RuntimeError):
    """The pane's required service did not become ready."""


async def read_ready_json(url, expected):
    address = urlsplit(url)
    host = address.hostname
    if address.scheme != "http" or address.username is not None or address.fragment or not host:
        raise ValueError("readiness URL must use loopback HTTP")
    # Resolve localhost without consulting DNS or the system hosts file.
    ip = ipaddress.ip_address("127.0.0.1" if host == "localhost" else host)
    if not ip.is_loopback:
        raise ValueError("readiness URL must use loopback HTTP")
    target = address.path or "/"
    if address.query:
        target += f"?{address.query}"
    connection = h11.Connection(h11.CLIENT, max_incomplete_event_size=MAX_RESPONSE_BYTES)
    request = connection.send(h11.Request(
        method="GET", target=target, headers=[("Host", address.netloc), ("Connection", "close")],
    )) + connection.send(h11.EndOfMessage())
    reader, writer = await asyncio.open_connection(str(ip), address.port if address.port is not None else 80)
    try:
        writer.write(request)
        await writer.drain()
        body = bytearray()
        while True:
            event = connection.next_event()
            if event is h11.NEED_DATA:
                connection.receive_data(await reader.read(4096))
            elif isinstance(event, h11.Response) and event.status_code != 200:
                return f"HTTP {event.status_code}"
            elif isinstance(event, h11.ConnectionClosed):
                return "connection closed before the readiness response"
            elif isinstance(event, h11.Data):
                body.extend(event.data)
                if len(body) > MAX_RESPONSE_BYTES:
                    return "response body exceeds the size limit"
            elif isinstance(event, h11.EndOfMessage):
                payload = json.loads(body)
                if isinstance(payload, dict) and all(
                    key in payload and json.dumps(payload[key], sort_keys=True) == json.dumps(value, sort_keys=True)
                    for key, value in expected.items()
                ):
                    return None
                return "JSON did not contain the expected readiness fields"
    finally:
        writer.close()


async def wait_for_service(service):
    """Return None when ready, or an actionable error after the deadline."""
    check = service["check"]
    timeout = service["timeoutSeconds"]
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    detail = None
    while (remaining := deadline - loop.time()) > 0:
        try:
            async with asyncio.timeout(min(remaining, REQUEST_TIMEOUT)):
                detail = await read_ready_json(check["url"], check["expect"])
                if detail is None:
                    return None
        except TimeoutError:
            # Keep the last definite reason; a cut-off final attempt says nothing new.
            detail = detail or "request timed out"
        except OSError:
            detail = "could not connect to the readiness endpoint"
        except (ValueError, h11.ProtocolError, RecursionError):
            detail = "invalid readiness URL or response"
        await asyncio.sleep(min(service["intervalSeconds"], max(0, deadline - loop.time())))
    name = service["name"]
    return (f"Service {name} did not become ready within {timeout:g}s ({check['url']}, {detail or 'request timed out'}). "
            f"Start {name} and retry.")
