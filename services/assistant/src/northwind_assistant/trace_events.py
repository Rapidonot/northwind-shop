"""OPS-1 part 2 (decision 0029): the Shopper Assistant's trace events, for the demo staff console.

Facts only, emitted as they happen; the gateway works out each guardrail's state from them
(`northwind_gateway.staff.guardrails`). Nothing here returns anything to the turn or touches
what the model is sent: each function only emits on the current trace, and with no trace started
does nothing (`northwind_common.trace`). `turn.py` calls these in one line each, so its own code
stays as it was (the user's coordination note with row #37, 2026-12-03).

The output check is read, never changed: `COUNTED` and the check's `counts` are what it already
exposes, so `assistant_id` stays the same (decision 0029 §2).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from northwind_assistant.output_check import COUNTED
from northwind_common import trace
from northwind_common.cards import contains_card_data
from northwind_common.rag_tool import ALLOWED_TOOL as RAG_TOOL
from northwind_common.rag_tool import NO_SOURCES

ASSISTANT = "shopper-assistant"
QUERY_UNDERSTANDING = "query-understanding"
OUTPUT_CHECK = "output-check"
ANSWER = "answer"
# A tool argument's key as the schemas name them: letters and underscores only. Any other key is
# the model's own text and is not kept (hard rule 1).
PLAIN_KEY = re.compile(r"[A-Za-z_]{1,64}")
KEY_WITHHELD = "[key withheld]"

# mcp-rag's rendering, as `tools._SOURCE_BLOCK` reads it (pinned equal by a test).
SOURCE_BLOCK = re.compile(
    r'^<source id="([A-Za-z0-9._-]+)" type="([a-z]+)">\n(.*?)\n</source>$', re.MULTILINE | re.DOTALL
)


def server_of(tool: str) -> str | None:
    """`mcp__northwind-catalog__check_stock` -> `northwind-catalog`; anything else -> None."""
    parts = tool.split("__")
    return parts[1] if len(parts) == 3 and parts[0] == "mcp" else None


def short_name(tool: str) -> str:
    parts = tool.split("__")
    return parts[2] if len(parts) == 3 and parts[0] == "mcp" else tool


def _arg_keys(value: Any) -> list[str] | str:
    """A tool call's arguments as the store keeps them: the keys only, never a value (the user's
    stop-9 decision; re-review N7) and never a length (the user's N10 decision: lengths are numbers
    the model chooses). Nothing on the console needs either. Anything that cannot be read is
    withheld, and the turn goes on (re-review N8)."""
    try:
        if not isinstance(value, Mapping):
            return []
        return [
            key if isinstance(key, str) and PLAIN_KEY.fullmatch(key) else KEY_WITHHELD
            for key in sorted(value, key=str)
        ]
    except Exception:  # noqa: BLE001 - unread is withheld, never a failed turn
        return trace.CARD_WITHHELD


def _source_text(text: str) -> str:
    """A source's text for the console, checked whole before it is cut (re-review N5)."""
    return trace.CARD_WITHHELD if contains_card_data(text) else text[:600]


def understood(found: Any) -> None:
    """Query understanding for the first search: its path and time, and its filters. None: it did
    not run (no region, or a message the first search would refuse)."""
    if found is None:
        trace.emit("qu", node=QUERY_UNDERSTANDING, path="skipped", ran=False)
        return
    try:
        filters = found.plan.label_parts()
    except AttributeError:
        filters = []
    trace.emit(
        "qu",
        node=QUERY_UNDERSTANDING,
        label=f"{str(found.path).capitalize()} path",
        path=str(found.path),
        ms=int(found.ms),
        ran=True,
        filters=filters,
    )


def narrowed(planned: bool) -> None:
    """Whether the plan narrowed the first search (a claim on its token)."""
    trace.emit("qu_narrowed", narrowed=bool(planned))


def searched(result: Any, *, first: bool, tool: str = "") -> None:
    """One search's sources, in the order the search ranked them, and whether every one came in
    its source label (NFR-03). A failure records only its category."""
    node = "northwind-rag"
    if not isinstance(result, str):
        trace.emit(
            "search",
            node=node,
            first=first,
            ok=False,
            category=str(getattr(result, "category", "")),
        )
        return
    empty = result.strip() == NO_SOURCES
    blocks = SOURCE_BLOCK.findall(result)
    outside = "" if empty else SOURCE_BLOCK.sub("", result).strip()
    trace.emit(
        "search",
        node=node,
        label="retrieve_context" if not first else "First search",
        first=first,
        ok=True,
        empty=empty,
        sources=[
            {"id": sid, "type": stype, "text": _source_text(text)} for sid, stype, text in blocks
        ],
        labelled=len(blocks),
        unlabelled=bool(outside),
        tool=tool,
    )


