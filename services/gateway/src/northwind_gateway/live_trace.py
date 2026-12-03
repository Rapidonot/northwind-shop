"""OPS-1 part 2 (decision 0029): the gateway's entry points start and end the console's traces.

Chat, Talk to a person and Pay (demo) each start one trace per request (`northwind_common.trace`),
written to the demo store only with DEMO_STAFF_DASHBOARD on. Off, every function here does nothing.
The shopper's message and the answer as shown are kept on the chat's trace (decision 0029 §8):
only after the card check, and only when the console is on, which is exactly when the chat input
shows the public-demo notice (`capture_on`, the one switch for both). A message refused for card
data keeps only that it was refused.

Nothing here is read by anything a model is sent; the trace lives beside the request.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx2

from northwind_assistant.caller import Caller
from northwind_assistant.turn import TextDelta, TurnError
from northwind_common import trace
from northwind_common.llm import AgentRuntime, proxy_url
from northwind_common.trace import Trace, TraceSink, tracing
from northwind_gateway.demo_store import demo_store

SHOPPER_CHAT = "shopper-chat"
TALK_TO_PERSON = "talk-to-person"
PAY_DEMO = "pay-demo"
HANDOFF_TRIGGER = "handoff-trigger"
MATCHED_LABEL = "Matched before any model call"
# The paths whose card refusal is that entry point's (the app's one CardNumberRefused handler).
ENTRY_OF_PATH = {
    "/api/chat": SHOPPER_CHAT,
    "/api/handoff": TALK_TO_PERSON,
    "/api/checkout/pay": PAY_DEMO,
}


# How a trace's model calls were served (the user's live look, item 1): the proxy's own answer at
# the trace's start, never this process's LLM_MODE. `northwind_llm_replay.proxy.MODE_PATH`, pinned
# equal by a test; the gateway does not import the proxy.
MODE_PATH = "/_northwind/mode"
LIVE = "live"
REPLAY = "replay"
UNKNOWN = "unknown"
MODE_SECONDS = 0.5

log = logging.getLogger(__name__)


def _base_url(where: AgentRuntime | str | None) -> str:
    if isinstance(where, str):
        return where
    child = getattr(where, "env", None)
    url = child.get("ANTHROPIC_BASE_URL") if isinstance(child, dict) else None
    return url if isinstance(url, str) and url else proxy_url()


async def served(where: AgentRuntime | str | None = None) -> str | None:
    """Asks the proxy this trace's calls go to (a runtime's base URL, or a URL; default this
    worktree's) how it serves calls: live or replay. Anything else is unknown, never replay: no
    answer, an error, record mode (it replays what it has and spends on the rest) or a scripted
    canned model. None: the console is off, so nothing is asked or read. Read-only on the proxy's
    side: no credential is sent, and it spends, logs and records nothing."""
    if sink() is None:
        return None
    try:
        url = _base_url(where).rstrip("/") + MODE_PATH
        async with httpx2.AsyncClient(timeout=MODE_SECONDS, trust_env=False) as client:
            reply = await client.get(url)
        body = reply.json() if reply.status_code == 200 else None
        # The whole answer is the mode; anything beside it is not the proxy's answer (test-writer).
        mode = body.get("mode") if isinstance(body, dict) and body.keys() == {"mode"} else None
    except Exception as error:  # noqa: BLE001 - an unanswered question is "unknown", never a failure
        log.info("proxy mode not known: %s", type(error).__name__)
        return UNKNOWN
    return mode if mode in (LIVE, REPLAY) else UNKNOWN


def _served(value: str | None) -> dict[str, str]:
    return {} if value is None else {"served": value}


def sink() -> TraceSink | None:
    store = demo_store()
    return None if store is None else store.traces


def capture_on() -> bool:
    """Chat text is kept, and the notice shown, exactly when this is true."""
    return demo_store() is not None


def _who(caller: Caller | None) -> dict[str, Any]:
    if caller is None:
        return {}
    return {"region": caller.region, "signed_in": caller.shopper_id is not None}


@contextmanager
def chat(caller: Caller, served: str | None = None) -> Iterator[Trace | None]:
    """One chat turn's trace. A turn the client left before its end is ended as `aborted`."""
    with tracing(SHOPPER_CHAT, sink(), **_who(caller), **_served(served)) as current:
        try:
            yield current
        finally:
            if current is not None:
                current.end("aborted")


