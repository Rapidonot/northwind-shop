"""The hosted demo's LLM proxy (H-1, decision 0030).

It sits where the dev proxy sits (`LLM_PROXY_URL`), so every model call of the hosted gateway goes
through it. It reuses `llm-replay`'s request handling by import and changes none of it: the same
tool-order fix, scrub, match key and request hash, so a recorded request hits its cassette here
exactly as in replay.

For each request:
1. The placeholder credential only, no fallback beta (as the dev proxy).
2. Recordings first, at no cost: a hit in any of the configured suites is served as recorded.
3. A miss goes live only when live is on: `HOSTED_LIVE=1` at start, no `HOSTED_LIVE_OFF` flag file
   in the store directory (checked on every request; an error checking it is "off"), a readable
   ledger (checked on every request; missing is "off", never "$0 spent") and no key leak seen
   before. Otherwise the answer is the fixed "resting" error, which the assistant turns into its
   `resting` code.
4. A live request must pass `llm-replay`'s runner gate, by import (security review M1): POST
   `/v1/messages` only, the body size, one meaning, the field, model, `max_tokens`, content,
   settings, client-tools-only and beta allow-lists, ASCII headers. So no server tool, whose fees
   the ledger could not price, is ever forwarded. Then it is admitted and reserved at its worst
   case in one locked step (`HostedLedger`); a cap that would be crossed is "resting" too. The
   upstream response is read whole and scanned for the key's secret part (every form the runner
   scans: raw, decoded JSON and joined model text) before any of it is sent on. A response that
   holds it is never sent; live stops, and the off flag is written so a restart stays off.
5. Nothing is written but the ledger (and the off flag after a leak): no cassette, no request
   log, no miss diff, and no list of calls or misses is kept in memory. The one log line per call
   holds an outcome and a cost.
"""

from __future__ import annotations

import json
import logging
import os
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import anyio
import httpx2 as httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from northwind_common.llm import DEFAULT_MAX_OUTPUT_TOKENS, PLACEHOLDER_API_KEY
from northwind_hosting.config import KEY_ENV, LIVE_OFF_FLAG, HostedSettings
from northwind_hosting.ledger import CapReached, Hold, HostedLedger, LedgerUnavailable
from northwind_llm_replay.cassette import Cassette, CassetteStore
from northwind_llm_replay.pricing import UnpricedModelError, price_for, worst_case_usd
from northwind_llm_replay.proxy import (
    DEFAULT_UPSTREAM,
    FORWARD_HEADERS,
    MODE_PATH,
    PRICED_PATH,
    auth_verdict,
    error_response,
    fallback_betas,
    parse_sse_usage,
    split_test_prefix,
)
from northwind_llm_replay.runner import (
    ALLOWED_BETAS,
    ALLOWED_FIELDS,
    ALLOWED_MODELS,
    ALLOWED_QUERIES,
    MAX_BODY_BYTES,
    _body_content_allowed,
    _has_one_meaning,
    _settings_allowed,
    _tools_allowed,
    readable_forms,
    secret_part,
)
from northwind_llm_replay.scan import key_fragments
from northwind_llm_replay.scrub import match_key, request_hash, scrub
from northwind_llm_replay.tool_order import reordered_request

log = logging.getLogger("northwind_hosting")

STATUS_PATH = "/_northwind/hosted"
# The assistant matches this phrase in the CLI's result text (`turn._result_error`): keep in step.
RESTING = "the live demo is resting"
BLOCKED = "the hosted proxy blocked this response"
UPSTREAM_FAILED = "upstream request failed"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
UPSTREAM_TIMEOUT = httpx.Timeout(300.0, connect=10.0)


def resting() -> JSONResponse:
    # 400, not 5xx: the CLI must not retry it (as the replay proxy's miss).
    return error_response(400, "business", False, RESTING)


def environ_key() -> str | None:
    value = os.environ.get(KEY_ENV)
    return value if value else None


def leaks(text: str, key: str) -> bool:
    """Any 16-character piece of the key's secret part in any readable form of `text` (the
    runner's scan, on the same part: a piece overlapping the public prefix would hold only a few
    secret characters; security review L1)."""
    fragments = key_fragments(secret_part(key))
    forms = readable_forms(text)
    return any(fragment in form for form in forms for fragment in fragments)


def refused_shape(
    method: str, path: str, query: str, raw: bytes, body: Any, headers: dict[str, str]
) -> str | None:
    """The runner gate's request checks (`RunnerGate.refuse`), less its window and claim parts:
    the outcome word of the first one failed, or None. Every check is `llm-replay`'s own object."""
    if method != "POST" or path != PRICED_PATH or query not in ALLOWED_QUERIES:
        return "refused-path"
    if len(raw) > MAX_BODY_BYTES:
        return "refused-body"
    if not isinstance(body, dict) or not _has_one_meaning(raw):
        return "refused-body"
    if set(body) - ALLOWED_FIELDS:
        return "refused-field"
    if body.get("model") not in ALLOWED_MODELS:
        return "refused-model"
    max_tokens = body.get("max_tokens")
    if (
        not isinstance(max_tokens, int)
        or isinstance(max_tokens, bool)
        or not 0 < max_tokens <= DEFAULT_MAX_OUTPUT_TOKENS
    ):
        return "refused-max-tokens"
    if not _body_content_allowed(body):
        return "refused-content"
    if not _settings_allowed(body):
        return "refused-setting"
    if not _tools_allowed(body):
        return "refused-tool"
    betas = {b.strip() for b in headers.get("anthropic-beta", "").split(",") if b.strip()}
    if betas - ALLOWED_BETAS:
        return "refused-beta"
    if not all(headers[name].isascii() for name in FORWARD_HEADERS if name in headers):
        return "refused-header"
    return None