def _names() -> dict[str, str] | None:
    current = trace.current()
    if current is None:
        return None
    names: dict[str, str] = current.notes.setdefault("tool_names", {})
    return names


def tool_calls(content: Iterable[Any]) -> None:
    """Each tool call the model made, by name, on its server's node."""
    names = _names()
    if names is None:
        return
    for block in content:
        name = getattr(block, "name", None)
        call_id = getattr(block, "id", None)
        if not isinstance(name, str) or not isinstance(call_id, str):
            continue  # text or thinking, not a tool call
        names[call_id] = name
        trace.emit(
            "tool_call",
            node=server_of(name) or ASSISTANT,
            label=short_name(name),
            tool=name,
            arg_keys=_arg_keys(getattr(block, "input", None)),
        )


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(str(part.get("text", "")) for part in content or [] if isinstance(part, dict))


def tool_results(content: Any) -> None:
    """Each tool result, by the name of its call; a `retrieve_context` result also as a search."""
    names = _names()
    if names is None or not isinstance(content, list):
        return
    for block in content:
        call_id = getattr(block, "tool_use_id", None)
        if not isinstance(call_id, str):
            continue
        name = names.get(call_id, "")
        is_error = bool(getattr(block, "is_error", False))
        trace.emit("tool_result", node=server_of(name) or ASSISTANT, tool=name, error=is_error)
        if name == RAG_TOOL and not is_error:
            searched(_text(getattr(block, "content", None)), first=False, tool=name)


def model_started() -> None:
    """A model call began (`message_start`): the Assistant's step, at the time the call started."""
    trace.emit("model_start", node=ASSISTANT, label="Model call")


def model_call(stop_reason: Any) -> None:
    """One model call ended, with its stop reason (`refusal` is a classifier refusal). Not a step of
    its own: it completes the call's `model_start` step."""
    trace.emit("model_call", node=ASSISTANT, stop_reason=str(stop_reason or ""))


def checking() -> None:
    """The first of the model's text entered the output check. The check decides text as it streams,
    before any is released, so this is its step; `checked` adds the summary when the turn ends.
    Once per trace."""
    current = trace.current()
    if current is None or current.notes.get("checking"):
        return
    current.notes["checking"] = True
    current.emit("check_start", node=OUTPUT_CHECK, label="Checking as the answer streams")


def result(message: Any) -> None:
    """The run's result: tool calls the CLI refused (tool scoping, NFR-01), by name only."""
    denials = getattr(message, "permission_denials", None) or []
    names = []
    for denial in denials:
        name = denial.get("tool_name") if isinstance(denial, Mapping) else None
        names.append(str(name) if name else "unknown")
    trace.emit(
        "result",
        node=ASSISTANT,
        subtype=str(getattr(message, "subtype", "")),
        is_error=bool(getattr(message, "is_error", False)),
        denials=names,
    )


def checked(counts: Mapping[str, int], *, finished: bool) -> None:
    """The output check's counts per class, and whether `finish()` ran: only then has it decided
    all of the model's text (decision 0029 §4)."""
    trace.emit(
        "check",
        node=OUTPUT_CHECK,
        finished=bool(finished),
        classes=list(COUNTED),
        counts={cls: int(n) for cls, n in counts.items() if n},
    )


def cited(source_ids: Iterable[str]) -> None:
    trace.emit("cited", node=ANSWER, label="The cited answer", ids=list(source_ids))


def usage(turn_usage: Any) -> None:
    """Each model call's tokens and cost, and the totals, as `TurnUsage` measured them (RAG-13): the
    same figures as the telemetry line, never recomputed."""
    trace.emit(
        "usage",
        calls=list(getattr(turn_usage, "per_call", [])),
        input_tokens=turn_usage.input_tokens,
        cache_read_tokens=turn_usage.cache_read_tokens,
        cache_write_tokens=turn_usage.cache_write_tokens,
        output_tokens=turn_usage.output_tokens,
        cost_usd=turn_usage.cost_usd,
        cache_hit_rate=turn_usage.cache_hit_rate,
    )
