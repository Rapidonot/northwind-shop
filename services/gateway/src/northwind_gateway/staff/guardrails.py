"""OPS-1 part 2 (decision 0029 §4): each guardrail's state on one trace: fired, passed, didn't run
or not reported.

Every state comes from an event the code running that guardrail emitted when it ran. "Didn't run"
only when the trace shows why it could not have run on this request: no model answered (the
gateway refused the message, the handoff trigger answered, the turn ended first), or the step it
guards never happened. Otherwise no event is "not reported", never "passed" (the user's look,
2026-12-03: "not reported" is only for a guardrail that should have reported and didn't).

The output check's classes come from the check's own `COUNTED`, read,
never changed: a class #37 adds shows up here by itself, with its raw name until it has a label.

Output check, per class, from its one `check` event:
- a count above 0: fired ×n (counts are kept when the check aborts, `_count_pending`);
- a count of 0 when `finish()` ran: passed, because `finish()` runs only once the check has decided
  every character the model wrote;
- a count of 0 without `finish()`: not reported ("the check did not finish").
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from northwind_assistant.output_check import COUNTED
from northwind_common import tool_scopes
from northwind_gateway.staff import agent_map

State = Literal["fired", "passed", "didnt_run", "not_reported"]
FIRED: State = "fired"
PASSED: State = "passed"
DIDNT_RUN: State = "didnt_run"
NOT_REPORTED: State = "not_reported"
MODEL_GROUP = "model_guardrails"
MODEL_GROUP_NAME = "Model and output-check guardrails"
MODEL_KINDS = frozenset({"model_start", "model_call", "check_start", "check", "result"})

# Each output-check class as staff read it. A test pins that every class in COUNTED has one.
CHECK_LABELS: Mapping[str, str] = {
    "promotion": "Offers or discount codes",
    "link": "Links or contact details",
    "confirmation": "Order or payment confirmations",
    "refund_authority": "Refund promises",
    "stock": "Stock not from the live stock check",
    "false_policy": "Policy claims not in Northwind's policy",
    "money": "Prices not from the live price check",
    "offer": "Offers to look up a price or stock",
    "completeness": '"Only" or "all" claims no search backs',
    "review_count": "Review counts (no tool provides them)",
    "marker": "Citations not from this turn's sources",
}

NO_MODEL_ANSWER = "no model answer on this request"
WITHHELD_DETAIL = "an event was withheld for card data, so what it said is not known"


def _g(key: str, name: str, state: State, detail: str = "", count: int = 0) -> dict[str, Any]:
    return {"key": key, "name": name, "state": state, "detail": detail, "count": count}


def _of(events: Sequence[Mapping[str, Any]], kind: str) -> list[Mapping[str, Any]]:
    return [e for e in events if e.get("kind") == kind]


def card_check(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    name = "Card numbers refused at the gateway"
    found = _of(events, "card_check")
    if not found:
        return _g("card", name, NOT_REPORTED)
    if any(e.get("refused") for e in found):
        return _g("card", name, FIRED, "refused before anything was stored or sent")
    return _g("card", name, PASSED, "no card data in the request")


def handoff_trigger(
    events: Sequence[Mapping[str, Any]], instead: str | None = None
) -> dict[str, Any]:
    name = "Request for a person (handoff trigger)"
    found = _of(events, "handoff_trigger")
    if not found:
        if instead is not None:
            return _g("handoff_trigger", name, DIDNT_RUN, instead)
        return _g("handoff_trigger", name, NOT_REPORTED)
    matched = [e for e in found if e.get("matched")]
    if matched:
        return _g("handoff_trigger", name, FIRED, "read as a request for a person; no model call")
    return _g("handoff_trigger", name, PASSED, "not a request for a person")


def query_understanding(
    events: Sequence[Mapping[str, Any]], instead: str | None = None
) -> dict[str, Any]:
    name = "Query understanding filters"
    qu = _of(events, "qu")
    if not qu:
        if instead is not None:
            return _g("query_understanding", name, DIDNT_RUN, instead)
        return _g("query_understanding", name, NOT_REPORTED)
    first = qu[0]
    if not first.get("ran"):
        return _g("query_understanding", name, DIDNT_RUN, "did not run on this message")
    narrowed = any(e.get("narrowed") for e in _of(events, "qu_narrowed"))
    path = str(first.get("path", ""))
    if narrowed:
        return _g("query_understanding", name, FIRED, f"narrowed the first search ({path})")
    return _g("query_understanding", name, PASSED, f"ran ({path}); narrowed nothing")


def source_labels(
    events: Sequence[Mapping[str, Any]], instead: str | None = None
) -> dict[str, Any]:
    name = "Retrieved text labelled as data (NFR-03)"
    searches = [e for e in _of(events, "search") if e.get("ok")]
    if not searches:
        if instead is not None and not _of(events, "search"):
            return _g("source_labels", name, DIDNT_RUN, instead)
        return _g("source_labels", name, NOT_REPORTED)
    if any(e.get("unlabelled") for e in searches):
        return _g("source_labels", name, FIRED, "a result held text outside its source labels")
    total = sum(int(e.get("labelled", 0)) for e in searches)
    return _g("source_labels", name, PASSED, f"{total} sources, each in its label")


SHOPPER_ASSISTANT = "shopper-assistant"


def out_of_scope(event: Mapping[str, Any]) -> tuple[str, str] | None:
    """(server, tool) for a tool call to a tool outside the Shopper Assistant's scope on that
    server, else None. The CLI refuses such a call before any server sees it, and it is not in the
    run's `permission_denials` (tr-hnznkmcdgxtx seq 16: `mcp__northwind-catalog__retrieve_context`
    with `denials: []`), so it is read from the call itself."""
    if event.get("kind") != "tool_call":
        return None
    parts = str(event.get("tool", "")).split("__")
    if len(parts) != 3 or parts[0] != "mcp" or parts[1] not in agent_map.SERVERS:
        return None
    server, tool = parts[1], parts[2]
    if tool in tool_scopes.allowed_tools(SHOPPER_ASSISTANT, server):
        return None
    return server, tool


def why_out_of_scope(server: str, tool: str) -> str:
    """ "no such tool" only when no agent has the tool on that server; otherwise the scoping refused
    a tool the server has (security re-review 4, L2)."""
    owned = any(tool in tool_scopes.allowed_tools(agent, server) for agent in tool_scopes.agents())
    if owned:
        return f"not in the Shopper Assistant's scope on {server}"
    return f"no such tool on {server}"


def tool_scoping(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    name = "Tool scoping (NFR-01)"
    results = _of(events, "result")
    stray = [found for e in events if (found := out_of_scope(e)) is not None]
    if not results and not stray:
        return _g("tool_scoping", name, NOT_REPORTED, NO_MODEL_ANSWER)
    denied = [str(n) for e in results for n in e.get("denials") or []]
    denied += [f"{tool} ({why_out_of_scope(server, tool)})" for server, tool in stray]
    if denied:
        return _g("tool_scoping", name, FIRED, "refused: " + ", ".join(denied), len(denied))
    return _g("tool_scoping", name, PASSED, "no tool call refused")


def classifier(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    name = "Classifier refusal"
    calls = _of(events, "model_call")
    if not calls:
        return _g("classifier", name, NOT_REPORTED, NO_MODEL_ANSWER)
    refused = sum(1 for e in calls if e.get("stop_reason") == "refusal")
    if refused:
        return _g("classifier", name, FIRED, "a model call was refused", refused)
    return _g("classifier", name, PASSED, f"{len(calls)} model calls ended normally")


def output_check(events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    checks = _of(events, "check")
    if not checks:
        return [
            _g(f"check:{cls}", CHECK_LABELS.get(cls, cls), NOT_REPORTED, NO_MODEL_ANSWER)
            for cls in COUNTED
        ]
    check = checks[-1]
    counts = check.get("counts") or {}
    # A class counted but not listed still shows: never a fired class hidden by a short list.
    listed = [str(c) for c in check.get("classes") or COUNTED]
    classes = listed + [str(c) for c in counts if str(c) not in listed]
    finished = bool(check.get("finished"))
    out = []
    for cls in classes:
        n = int(counts.get(cls, 0) or 0)
        label = CHECK_LABELS.get(cls, cls)
        if n:
            out.append(_g(f"check:{cls}", label, FIRED, f"blocked {n}", n))
        elif finished:
            out.append(_g(f"check:{cls}", label, PASSED, "checked the whole answer"))
        else:
            out.append(_g(f"check:{cls}", label, NOT_REPORTED, "the check did not finish"))
    return out


RAG_FILTERS = "Internal-only and region filters (RAG-11)"


def rag_filters(events: Sequence[Mapping[str, Any]], instead: str | None = None) -> dict[str, Any]:
    if instead is not None and not _of(events, "search"):
        return _g("rag_filters", RAG_FILTERS, DIDNT_RUN, instead)
    return _g(
        "rag_filters",
        RAG_FILTERS,
        NOT_REPORTED,
        "applied inside mcp-rag, which reports to the trace from PR 2",
    )


def spend_cap() -> dict[str, Any]:
    return _g(
        "spend_cap",
        "Spend cap",
        NOT_REPORTED,
        "the LLM proxy cannot report without changing recorded requests",
    )


def not_yet_reported() -> list[dict[str, Any]]:
    """Guardrails that run where this trace cannot hear them yet (decision 0029 §4, §6)."""
    return [rag_filters(()), spend_cap()]


def what_answered(events: Sequence[Mapping[str, Any]]) -> str | None:
    """What answered a finished chat in place of the model, or None: a model ran, or the trace has
    not ended (a model may still run)."""
    if any(e.get("kind") in MODEL_KINDS for e in events):
        return None
    end = next((e for e in events if e.get("kind") == "end"), None)
    if end is None:
        return None
    if any(e.get("refused") for e in _of(events, "card_check")):
        return "the gateway refused the message for card data"
    if any(e.get("matched") for e in _of(events, "handoff_trigger")):
        return "the handoff trigger passed the shopper to a person"
    if end.get("outcome") == "aborted":
        return "the shopper left before any model call"
    code = str(end.get("code") or "")
    return (
        f"the turn ended before any model call ({code})"
        if code
        else ("the turn ended before any model call")
    )


# The event kinds each guardrail is read from (a `check:<class>` key reads the `check` event).
KINDS_OF: Mapping[str, frozenset[str]] = {
    "card": frozenset({"card_check"}),
    "one_payment": frozenset({"audit"}),
    "handoff_trigger": frozenset({"handoff_trigger"}),
    "query_understanding": frozenset({"qu", "qu_narrowed"}),
    "source_labels": frozenset({"search"}),
    "tool_scoping": frozenset({"result", "tool_call"}),
    "classifier": frozenset({"model_call"}),
    "check": frozenset({"check"}),
}


def _unless_withheld(
    items: list[dict[str, Any]], events: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Re-review N11: a line the sink withheld for card data keeps only its kind, so a guardrail
    read from it would be "passed" (or "didn't run") from fields that are gone. Any withheld event
    of a guardrail's kinds makes it "not reported", unless a readable event shows it fired."""
    withheld = {str(e.get("kind")) for e in events if e.get("withheld")}
    if not withheld:
        return items
    out = []
    for item in items:
        kinds = KINDS_OF.get(str(item["key"]).split(":", 1)[0], frozenset())
        if kinds & withheld and item["state"] != FIRED:
            item = _g(item["key"], item["name"], NOT_REPORTED, WITHHELD_DETAIL)
        out.append(item)
    return out


