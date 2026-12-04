"""The hosted demo's limits, Turnstile and status (H-1, decision 0030).

Everything here is off unless `HOSTED=1`, read on every request: with it off, `HostedLimits` passes
every request through untouched and `GET /api/demo-status` answers `{"hosted": false, ...}`.

With `HOSTED=1`, on the limited routes (`/api/chat`, the session paths, the cart and checkout
writes, the handoff and `/api/staff/*`):
- The client is the one `CF-Connecting-IP` value. The gateway is reachable only from the Cloudflare
  tunnel (compose publishes nothing), and cloudflared sets that header, so it is trusted only here.
  A limited request with none, or with more than one, is refused (fail closed).
- `POST /api/chat` needs a session that passed Turnstile. The first message carries the widget's
  token in `X-Turnstile-Token`; the gateway checks it with Cloudflare's siteverify (a
  `TurnstileVerifier`) and remembers the session. A missing, bad, unreachable or timed-out check is
  refused (fail closed). Then the message counts against the session's limit (the user's pick P3,
  20) and the IP's limit per UTC day (P4, 40). Every accepted message counts, misses included.
- `POST /api/handoff` starts a Care run, which can go live: it needs a session that already passed
  Turnstile (no token is taken there) and counts as one message against both budgets (security
  review M2). `handoff.py` caps its shopper turns at the hosted message length.
- An IPv6 client is counted by its /64, an IPv4 one by its address (security review L2); a value
  that is not an IP address is refused.
- New sessions per IP per hour, writes (cart, checkout, handoff, sign-in) per session per minute
  (SA-01 PR 2's F5) and staff reads per IP per minute (OPS-1 L4 (3)).
- A limit answers 429, a refusal 403, both with the structured error (hard rule 10).

`/api/demo-status` and `/api/healthz` are never limited, so the banner and the container health
checks work with no header. The status's `live` is cached for a few seconds, so a flood of status
reads never reaches the proxy's ledger lock (security review L5). All counters are in this
process's memory, so the gateway runs as one process (`northwind_gateway.serve`, one worker).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx2 as httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from northwind_common.llm import proxy_url
from northwind_common.mcp_gate import ASGIApp, Receive, Scope, Send
from northwind_gateway.session import (
    HANDOFF_PATH,
    HOSTED_ENV,
    ISSUED_STATE_KEY,
    PR2_PATHS,
    SESSION_PATHS,
    SIGNIN_PATH,
    STATE_KEY,
    hosted_on,
)

log = logging.getLogger(__name__)

__all__ = ["HOSTED_ENV", "hosted_on"]

STATUS_PATH = "/api/demo-status"
STAFF_PREFIX = "/api/staff"  # staff.routes.STAFF_PREFIX, pinned equal (no import: no cycle)
EXEMPT_PATHS = frozenset({STATUS_PATH, "/api/healthz"})
CHAT_PATH = "/api/chat"
WRITE_PATHS = frozenset(
    {p for p in PR2_PATHS if p not in ("/api/orders", "/api/checkout/summary")}
    | {HANDOFF_PATH, SIGNIN_PATH}
)
TOKEN_HEADER = b"x-turnstile-token"
CLIENT_IP_HEADER = b"cf-connecting-ip"
MAX_TOKEN_CHARS = 2048
SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
SITEVERIFY_SECONDS = 5.0
PROXY_STATUS_PATH = "/_northwind/hosted"  # northwind_hosting.proxy.STATUS_PATH (pinned equal)
PROXY_STATUS_SECONDS = 2.0
LIVE_CACHE_SECONDS = 5.0  # security review L5: status reads never queue on the ledger lock
MAX_TRACKED = 100_000  # bounds every counter and the verified set

TURNSTILE_NEEDED = "Please confirm you're a person to start the chat."
TURNSTILE_FAILED = "That check didn't work. Please try it again."
NO_CLIENT = "This request could not be accepted."
SESSION_LIMIT = "This chat has reached the demo's message limit. Start a new chat tomorrow."
IP_LIMIT = "The demo's message limit for today has been reached. Please come back tomorrow."
SLOW_DOWN = "Too many requests. Please wait a moment and try again."
TOO_LONG = "Please keep your message under {n} characters."


def _int(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class Limits:
    messages_per_session: int
    messages_per_ip_day: int
    sessions_per_ip_hour: int
    writes_per_session_minute: int
    staff_per_ip_minute: int
    max_message_chars: int

    @classmethod
    def from_env(cls) -> Limits:
        return cls(
            messages_per_session=_int("HOSTED_MESSAGES_PER_SESSION", 20),  # P3
            messages_per_ip_day=_int("HOSTED_MESSAGES_PER_IP_DAY", 40),  # P4
            sessions_per_ip_hour=_int("HOSTED_SESSIONS_PER_IP_HOUR", 30),
            writes_per_session_minute=_int("HOSTED_WRITES_PER_SESSION_MINUTE", 30),
            staff_per_ip_minute=_int("HOSTED_STAFF_PER_IP_MINUTE", 60),
            max_message_chars=_int("HOSTED_MAX_MESSAGE_CHARS", 500),  # P5
        )


def max_message_chars() -> int | None:
    """The hosted message-length cap, or None with hosting off (chat.py's own 2,000 stands)."""
    return Limits.from_env().max_message_chars if hosted_on() else None


class Counter:
    """Counts per (key, window), bounded: the oldest keys go first past `MAX_TRACKED`."""

    def __init__(self) -> None:
        self._counts: OrderedDict[tuple[str, int], int] = OrderedDict()
        self._lock = threading.Lock()

    def take(self, key: str, window: int, limit: int) -> bool:
        """Count one more if it stays within `limit`; False (nothing counted) otherwise."""
        with self._lock:
            slot = (key, window)
            used = self._counts.get(slot, 0)
            if used >= limit:
                return False
            self._counts[slot] = used + 1
            self._counts.move_to_end(slot)
            while len(self._counts) > MAX_TRACKED:
                self._counts.popitem(last=False)
            return True

    def used(self, key: str, window: int) -> int:
        with self._lock:
            return self._counts.get((key, window), 0)

    def give_back(self, key: str, window: int) -> None:
        with self._lock:
            slot = (key, window)
            if self._counts.get(slot, 0) > 0:
                self._counts[slot] -= 1


class TurnstileVerifier(Protocol):
    async def check_token(self, token: str, client_ip: str) -> bool:
        """True only for a token Cloudflare accepts. Raising is a refusal too."""


class SiteVerify:
    """Cloudflare's siteverify, with the secret from the environment. No secret: every check
    fails (fail closed)."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport  # tests only

    async def check_token(self, token: str, client_ip: str) -> bool:
        secret = os.environ.get("TURNSTILE_SECRET_KEY")
        if not secret:
            log.error("turnstile: no secret configured")
            return False
        async with httpx.AsyncClient(
            timeout=SITEVERIFY_SECONDS, trust_env=False, transport=self._transport
        ) as client:
            reply = await client.post(
                SITEVERIFY_URL, data={"secret": secret, "response": token, "remoteip": client_ip}
            )
        if reply.status_code != 200:
            return False
        body = reply.json()
        return isinstance(body, dict) and body.get("success") is True


Clock = Callable[[], float]


@dataclass
class HostedState:
    """The process's counters and the sessions that passed Turnstile."""

    verifier: TurnstileVerifier = field(default_factory=SiteVerify)
    clock: Clock = time.time
    session_messages: Counter = field(default_factory=Counter)
    ip_messages: Counter = field(default_factory=Counter)
    ip_sessions: Counter = field(default_factory=Counter)
    session_writes: Counter = field(default_factory=Counter)
    ip_staff: Counter = field(default_factory=Counter)
    _verified: OrderedDict[str, None] = field(default_factory=OrderedDict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    # One message's two counts (session, IP) are taken together or not at all.
    chat_lock: threading.Lock = field(default_factory=threading.Lock)
    # The proxy's last `live` answer and when it was read (`clock`), for `/api/demo-status`, and
    # the one read in flight, which every status request waits on (re-review N2).
    live_seen: tuple[float, bool] | None = None
    live_pending: asyncio.Future[bool] | None = None

    def day(self) -> int:
        return datetime.fromtimestamp(self.clock(), UTC).date().toordinal()

    def hour(self) -> int:
        return int(self.clock() // 3600)

    def minute(self) -> int:
        return int(self.clock() // 60)

    def is_verified(self, session: str) -> bool:
        with self._lock:
            return session in self._verified

    def mark_verified(self, session: str) -> None:
        with self._lock:
            self._verified[session] = None
            self._verified.move_to_end(session)
            while len(self._verified) > MAX_TRACKED:
                self._verified.popitem(last=False)


_state = HostedState()


def hosted_state() -> HostedState:
    return _state


def use_state(state: HostedState) -> None:
    """Tests only: a fresh state (fake verifier, fixed clock)."""
    global _state
    _state = state


def _limited(path: str) -> bool:
    return path in SESSION_PATHS or path == STAFF_PREFIX or path.startswith(STAFF_PREFIX + "/")


def _header_values(scope: Scope, name: bytes) -> list[str]:
    return [
        bytes(value).decode("latin-1").strip()
        for header, value in scope.get("headers") or ()
        if bytes(header).lower() == name
    ]


def _one(values: list[str]) -> str | None:
    return values[0] if len(values) == 1 and values[0] and "," not in values[0] else None


def client_key(raw: str) -> str | None:
    """The key the per-IP limits count by: an IPv4 address, or an IPv6 address's /64 (one
    subscriber's usual allocation). None for anything that is not an IP address."""
    try:
        address = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network((address, 64), strict=False))
    return str(address)


async def _send_json(send: Send, status: int, body: dict[str, Any]) -> None:
    response = JSONResponse(status_code=status, content=body, headers={"Cache-Control": "no-store"})
    await send({"type": "http.response.start", "status": status, "headers": response.raw_headers})
    await send({"type": "http.response.body", "body": response.body})


def _error(category: str, retryable: bool, message: str, code: str) -> dict[str, Any]:
    return {
        "isError": True,
        "errorCategory": category,
        "isRetryable": retryable,
        "message": message,
        "code": code,
    }


class HostedLimits:
    """ASGI, inside `SessionMiddleware` (it reads the session the middleware bound)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not hosted_on():
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path", ""))
        if path in EXEMPT_PATHS or not _limited(path):
            await self.app(scope, receive, send)
            return
        refusal = await self._check(scope, path, str(scope.get("method", "GET")).upper())
        if refusal is not None:
            status, body = refusal
            await _send_json(send, status, body)
            return
        await self.app(scope, receive, send)

    async def _check(
        self, scope: Scope, path: str, method: str
    ) -> tuple[int, dict[str, Any]] | None:
        state = hosted_state()
        limits = Limits.from_env()
        raw_client = _one(_header_values(scope, CLIENT_IP_HEADER))
        client = None if raw_client is None else client_key(raw_client)
        if client is None:
            return 403, _error("permission", False, NO_CLIENT, "no_client")
        slow = 429, _error("transient", True, SLOW_DOWN, "rate_limited")
        if path == STAFF_PREFIX or path.startswith(STAFF_PREFIX + "/"):
            if not state.ip_staff.take(client, state.minute(), limits.staff_per_ip_minute):
                return slow
            return None
        session_state = scope.get("state") or {}
        if session_state.get(ISSUED_STATE_KEY) and not state.ip_sessions.take(
            client, state.hour(), limits.sessions_per_ip_hour
        ):
            return slow
        session = session_state.get(STATE_KEY)
        if method == "POST" and path in WRITE_PATHS and isinstance(session, str):
            if not state.session_writes.take(
                session, state.minute(), limits.writes_per_session_minute
            ):
                return slow
        if method == "POST" and path == CHAT_PATH:
            return await self._chat(scope, state, limits, client, raw_client or "", session)
        if method == "POST" and path == HANDOFF_PATH:
            if not isinstance(session, str) or not state.is_verified(session):
                return 403, _error("permission", False, TURNSTILE_NEEDED, "turnstile_required")
            return _take_message(state, limits, client, session)
        return None

    async def _chat(
        self,
        scope: Scope,
        state: HostedState,
        limits: Limits,
        client: str,
        remote_ip: str,
        session: object,
    ) -> tuple[int, dict[str, Any]] | None:
        if not isinstance(session, str):
            return 403, _error("permission", False, TURNSTILE_NEEDED, "turnstile_required")
        if not state.is_verified(session):
            token = _one(_header_values(scope, TOKEN_HEADER))
            if token is None:
                return 403, _error("permission", False, TURNSTILE_NEEDED, "turnstile_required")
            if len(token) > MAX_TOKEN_CHARS:
                return 403, _error("permission", False, TURNSTILE_FAILED, "turnstile_failed")
            try:
                ok = await state.verifier.check_token(token, remote_ip)
            except Exception as error:  # noqa: BLE001 - unreachable or timed out: refused
                log.error("turnstile check failed: %s", type(error).__name__)
                ok = False
            if not ok:
                return 403, _error("permission", False, TURNSTILE_FAILED, "turnstile_failed")
            state.mark_verified(session)
        return _take_message(state, limits, client, session)


def _take_message(
    state: HostedState, limits: Limits, client: str, session: str
) -> tuple[int, dict[str, Any]] | None:
    """One message from the session's and the IP's budgets, both or neither."""
    day = state.day()
    with state.chat_lock:
        if not state.session_messages.take(session, 0, limits.messages_per_session):
            return 429, _error("business", False, SESSION_LIMIT, "session_limit")
        if not state.ip_messages.take(client, day, limits.messages_per_ip_day):
            state.session_messages.give_back(session, 0)
            return 429, _error("business", False, IP_LIMIT, "ip_limit")
    return None


router = APIRouter()


async def _proxy_live() -> bool:
    try:
        async with httpx.AsyncClient(timeout=PROXY_STATUS_SECONDS, trust_env=False) as client:
            reply = await client.get(proxy_url().rstrip("/") + PROXY_STATUS_PATH)
        body = reply.json() if reply.status_code == 200 else None
    except Exception as error:  # noqa: BLE001 - no answer is "not live", never an error
        log.info("hosted proxy status unknown: %s", type(error).__name__)
        return False
    return isinstance(body, dict) and body.get("live") is True


async def _cached_live() -> bool:
    """The proxy's answer, read at most once per `LIVE_CACHE_SECONDS`, by one request at a time:
    the others wait on the read in flight instead of starting their own."""
    state = hosted_state()
    now = state.clock()
    seen = state.live_seen
    if seen is not None and 0 <= now - seen[0] < LIVE_CACHE_SECONDS:
        return seen[1]
    pending = state.live_pending
    loop = asyncio.get_running_loop()
    if pending is None or pending.done() or pending.get_loop() is not loop:
        pending = loop.create_task(_refresh_live(state, now))
        state.live_pending = pending
    return await asyncio.shield(pending)


async def _refresh_live(state: HostedState, now: float) -> bool:
    live = await _proxy_live()
    state.live_seen = (now, live)
    return live


@router.get(STATUS_PATH, include_in_schema=False)
async def demo_status() -> JSONResponse:
    """200 in every mode. `hosted` false: no banner, no Turnstile. Hosted: whether a live answer
    can be made now (the proxy's own answer; anything else is not live) and the public site key."""
    if not hosted_on():
        body: dict[str, Any] = {"hosted": False, "live": False, "turnstile_site_key": None}
    else:
        site_key = os.environ.get("TURNSTILE_SITE_KEY") or None
        body = {"hosted": True, "live": await _cached_live(), "turnstile_site_key": site_key}
    return JSONResponse(body, headers={"Cache-Control": "no-store"})
