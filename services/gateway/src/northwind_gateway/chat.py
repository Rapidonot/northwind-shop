"""POST /api/chat: one shopper message, answered over SSE (SA-02).

Nothing a shopper sends comes back, reaches a log or stays on disk here (`agent_options` turns the
CLI's transcripts off). FastAPI's default 422 repeats each bad field's `input`, so a rejected body
could echo a card number: both handlers here return fixed text. Card data is refused in a
dependency, before the response starts and before any model call (hard rule 1). `error` events hold
one code from a closed set, never exception or upstream text.

Events: `token` {text}, then `citations` {source_ids, sources} and `done` {}, or `error` {code}.
`reset` {} means a model attempt was cut off and retried, so the text so far must be dropped.
`handoff` {}, then `done` {} (row #23, SA-06): the deterministic trigger read the message as an
explicit request for a person, after the card check, so no search and no model call were made. It
is only a signal: the portal then opens the handoff with its own JSON request to /api/handoff,
and this module never reaches the handoff desk (security re-review N8, pinned).

Row #36 PR 2, item 11 (SA-05 partial): the conversation's last exchanges are kept here
(`conversation`), never sent by the browser, and the next turn gets them as data. A turn is kept
only when it ended with `done`: the shopper's message and the answer as the check left it on
screen. `fresh` drops the conversation's turns first, and does nothing else.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, field_validator

from northwind_assistant.caller import Caller
from northwind_assistant.catalog_client import CatalogEndpoint
from northwind_assistant.orders_client import OrdersEndpoint, PolicyEndpoint
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.source_cards import SourceCard
from northwind_assistant.turn import Citations, Reset, TextDelta, TurnError, stream_answer
from northwind_assistant.understand import Understander
from northwind_common.cards import contains_card_data
from northwind_common.llm import AgentRuntime, agent_runtime
from northwind_common.localenv import mcp_catalog_url, mcp_rag_url
from northwind_common.mcp_token import signing_key
from northwind_common.order_tool import mcp_orders_url
from northwind_common.policy_tool import mcp_policy_url
from northwind_gateway import live_trace
from northwind_gateway.conversation import (
    ConversationKey,
    ConversationStore,
    Role,
    conversation_store,
)
from northwind_gateway.handoff_trigger import asks_for_person
from northwind_gateway.hosted import TOO_LONG, max_message_chars
from northwind_gateway.settings import shopper_caller

log = logging.getLogger(__name__)

MAX_MESSAGE_CHARS = 2000
INVALID_MESSAGE = "That message could not be accepted."
CARD_MESSAGE = "Please don't share card details in chat. Your message was not sent."

router = APIRouter()


class ChatRequest(BaseModel):
    """Only the message, and `fresh` (row #36 PR 2): audience and region are bound on the server,
    and the conversation's earlier turns are the server's own."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    # The portal's screen holds no earlier turn: forget the conversation's turns before this one.
    fresh: bool = Field(default=False, strict=True)

    @field_validator("message")
    @classmethod
    def _has_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank")  # the handler answers with fixed text, not this
        return value


class CardNumberRefused(Exception):
    """Holds no text on purpose."""


class MessageTooLong(Exception):  # noqa: N818 - a refusal
    """H-1: over the hosted cap (the user's pick P5). Holds the cap only, never the message."""

    def __init__(self, cap: int) -> None:
        super().__init__()
        self.cap = cap


def _refusal(message: str) -> JSONResponse:
    body = {
        "isError": True,
        "errorCategory": "validation",
        "isRetryable": False,
        "message": message,
    }
    return JSONResponse(status_code=422, content=body)


def invalid_request(_request: Request, _error: Exception) -> JSONResponse:
    return _refusal(INVALID_MESSAGE)


def too_long(_request: Request, error: Exception) -> JSONResponse:
    cap = error.cap if isinstance(error, MessageTooLong) else MAX_MESSAGE_CHARS
    return _refusal(TOO_LONG.format(n=cap))


def card_refused(request: Request, _error: Exception) -> JSONResponse:
    live_trace.refused(request.url.path)  # OPS-1 part 2: only that it was refused, no text
    return _refusal(CARD_MESSAGE)


def checked_message(body: ChatRequest) -> str:
    if contains_card_data(body.message):
        raise CardNumberRefused
    cap = max_message_chars()  # H-1: None unless HOSTED=1
    if cap is not None and len(body.message) > cap:
        raise MessageTooLong(cap)
    return body.message


def fresh_request(body: ChatRequest) -> bool:
    return body.fresh


def _conversation(caller: Caller) -> ConversationKey | None:
    """No session, no memory: a request with no cookie keeps nothing."""
    if caller.session is None:
        return None
    return (caller.session, caller.shopper_id, caller.region)


def conversation_turn(
    message: Annotated[str, Depends(checked_message)],
    caller: Annotated[Caller, Depends(shopper_caller)],
    fresh: Annotated[bool, Depends(fresh_request)],
    store: Annotated[ConversationStore, Depends(conversation_store)],
) -> tuple[ConversationKey | None, tuple[tuple[Role, str], ...]]:
    """This turn's conversation and its earlier turns, before the response starts: `fresh` drops it
    first; a message that completes a card number with the kept ones is refused as card data, and
    the conversation is forgotten (security-reviewer M2, hard rule 1). The turns checked are the
    turns the model is given (the scoped re-review R2)."""
    key = _conversation(caller)
    if key is None:
        return None, ()
    if fresh:
        store.drop(key)
    earlier = store.checked_earlier(key, message)
    if earlier is None:
        raise CardNumberRefused
    return key, earlier


@dataclass(frozen=True)
class ChatServices:
    rag: RagEndpoint
    runtime: AgentRuntime
    # Row #12 (RAG-09): live price and stock. `chat_services` always sets it (a test pins that);
    # `None` only in gateway tests that predate #12 and never reach a model.
    catalog: CatalogEndpoint | None = None
    # Row #11 (RAG-04): query understanding for the first search. `chat_services` always sets it;
    # `None` only in gateway tests that predate #11.
    understand: Understander | None = None
    # Row #27 (CHK-06): the signed-in shopper's orders. `chat_services` always sets it; a turn uses
    # it only when the caller is signed in (`OrdersEndpoint.mint`).
    orders: OrdersEndpoint | None = None
    # PR 2 (CHK-07): return eligibility, likewise, and only beside `orders`.
    policy: PolicyEndpoint | None = None


@lru_cache(maxsize=1)
def chat_services() -> ChatServices:
    """Once per process: each `agent_runtime()` makes a temp directory, and it fixes the proxy URL
    when called, so this stays lazy. Searches go to mcp-rag (CC-10), which holds the index and the
    embedding model; live price and stock to mcp-catalog (row #12). The token key comes only from
    the environment (hard rule 4)."""
    key = signing_key()
    return ChatServices(
        RagEndpoint(mcp_rag_url(), key),
        agent_runtime(),
        CatalogEndpoint(mcp_catalog_url(), key),
        Understander(),  # deadline and cache only when LLM_MODE=live (decision 0022)
        orders=OrdersEndpoint(mcp_orders_url(), key),
        policy=PolicyEndpoint(mcp_policy_url(), key),
    )


_PRODUCT_CARD_TYPES = frozenset({"product", "variant"})
_CARD_PRODUCT = re.compile(r"P\d{4}(?=$|-)", re.ASCII)


def _card(card: SourceCard, photos: frozenset[str]) -> dict[str, str | bool]:
    """A source card as the portal reads it (row #17, SA-02): empty fields are left out. Row #36,
    item 2: a product or variant card says whether its product has a photo, from the same
    `shop.photo_ids()` the grid's tiles read; no other card gets the field."""
    fields: dict[str, str | bool | None] = {
        "id": card.source_id,
        "type": card.source_type,
        "title": card.title,
        "brand": card.brand,
        "department": card.department,
    }
    if card.source_type in _PRODUCT_CARD_TYPES:
        product = _CARD_PRODUCT.match(card.source_id)
        fields["photo"] = product is not None and product.group() in photos
    return {key: value for key, value in fields.items() if value is not None}


def _event(event: Any) -> ServerSentEvent:
    if isinstance(event, TextDelta):
        return ServerSentEvent(event="token", data={"text": event.text})
    if isinstance(event, Reset):
        return ServerSentEvent(event="reset", data={})
    if isinstance(event, Citations):
        # Imported here: `shop` imports this module. Read once per event, as a shop page does.
        from northwind_gateway.shop import photo_ids

        photos = (
            photo_ids()
            if any(c.source_type in _PRODUCT_CARD_TYPES for c in event.sources)
            else frozenset()
        )
        return ServerSentEvent(
            event="citations",
            data={
                "source_ids": list(event.source_ids),
                "sources": [_card(c, photos) for c in event.sources],
            },
        )
    return ServerSentEvent(event="error", data={"code": event.code})


@router.post("/api/chat", response_class=EventSourceResponse)
async def chat(
    message: Annotated[str, Depends(checked_message)],
    caller: Annotated[Caller, Depends(shopper_caller)],  # row #16: with the session
    services: Annotated[ChatServices, Depends(chat_services)],
    turn: Annotated[
        tuple[ConversationKey | None, tuple[tuple[Role, str], ...]], Depends(conversation_turn)
    ],
    store: Annotated[ConversationStore, Depends(conversation_store)],
) -> AsyncIterable[ServerSentEvent]:
    """OPS-1 part 2: each turn is one trace for the demo console (`live_trace`, decision 0029),
    labelled by what the turn's own proxy says it serves (the user's live look, item 1)."""
    served = await live_trace.served(services.runtime)
    with live_trace.chat(caller, served):
        async for event in _chat(message, caller, services, turn, store):
            yield event


async def _chat(
    message: str,
    caller: Caller,
    services: ChatServices,
    turn: tuple[ConversationKey | None, tuple[tuple[Role, str], ...]],
    store: ConversationStore,
) -> AsyncIterable[ServerSentEvent]:
    key, earlier = turn
    live_trace.asked(message)
    matched = asks_for_person(message)
    live_trace.person(matched)
    if matched:
        # Row #23 (SA-06): honored at once, before any search or model call.
        yield ServerSentEvent(event="handoff", data={})
        yield ServerSentEvent(event="done", data={})
        return
    failed = False
    shown: list[str] = []  # what the shopper is left seeing: the checked text since the last reset
    try:
        async for event in stream_answer(
            message,
            caller,
            services.rag,
            services.runtime,
            services.catalog,
            services.understand,
            orders=services.orders,
            policy=services.policy,
            earlier=earlier,
        ):
            failed = failed or isinstance(event, TurnError)
            live_trace.streamed(event)
            if isinstance(event, TextDelta):
                shown.append(event.text)
            elif isinstance(event, Reset):
                shown.clear()
            yield _event(event)
    except Exception as error:  # noqa: BLE001 - its text must not reach the shopper
        log.error("chat failed: %s", type(error).__name__)
        failed = True
        yield ServerSentEvent(event="error", data={"code": "internal"})
    live_trace.answered("".join(shown), failed)
    if not failed:
        if key is not None:
            store.add(key, message, "".join(shown))
        yield ServerSentEvent(event="done", data={})