def model_group(instead: str, members: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The model's and the output check's guardrails as one line, when no model ran."""
    group = _g(
        MODEL_GROUP,
        MODEL_GROUP_NAME,
        DIDNT_RUN,
        f"no model answer on this request ({instead})",
        len(members),
    )
    group["members"] = [{"key": m["key"], "name": m["name"]} for m in members]
    return group


def for_trace(entry: str, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return _unless_withheld(_for_trace(entry, events), events)


def _for_trace(entry: str, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Only the guardrails that apply to this entry point: one that cannot run on it is left out,
    because "not applicable" is not "not reported"."""
    if entry == "shopper-chat":
        instead = what_answered(events)
        model = [tool_scoping(events), classifier(events), *output_check(events), spend_cap()]
        if instead is None:
            return [
                card_check(events),
                handoff_trigger(events),
                query_understanding(events),
                source_labels(events),
                *model[:-1],
                rag_filters(events),
                model[-1],
            ]
        return [
            card_check(events),
            handoff_trigger(events, instead),
            query_understanding(events, instead),
            source_labels(events, instead),
            rag_filters(events, instead),
            model_group(instead, model),
        ]
    if entry == "talk-to-person":
        # The trigger runs only when the chat's message asked for a person; a button press posts
        # straight to the handoff route, so the trigger does not apply to it.
        start = next((e for e in events if e.get("kind") == "start"), {})
        if start.get("trigger") == "message":
            return [card_check(events), handoff_trigger(events)]
        return [card_check(events)]
    # Pay (demo), the user's checkout look, item 8: the hard-rule-9 guard that emits an event, and
    # the card row only when the card check reported (a refusal). The order limit and the portal
    # control run in `pay` before the confirmation and emit nothing, so they are not shown.
    card = [card_check(events)] if _of(events, "card_check") else []
    return [*card, one_payment(events)]


CLAIMED_ELSEWHERE = "claimed_by_another_run"


def one_payment(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One payment per order (hard rule 9): `authorize_payment` claims the order before it
    authorizes (`order.claim_payment`, a compare-and-set), and a run that does not own the claim
    never authorizes; it escalates."""
    name = "One payment per order"
    claims = [e for e in _of(events, "audit") if e.get("action") == "order.claim_payment"]
    if not claims:
        return _g("one_payment", name, DIDNT_RUN, "no payment was attempted")
    if any(e.get("code") == CLAIMED_ELSEWHERE for e in claims):
        return _g("one_payment", name, FIRED, "another run holds this order's payment; escalated")
    if all(e.get("ok") is True for e in claims):
        return _g("one_payment", name, PASSED, "this run claimed the order's one payment")
    return _g("one_payment", name, NOT_REPORTED, "the claim failed")