def raise_flag(settings: HostedSettings) -> bool:
    """Create the off flag (after a key leak), so a restart keeps live off until the operator
    rotates the key and removes it. True when the flag is there afterwards."""
    try:
        fd = os.open(
            settings.store_dir / LIVE_OFF_FLAG, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600
        )
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        # The directory entry too, so a power loss right after cannot lose it (re-review N10).
        directory = os.open(settings.store_dir, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError:
        return False
    return True


def flag_says_off(settings: HostedSettings) -> bool:
    """True when the off flag exists or the check itself fails (fail closed)."""
    try:
        # The directory must be there: a missing one is a failed check, never "no flag".
        if not stat.S_ISDIR(os.stat(settings.store_dir).st_mode):
            return True
    except OSError:
        return True
    try:
        os.lstat(settings.store_dir / LIVE_OFF_FLAG)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


@dataclass
class HostedProxy:
    settings: HostedSettings
    ledger: HostedLedger
    key: Callable[[], str | None] = environ_key
    upstream_url: str = DEFAULT_UPSTREAM
    transport: httpx.AsyncBaseTransport | None = None  # tests only
    _latched_off: bool = False
    _stores: list[CassetteStore] = field(default_factory=list)
    _client: httpx.AsyncClient | None = None

    def __post_init__(self) -> None:
        # No canary file and no scan secret: these stores only read.
        self._stores = [
            CassetteStore(self.settings.cassette_root, suite, canaries=frozenset())
            for suite in self.settings.suites
        ]

    # -- state -----------------------------------------------------------------------------
    def live_now(self) -> bool:
        """Live is on only when every check passes; any doubt is off."""
        if not self.settings.live_at_start or self._latched_off:
            return False
        if flag_says_off(self.settings):
            return False
        if self.key() is None:
            return False
        try:
            spend = self.ledger.check()
        except LedgerUnavailable:
            return False
        return (
            spend.today_usd < self.ledger.daily_cap_usd
            and spend.total_usd < self.ledger.total_cap_usd
        )

    def _hit(self, request_hash_: str) -> Cassette | None:
        for store in self._stores:
            hit = store.get(request_hash_)
            if hit is not None:
                return hit
        return None

    def _client_get(self) -> httpx.AsyncClient:
        if self._client is None:
            # trust_env=False: the key must not route through an HTTPS_PROXY from the env.
            self._client = httpx.AsyncClient(
                timeout=UPSTREAM_TIMEOUT, trust_env=False, transport=self.transport
            )
        return self._client

    @staticmethod
    def _note(outcome: str, cost: float | None = None) -> None:
        """One line per call: a fixed outcome word and a cost. Nothing the caller sent."""
        log.info("hosted call: %s%s", outcome, "" if cost is None else f" cost={cost:.6f}")

    # -- request handling ------------------------------------------------------------------
    async def handle(self, request: Request) -> Response:
        test_id, path = split_test_prefix(request.url.path)
        if request.method == "GET" and path == MODE_PATH:
            # The demo console's question. "replay" only when nothing can go live; otherwise
            # "hosted", which the console shows as unknown (recordings and live calls mix).
            live = await anyio.to_thread.run_sync(self.live_now)
            return JSONResponse({"mode": "hosted" if live else "replay"})
        if request.method == "GET" and path == STATUS_PATH:
            live = await anyio.to_thread.run_sync(self.live_now)
            return JSONResponse({"live": live}, headers={"Cache-Control": "no-store"})
        full_path = path + (f"?{request.url.query}" if request.url.query else "")
        raw = await request.body()
        headers = {k.lower(): v for k, v in request.headers.items()}
        if auth_verdict(headers, PLACEHOLDER_API_KEY) != "placeholder":
            self._note("refused-auth")
            return error_response(401, "permission", False, "the hosted proxy refused this caller")
        if fallback_betas(headers):
            self._note("refused-fallback")
            return error_response(400, "validation", False, "fallback betas are never forwarded")
        try:
            body: Any = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            body = None
        reordered = reordered_request(raw, body)
        if reordered is not None:
            raw, body = reordered
        try:
            scrubbed = scrub(body)
        except Exception:  # noqa: BLE001 - fail closed, the body is never logged
            self._note("refused-scrub")
            return error_response(400, "validation", False, "the request could not be read")
        h = request_hash(match_key(request.method, full_path, headers, scrubbed))
        hit = await anyio.to_thread.run_sync(lambda: self._hit(h))
        if hit is not None:
            self._note("hit")
            return Response(
                content=hit.body.encode("utf-8"),
                status_code=hit.status,
                media_type=hit.content_type,
            )
        if test_id is not None:
            # A test prefix replays (as the dev proxy) but never goes live: the runner refuses
            # any prefix (re-review N9).
            self._note("refused-path")
            return error_response(400, "validation", False, "the hosted proxy refused this request")
        return await self._live(
            request.method, path, request.url.query, full_path, raw, body, headers
        )

    async def _live(
        self,
        method: str,
        path: str,
        query: str,
        full_path: str,
        raw: bytes,
        body: Any,
        headers: dict[str, str],
    ) -> Response:
        if path != PRICED_PATH or method != "POST":
            self._note("refused-path")
            return resting()
        refused = refused_shape(method, path, query, raw, body, headers)
        if refused is not None:
            self._note(refused)
            return error_response(400, "validation", False, "the hosted proxy refused this request")
        if not isinstance(body, dict):  # refused_shape checked it; for the type checker
            return resting()
        model, max_tokens = body.get("model"), body.get("max_tokens")
        if body.get("inference_geo") not in (None, "global"):
            self._note("refused-geo")
            return error_response(400, "validation", False, "inference_geo must be unset")
        if not isinstance(model, str) or not isinstance(max_tokens, int) or max_tokens <= 0:
            self._note("refused-body")
            return error_response(400, "validation", False, "model and max_tokens are required")
        try:
            price_for(model)
            worst = worst_case_usd(model, len(raw), max_tokens)
        except UnpricedModelError:
            self._note("refused-unpriced")
            return error_response(400, "validation", False, "this model is not priced")
        if not await anyio.to_thread.run_sync(self.live_now):
            self._note("resting")
            return resting()
        key = self.key()
        if key is None:
            self._note("resting-nokey")
            return resting()
        try:
            hold = await anyio.to_thread.run_sync(
                lambda: self.ledger.reserve(model=model, worst_case_usd=worst)
            )
        except (CapReached, LedgerUnavailable):
            self._note("resting-cap")
            return resting()
        return await self._send(method, full_path, raw, headers, key, hold)

    async def _settle(self, hold: Hold, usage: dict[str, Any] | None) -> float | None:
        try:
            return await anyio.to_thread.run_sync(lambda: self.ledger.settle(hold, usage))
        except LedgerUnavailable:
            # The ledger went away mid-call: the reservation line stands; stop live for good.
            self._latched_off = True
            return None

    async def _send(
        self,
        method: str,
        full_path: str,
        raw: bytes,
        headers: dict[str, str],
        key: str,
        hold: Hold,
    ) -> Response:
        out_headers = {k: headers[k] for k in FORWARD_HEADERS if k in headers}
        out_headers["accept-encoding"] = "identity"
        out_headers["x-api-key"] = key
        client = self._client_get()
        data = bytearray()
        try:
            upstream = client.build_request(
                method, self.upstream_url.rstrip("/") + full_path, headers=out_headers, content=raw
            )
            resp = await client.send(upstream, stream=True)
            try:
                async for piece in resp.aiter_bytes():
                    data.extend(piece)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise httpx.ReadError("response too large")
            finally:
                await resp.aclose()
        except Exception as error:  # noqa: BLE001 - any failure (L4), never a bare 500
            # Any failure may have been billed: the reservation is kept at its worst case.
            cost = await self._settle(hold, None)
            self._note("upstream-error", cost)
            return error_response(
                502, "transient", True, f"{UPSTREAM_FAILED}: {type(error).__name__}"
            )
        text = bytes(data).decode("utf-8", errors="replace")
        content_type = resp.headers.get("content-type", "application/json")
        is_sse = "text/event-stream" in content_type
        if leaks(text, key):
            self._latched_off = True
            # L1: the flag file keeps live off across a restart, until the key is rotated.
            flagged = await anyio.to_thread.run_sync(lambda: raise_flag(self.settings))
            cost = await self._settle(hold, None)
            self._note("blocked-key" if flagged else "blocked-key-noflag", cost)
            return error_response(502, "permission", False, BLOCKED)
        usage: dict[str, Any] | None = None
        if resp.status_code == 200:
            if is_sse:
                final, complete = parse_sse_usage(text)
                usage = final if complete else None
            else:
                try:
                    parsed = json.loads(text)
                    found = parsed.get("usage") if isinstance(parsed, dict) else None
                    usage = found if isinstance(found, dict) and found else None
                except json.JSONDecodeError:
                    usage = None
        cost = await self._settle(hold, usage)
        self._note("live", cost)
        return Response(content=bytes(data), status_code=resp.status_code, media_type=content_type)


def create_app(proxy: HostedProxy) -> Starlette:
    methods = ["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"]
    return Starlette(routes=[Route("/{path:path}", proxy.handle, methods=methods)])
