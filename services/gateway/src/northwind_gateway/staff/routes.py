"""OPS-1: the demo staff console's routes: `GET /api/staff/<view>`, read-only, no sign-in.

With DEMO_STAFF_DASHBOARD off (the default), every method on every staff path is the same 404 as a
path that does not exist, so nothing tells a caller the console is there. With it on, only GET
answers; any other method is that same 404. A stream, when part 2 adds one, registers through
`staff_route` and so gets the same guard (test_ops1_flag.py walks the app's routes for it).
Every response is screened (`screen.screen`) and never cached.

OPS-1 part 2 (decision 0029): `GET /api/staff/stream` is the live view's server-sent events: each
new trace event in the demo store, screened, with the map step it is. It is a staff path like the
views, behind the same gate and guard, and it ends after `STREAM_SECONDS`, when the console
reconnects from the offset it was last sent.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from northwind_gateway.demo_store import demo_store
from northwind_gateway.staff import live, views
from northwind_gateway.staff.flag import staff_enabled
from northwind_gateway.staff.screen import ScreenUnavailable, ready, screen

STAFF_PREFIX = "/api/staff"
# The methods the tests try on every staff path: each but GET is the unknown-path 404 (StaffGate).
ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
NO_STORE = {"Cache-Control": "no-store"}
STREAM_PATH = f"{STAFF_PREFIX}/stream"
VIEW_PATHS = frozenset({*(f"{STAFF_PREFIX}/{view}" for view in views.VIEWS), STREAM_PATH})
STREAM_SECONDS = 300.0  # one connection; the console then reconnects from its offset
POLL_SECONDS = 0.4
SEED_EVENTS = 2_000  # read at connect, so a trace already running keeps its entry point
MAX_STREAMS = 32  # open at once: the console is public and unauthenticated (security review L5)
BUSY = {
    "isError": True,
    "errorCategory": "transient",
    "isRetryable": True,
    "message": "Too many live consoles are open; try again shortly.",
}
# Each open stream: its admission time and whether its body started. A stream is counted from
# admission, not from its first byte, so a burst cannot pass the cap together (re-review N4).
# Only a place whose body never ran (the client left first) expires, after a stream's lifetime; a
# running stream keeps its place until its body ends, even if its client stopped reading (N9).
_open_streams: dict[object, tuple[float, bool]] = {}


def _started(token: object) -> None:
    if token in _open_streams:
        _open_streams[token] = (_open_streams[token][0], True)


def _admit() -> object | None:
    now = time.monotonic()
    for token, (at, started) in list(_open_streams.items()):
        if not started and now - at > STREAM_SECONDS + 5:
            del _open_streams[token]
    if len(_open_streams) >= MAX_STREAMS:
        return None
    token = object()
    _open_streams[token] = (now, False)
    return token


NO_STORE_ENVELOPE = {
    "isError": True,
    "errorCategory": "business",
    "isRetryable": False,
    "message": "The demo console has no store: live traces are off.",
}
UNAVAILABLE = {
    "isError": True,
    "errorCategory": "transient",
    "isRetryable": False,
    "message": "The demo console is unavailable.",
}

router = APIRouter()
Src = Annotated[views.Sources, Depends(views.sources)]


def not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Not Found")


def guard(request: Request) -> None:
    """Off: 404, before anything is read. On: GET only."""
    if not staff_enabled() or request.method != "GET":
        raise not_found()


def staff_route(view: str, build: Callable[[views.Sources], dict[str, Any]]) -> None:
    @router.api_route(
        f"{STAFF_PREFIX}/{view}",
        # GET only: StaffGate turns every other method into the unknown-path 404 before routing,
        # and CHK-01's route pin sees only GET on /api/staff/orders.
        methods=["GET"],
        include_in_schema=False,
        dependencies=[Depends(guard)],
    )
    def read(src: Src) -> JSONResponse:
        try:
            ready()
        except ScreenUnavailable:
            return JSONResponse(status_code=503, content=UNAVAILABLE, headers=NO_STORE)
        return JSONResponse(content=screen(build(src)), headers=NO_STORE)

    read.__name__ = f"staff_{view}"


for _view, _build in views.VIEWS.items():
    staff_route(_view, _build)


def _sse(name: str, data: Any) -> bytes:
    return f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()


async def _events(request: Request, offset: int | None) -> AsyncIterator[bytes]:
    store = demo_store()
    if store is None:
        return
    sink = store.traces
    # Off the event loop, like every read after it: a long history never stalls a shopper (L5).
    seed = await asyncio.to_thread(sink.read_tail, SEED_EVENTS)
    entries = {str(e["trace"]): str(e.get("entry", "")) for e in seed if e.get("kind") == "start"}
    size = await asyncio.to_thread(sink.size)
    # An offset past the end is from before `make demo-purge`: carry on from now, as a new console.
    position = size if offset is None or offset > size else offset
    yield _sse("hello", {"offset": position})
    deadline = time.monotonic() + STREAM_SECONDS
    while time.monotonic() < deadline:
        if await request.is_disconnected():
            return
        found, position = await asyncio.to_thread(sink.read_from, position)
        items = []
        for event in found:
            trace_id = str(event.get("trace"))
            if event.get("kind") == "start":
                entries[trace_id] = str(event.get("entry", ""))
            entry = entries.get(trace_id)
            if entry is not None:
                items.append(live.stream_item(event, entry))
        if items:
            yield _sse("trace", {"offset": position, "events": screen(items)})
        await asyncio.sleep(POLL_SECONDS)
    yield _sse("bye", {"offset": position})


@router.get(STREAM_PATH, include_in_schema=False, dependencies=[Depends(guard)])
async def staff_stream(request: Request, offset: int | None = None) -> Any:
    try:
        ready()
    except ScreenUnavailable:
        return JSONResponse(status_code=503, content=UNAVAILABLE, headers=NO_STORE)
    if demo_store() is None:
        return JSONResponse(status_code=409, content=NO_STORE_ENVELOPE, headers=NO_STORE)
    token = _admit()
    if token is None:
        return JSONResponse(status_code=503, content=BUSY, headers=NO_STORE)
    start = None if offset is None or offset < 0 else offset
    return StreamingResponse(
        _counted(token, _events(request, start)),
        media_type="text/event-stream",
        headers=NO_STORE,
    )


async def _counted(token: object, stream: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
    """Marks the stream's place as started, and releases it when it ends, however it ends."""
    _started(token)
    try:
        async for chunk in stream:
            yield chunk
    finally:
        _open_streams.pop(token, None)


class StaffGate:
    """ASGI, in front of routing (security review L1): any path that is /api/staff or under it gets
    exactly the unknown-path 404, under any method, unless the console is on, the method is GET and
    the path is exactly a view. So with the flag off nothing answers differently from a path that
    does not exist: no trailing-slash redirect to a staff route, no 405 or Allow header for an
    unlisted method. The route guard stays behind it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = str(scope.get("path", ""))
            if path == STAFF_PREFIX or path.startswith(f"{STAFF_PREFIX}/"):
                allowed = staff_enabled() and scope.get("method") == "GET" and path in VIEW_PATHS
                if not allowed:
                    await JSONResponse({"detail": "Not Found"}, status_code=404)(
                        scope, receive, send
                    )
                    return
        await self.app(scope, receive, send)