def asked(message: str) -> None:
    """The message passed the card check (it reached the route), and its text, for the console."""
    trace.emit("card_check", refused=False)
    trace.emit("message", text=message)


def person(matched: bool) -> None:
    """The deterministic handoff trigger's reading (SA-06), before any search or model call."""
    trace.emit(
        "handoff_trigger",
        node=HANDOFF_TRIGGER if matched else None,
        label=MATCHED_LABEL if matched else None,
        matched=matched,
    )
    if matched:
        _end("handoff")


def streamed(event: Any) -> None:
    """The first word the shopper sees, for time to first word; a turn error's code."""
    current = trace.current()
    if current is None:
        return
    if isinstance(event, TextDelta) and event.text and not current.notes.get("first_word"):
        current.notes["first_word"] = True
        current.emit("first_word")
    elif isinstance(event, TurnError):
        current.notes["error"] = event.code


def answered(shown: str, failed: bool) -> None:
    current = trace.current()
    if current is None:
        return
    current.emit("answer_text", text=shown)
    code = current.notes.get("error")
    current.end("error" if failed else "ok", **({"code": code} if code else {}))


def refused(path: str) -> None:
    """A request refused for card data: its own short trace, with no text at all (hard rule 1)."""
    entry = ENTRY_OF_PATH.get(path)
    if entry is None:
        return
    with tracing(entry, sink()) as current:
        if current is not None:
            current.emit("card_check", refused=True)
            current.end("refused")


@contextmanager
def handoff(
    trigger: str, caller: Caller | None, served: str | None = None
) -> Iterator[Trace | None]:
    """Talk to a person: the desk's steps follow on this trace (the build task copies it) and its
    case-queue step ends it (`northwind_backend.handoff`)."""
    with tracing(
        TALK_TO_PERSON, sink(), trigger=trigger, **_who(caller), **_served(served)
    ) as current:
        if current is not None:
            current.emit("card_check", refused=False)
            if trigger == "message":
                # The chat's deterministic trigger (SA-06) matched in the chat request, before any
                # model call, and the portal posted here. The button never runs the trigger, so a
                # button press has no trigger event (the user's look, round 3).
                current.emit("handoff_trigger", matched=True, via="message")
        try:
            yield current
        except BaseException:
            _end("error")
            raise


def handoff_unbuilt(reference: str | None) -> None:
    """The desk built nothing, so its case step will not end this trace: a repeat (the shopper's
    first handoff is still open) or a refusal. Ended here, never left running (test-writer)."""
    current = trace.current()
    if current is None:
        return
    if reference is None:
        current.end("error")
        return
    current.emit(
        "step", node="handoff-desk", label=f"Handoff {reference} already open", ref=reference
    )
    current.end("escalated", refs=[reference])


@contextmanager
def pay(caller: Caller | None) -> Iterator[Trace | None]:
    """Pay (demo): the checkout's audited steps follow on this trace; the route ends it."""
    with tracing(PAY_DEMO, sink(), **_who(caller)) as current:
        try:
            yield current
        finally:
            if current is not None:
                current.end("aborted")


def paid(response: Any) -> None:
    """Pay's outcome, from the response the shopper already has. Runs after the payment, so it
    never raises: a body it cannot read is recorded as an unknown outcome (decision 0029 §3)."""
    current = trace.current()
    if current is None:
        return
    status = int(getattr(response, "status_code", 0) or 0)
    try:
        content = json.loads(bytes(response.body))
    except Exception:  # noqa: BLE001 - the shopper's response is never failed by the trace
        content = None
    body = content if isinstance(content, dict) else {}
    order = body.get("order_id")
    outcome = "ok" if status == 200 else ("escalated" if body.get("code") == "on_hold" else "error")
    refs = [order] if isinstance(order, str) else []
    current.end(outcome, status=status, code=str(body.get("code") or ""), refs=refs)


def _end(outcome: str) -> None:
    current = trace.current()
    if current is not None:
        current.end(outcome)
