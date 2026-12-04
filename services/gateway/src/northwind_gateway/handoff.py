"""POST /api/handoff: the shopper asks for a person (row #23, SA-06; NFR-08; decision 0025).

The portal calls this from its "Talk to a person" button, or after `/api/chat` answered a message
the deterministic trigger read as a request for a person (`handoff_trigger`). Either way no model
decides it, and the Shopper Assistant has no tool that reaches here (hard rule 8).

- The body is the shopper's own transcript as the portal showed it: at most 10 turns of at most
  2,000 characters, untrusted. Card data in any turn, or across turns, is refused with chat's fixed
  422 before anything is stored or reaches the Care agent (hard rule 1).
- Who is asking comes from the server only: the session the middleware signed, the demo sign-in,
  the region (`shopper_caller`). An anonymous session is named by `session_ref`, an HMAC of its ID
  under a key derived for this purpose, never the ID itself. Without a session it fails closed.
- The cart is read live as `shopper-portal` (row #16's `CartReader`) and becomes the case's amounts
  when there is no order (hard rule 2). A failed read is no amounts, never a guess.
- The answer is 202 with the handoff's reference and a fixed notice, at once: the Care agent builds
  the case after, in the desk (`northwind_backend.handoff`). The same session or shopper asking
  again gets the same reference (hard rule 9). Failures are the structured envelope with fixed
  text (hard rule 10); nothing from a request or an upstream error reaches a log or a response.

The desk runs in this process, on BE-07's fakes: a lab simplification (decision 0025).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from northwind_assistant.caller import Caller
from northwind_assistant.catalog_client import CartReader
from northwind_backend.agents.care import CarePorts, Turn
from northwind_backend.audit import AuditContext, AuditSink
from northwind_backend.errors import Ok
from northwind_backend.fakes.cases import CaseQueueFake, CaseState
from northwind_backend.fakes.handoffs import HandoffQueueFake, HandoffState, JournalledHandoffQueue
from northwind_backend.fakes.orders import DATA, OrderState, OrderStoreFake
from northwind_backend.handoff import (
    MAX_HANDOFF_TURNS,
    CartSnapshot,
    HandoffDesk,
    HandoffRequest,
    Identity,
)
from northwind_common.cards import contains_card_data
from northwind_common.llm import agent_runtime
from northwind_common.localenv import mcp_catalog_url
from northwind_common.mcp_token import TokenKeyError, signing_key
from northwind_gateway import live_trace
from northwind_gateway.chat import INVALID_MESSAGE, CardNumberRefused, MessageTooLong
from northwind_gateway.demo_store import audit_sink, demo_store
from northwind_gateway.hosted import max_message_chars
from northwind_gateway.session import HANDOFF_PATH, hosted_on, session_key
from northwind_gateway.settings import shopper_caller

log = logging.getLogger(__name__)

MAX_TURN_CHARS = 2000
# H-1: hosted, a handoff's turns together (a few questions and their answers; 20,000 otherwise).
MAX_HOSTED_TRANSCRIPT_CHARS = 8000
HANDOFF_LABEL = b"northwind-handoff-v1"
NOTICE = (
    "You asked for a person. Someone from Northwind's care team will take over this chat. Until "
    "they reply, you're still chatting with an AI assistant."
)
# Row #36, item 27: a second request in the same session gets the first reference back from the
# desk; the shopper is told it is already with the team, not that a new one has opened.
ALREADY_NOTICE = (
    "Your request is already with Northwind's care team. Until they reply, you're still chatting "
    "with an AI assistant."
)
UNAVAILABLE = "A person can't be reached from here right now. Please try again."
NO_STORE = {"Cache-Control": "no-store"}
_LETTERS = "abcdefghijklmnop"

router = APIRouter()


class TurnIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["shopper", "assistant"]
    text: str = Field(max_length=MAX_TURN_CHARS)


class HandoffBody(BaseModel):
    """`trigger` is what the portal reports (the button or a matched message): a label for staff,
    never a permission."""

    model_config = ConfigDict(extra="forbid")

    turns: list[TurnIn] = Field(default_factory=list, max_length=MAX_HANDOFF_TURNS)
    trigger: Literal["button", "message"] = "button"


def checked_body(body: HandoffBody) -> HandoffBody:
    texts = [turn.text for turn in body.turns]
    if any(contains_card_data(text) for text in texts) or contains_card_data(" ".join(texts)):
        raise CardNumberRefused
    # H-1 (security review M2): hosted, a shopper turn is no longer than a hosted chat message,
    # the only way it could have been sent. After the card check, as in chat.
    cap = max_message_chars()
    if cap is not None and any(t.role == "shopper" and len(t.text) > cap for t in body.turns):
        raise MessageTooLong(cap)
    # The role is the client's word, so the whole hosted transcript is bounded too (re-review N1).
    if cap is not None and sum(len(t.text) for t in body.turns) > MAX_HOSTED_TRANSCRIPT_CHARS:
        raise MessageTooLong(MAX_HOSTED_TRANSCRIPT_CHARS)
    return body


def session_ref(token_key: bytes, session: str) -> str:
    """32 letters a-p: an HMAC of the session ID under a key derived for handoffs. It names the
    session to staff without being the cookie's value, and it has no digits, so no card check can
    mistake it for card data."""
    key = hmac.new(session_key(token_key), HANDOFF_LABEL, hashlib.sha256).digest()
    digest = hmac.new(key, session.encode("ascii"), hashlib.sha256).digest()[:16]
    return "".join(_LETTERS[b >> 4] + _LETTERS[b & 15] for b in digest)


@dataclass(frozen=True)
class HandoffStores:
    """OPS-1: the stores of the desk `handoff_desk` built, kept so the read-only demo staff console
    can read them. Nothing here writes."""

    handoffs: HandoffState
    cases: CaseState
    audit: AuditSink


_stores: HandoffStores | None = None
_queue: HandoffQueueFake | None = None
_stores_lock = threading.Lock()


def _open_stores() -> tuple[HandoffStores, HandoffQueueFake]:
    """The desk's stores and queue, once. OPS-1 part 2 (decision 0029 §3): with the console on and
    a demo store, the queue is the journalled one and the audit the durable log, so handoffs and
    their activity outlive a restart; otherwise both stay in memory, as before."""
    global _stores, _queue
    with _stores_lock:
        if _stores is None or _queue is None:
            store = demo_store()
            state = HandoffState()
            _queue = HandoffQueueFake(state=state)
            if store is not None:
                try:
                    _queue = JournalledHandoffQueue(state=state, path=store.handoffs)
                except Exception as error:  # noqa: BLE001 - never a 500 for a damaged journal (L2)
                    log.error("handoff journal refused: %s", type(error).__name__)
                    state = HandoffState()
                    _queue = HandoffQueueFake(state=state)
            _stores = HandoffStores(handoffs=state, cases=CaseState(), audit=audit_sink())
        return _stores, _queue


def handoff_stores() -> HandoffStores | None:
    """The stores of this process's desk, or None before its first handoff built it (no handoffs
    yet: a valid empty answer, not an error). With a demo store (part 2) they are opened at the
    console's first read, so a restart's history shows before the first new handoff."""
    if _stores is None and demo_store() is not None:
        _open_stores()
    return _stores


@lru_cache(maxsize=1)
def handoff_desk() -> HandoffDesk:
    """Once per process, on BE-07's fakes (decision 0025): the order store seeded read-only from
    `data/backend`, an in-memory case queue and handoff queue, and an in-memory audit. Each Care run
    shares one agent runtime, through the LLM proxy. OPS-1: the stores are registered for the
    demo staff console."""
    stores, queue = _open_stores()
    care = CarePorts(
        orders=OrderStoreFake(state=OrderState.from_data(DATA)),
        cases=CaseQueueFake(state=stores.cases),
    )
    audit = AuditContext(stores.audit, correlation_id="gateway", actor="shopper-portal")
    # One runtime for the desk, as `chat_services` has one: each `agent_runtime()` makes a temp
    # directory (security review M1). The desk caps open handoffs and concurrent Care runs.
    runtime = agent_runtime()
    desk = HandoffDesk(queue=queue, care=care, audit=audit, runtime=lambda: runtime)
    desk.remember(stores.handoffs.opened)  # part 2: references from before this process started
    return desk


def cart_reader() -> CartReader | None:
    try:
        return CartReader(mcp_catalog_url(), signing_key())
    except TokenKeyError:
        return None


def _envelope(status: int, category: str, retryable: bool, message: str) -> JSONResponse:
    body = {
        "isError": True,
        "errorCategory": category,
        "isRetryable": retryable,
        "message": message,
    }
    return JSONResponse(status_code=status, content=body, headers=NO_STORE)


async def _cart(reader: CartReader | None, caller: Caller) -> CartSnapshot | None:
    if reader is None:
        return None
    try:
        return CartSnapshot.from_view(await reader.read(caller))
    except Exception as error:  # noqa: BLE001 - no amounts, never a failed handoff
        log.error("handoff cart read failed: %s", type(error).__name__)
        return None


def _json_request(request: Request) -> bool:
    """Only `application/json`: a cross-site page can send a form or text body without a preflight,
    never a JSON one (security review M1)."""
    kind = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    return kind == "application/json"


@router.post(HANDOFF_PATH)
async def handoff(
    raw: Request,
    body: Annotated[HandoffBody, Depends(checked_body)],
    caller: Annotated[Caller, Depends(shopper_caller)],
    desk: Annotated[HandoffDesk, Depends(handoff_desk)],
    reader: Annotated[CartReader | None, Depends(cart_reader)],
) -> JSONResponse:
    if not _json_request(raw):
        return _envelope(422, "validation", False, INVALID_MESSAGE)
    if caller.session is None:
        return _envelope(503, "transient", True, UNAVAILABLE)
    try:
        key = signing_key()
    except TokenKeyError:
        log.error("handoff failed: no key")
        return _envelope(503, "transient", True, UNAVAILABLE)
    try:
        # Inside a try (security review L6). The identity is the server's own, so a malformed one
        # is the fixed 503, never a 422 that would blame the shopper's turns (re-review N3).
        # H-1 (security review L3): hosted, every visitor signs in as the same demo shopper, so a
        # handoff is the session's own; otherwise one visitor's case would answer all the others.
        identity = (
            Identity("shopper", caller.shopper_id, caller.region)
            if caller.shopper_id is not None and not hosted_on()
            else Identity("session", session_ref(key, caller.session), caller.region)
        )
    except ValueError:
        log.error("handoff failed: identity")
        return _envelope(503, "transient", True, UNAVAILABLE)
    # A known identity gets its first reference back, so no cart read (security re-review N2).
    repeat = desk.known(identity)
    cart = None if repeat else await _cart(reader, caller)
    try:
        request = HandoffRequest(
            identity, body.trigger, tuple(Turn(turn.role, turn.text) for turn in body.turns), cart
        )
    except ValueError:
        return _envelope(422, "validation", False, INVALID_MESSAGE)
    try:
        # OPS-1 part 2: the desk's steps follow; the Care run's calls go through the dev proxy.
        served = None if repeat else await live_trace.served()
        with live_trace.handoff(body.trigger, caller, served):
            opened = await desk.request(request)
            if repeat or not isinstance(opened, Ok):
                live_trace.handoff_unbuilt(
                    opened.value.reference if isinstance(opened, Ok) else None
                )
    except Exception as error:  # noqa: BLE001 - its text must not reach the shopper
        log.error("handoff failed: %s", type(error).__name__)
        return _envelope(503, "transient", True, UNAVAILABLE)
    if not isinstance(opened, Ok):
        log.error("handoff refused: %s", opened.code)
        return _envelope(503, "transient", True, UNAVAILABLE)
    content: dict[str, Any] = {
        "status": "queued",
        "reference": opened.value.reference,
        "notice": ALREADY_NOTICE if repeat else NOTICE,
        "repeat": repeat,  # row #36, item 27
    }
    return JSONResponse(status_code=202, content=content, headers=NO_STORE)
