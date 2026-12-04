"""OPS-1 part 2 (decision 0029): the console's live traces, assembled from the demo store's events.

Each stored event belongs to one trace (`northwind_common.trace`). Here they become what the
console draws: the trace's steps on the map, in the order and at the times they happened (live
highlighting and the slowed-down replay play these), its guardrails (`guardrails`), its cost and
speed. Nothing is computed that an event did not report: a missing figure is
shown as missing.

- Steps: an event becomes a step only when it names a node of the generated map, or is an audited
  action this entry point's lane shows (`AUDIT_NODES`, `ACTOR_NODES`). Each has a status (ok,
  failed, escalated or stopped). Some events complete an earlier step instead of adding one: a
  model call's stop reason completes the call's step, and the output check's summary completes the
  check's step, which starts when the first text enters the check (it decides text as it streams,
  before any is released, so it comes before the answer).
- "No AI on this path" comes from the steps that ran: a step on an AI node of the map (query
  understanding only when its path called the model), never from the request type.
- Cost: the `usage` event's figures, which `TurnUsage` measured with `northwind_common.pricing` (the
  telemetry line's own numbers), labelled by the trace's own `served` (live, replay or unknown), as
  the proxy said at the trace's start; never by this process's `LLM_MODE`.
- No "Why this answer": removed by the user's decision (2026-12-03), because it showed only the
  first search, which misrepresents list and price answers. No source text leaves here.

Every string still passes `screen.screen` on its way out (routes).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from northwind_gateway.staff import agent_map, guardrails

log = logging.getLogger(__name__)

TRACE_LIMIT = 50  # traces in one read
EVENT_WINDOW = 20_000  # events read from the end of the store for them

ENTRY_KIND = {
    "shopper-chat": ("chat", "Chat question"),
    "talk-to-person": ("handoff", "Talk to a person"),
    "pay-demo": ("checkout", "Web checkout"),
    "demo-order": ("order", "Backend order"),
    "staff-request": ("staff", "Backend staff request"),
}
REFUSED_CHAT = "Message refused: card data"
ASSISTANT = "shopper-assistant"
START_LABEL = {
    "shopper-chat": "The shopper asks",
    "talk-to-person": "The shopper presses Talk to a person",
    "pay-demo": "The signed-in shopper presses Pay (demo)",
}
START_BY_TRIGGER = {("talk-to-person", "message"): "The chat's handoff trigger asked for a person"}
# Audited actions, by the lane that shows them (decision 0028 §5: what runs today).
AUDIT_NODES: Mapping[str, Mapping[str, str]] = {
    "pay-demo": {
        "order.get": "checkout-validate",
        "catalog.stock": "checkout-validate",
        "catalog.price": "checkout-validate",
        "order.address_on_file": "checkout-validate",
        "inventory.reserve": "checkout-hold",
        "fraud.assess": "checkout-fraud",
        "payment.authorize": "checkout-authorize",
        "inventory.commit": "checkout-commit",
        "payment.capture": "checkout-capture",
        "order.confirm": "checkout-confirm",
    },
}
# Reads, not steps of their own (the user's checkout look, 2026-12-03): before fraud they are the
# one Validate step; after it they are status reads (each handler reads the order again), so only a
# failed one is shown, folded into the step before it.
READS: Mapping[str, frozenset[str]] = {
    "pay-demo": frozenset({"order.get", "catalog.stock", "catalog.price"}),
}
VALIDATE = "checkout-validate"
# Audited actions by their actor, on the lane that shows them: each Care agent action, on a handoff.
ACTOR_NODES: Mapping[str, Mapping[str, str]] = {
    "talk-to-person": {"care-subagent": "care-subagent"},
}
ACTION_LABEL: Mapping[str, str] = {
    "agent.tool_use": "Tool call",
    "agent.run": "Run",
    "care.summary_run": "Summary",
}
WORST = ("ok", "stopped", "escalated", "failed")  # a merged step takes its worst status
# Each recorded call (`TurnUsage.per_call`) by the name of the box that made it.
CALL_NAMES: Mapping[str, str] = {
    "assistant": "shopper-assistant",
    "query understanding": "query-understanding",
}
TITLES: Mapping[str, str] = {spec.id: spec.title for spec in agent_map.NODES}
# Events that are never a step of their own: text, facts the guardrails read, totals.
NO_STEP_KINDS = frozenset(
    {"message", "answer_text", "card_check", "qu_narrowed", "usage", "end", "tool_result"}
)
AI_NODES = frozenset(spec.id for spec in agent_map.NODES if spec.kind == "ai")
QU_MODEL_PATHS = frozenset({"model", "timeout", "invalid", "error"})  # `understand.QuPath`
STOP_DETAIL = {
    "end_turn": "answered",
    "tool_use": "asked for a tool",
    "refusal": "refused",
    "max_tokens": "cut off at the length limit",
    "stop_sequence": "answered",
}


def _status(event: Mapping[str, Any]) -> str:
    if event.get("ok") is False:
        return "escalated" if event.get("escalated") else "failed"
    return "ok"


def step_of(entry: str, event: Mapping[str, Any]) -> dict[str, Any] | None:
    """The map step an event is, or None. The same rule for the stream and for stored traces."""
    kind = str(event.get("kind", ""))
    if kind in NO_STEP_KINDS:
        return None
    if kind == "start":
        trigger = str(event.get("trigger", ""))
        said = START_BY_TRIGGER.get((entry, trigger)) or START_LABEL.get(entry, "Request")
        return {"node": entry, "label": said, "status": "ok", "ai": False}
    if kind == "audit":
        action = str(event.get("action", ""))
        box = AUDIT_NODES.get(entry, {}).get(action) or ACTOR_NODES.get(entry, {}).get(
            str(event.get("actor", ""))
        )
        if box is None:
            return None
        status = _status(event)
        verdict = "ok" if status == "ok" else (str(event.get("code") or "") or "failed")
        name = ACTION_LABEL.get(action, action) if entry in ACTOR_NODES else action
        step: dict[str, Any] = {
            "node": box,
            "label": f"{name}: {verdict}",
            "status": status,
            "ai": box in AI_NODES,
        }
        if entry in ACTOR_NODES:
            step["merge"] = True  # one agent's actions in a row are one step with each result
        if action in READS.get(entry, ()):
            step["read"] = name
        return step
    node = event.get("node")
    if not isinstance(node, str) or not node:
        return None
    label = event.get("label")
    status = _status(event)
    ai = node in AI_NODES
    if kind == "search":
        n = len(event.get("sources") or [])
        where = "First search" if event.get("first") else "retrieve_context"
        label = f"{where}: {n} sources" if event.get("ok") else f"{where}: failed"
    elif kind == "qu":
        path = str(event.get("path", ""))
        label = f"{path.capitalize()} path" if event.get("ran") else "Skipped"
        ai = path in QU_MODEL_PATHS
    elif kind == "check":  # a check with no started step: an older trace, or no text reached it
        label = "Ran with no answer text"
    elif kind == "model_call":  # an older trace, from before `model_start`
        label = "Model call"
    elif kind == "tool_call":
        stray = _not_on_its_server(event)
        if stray is not None:
            node, label, status, ai = ASSISTANT, stray, "failed", ASSISTANT in AI_NODES
    elif kind == "result":  # a fact the guardrails read; a step only when the run failed
        if not event.get("is_error"):
            return None
        label, status = "Run ended with an error", "failed"
    if not label:
        return None  # an event with no label is a fact, not a step (fix 2 of the user's look)
    return {"node": node, "label": str(label), "status": status, "ai": ai}


def _not_on_its_server(event: Mapping[str, Any]) -> str | None:
    """A call to a tool its server does not have, as the label it is shown with; else None. The
    model can name any tool; the CLI refuses one outside the Assistant's scope, so it reaches no
    server and is drawn on the Assistant (the user's replay look: tr-hnznkmcdgxtx seq 16 was
    `mcp__northwind-catalog__retrieve_context`, retrieve_context being northwind-rag's)."""
    found = guardrails.out_of_scope(event)
    return None if found is None else f"{found[1]} · {guardrails.why_out_of_scope(*found)}"


def _check_summary(event: Mapping[str, Any]) -> tuple[str, str]:
    blocked = sum(int(v) for v in (event.get("counts") or {}).values())
    finished = bool(event.get("finished"))
    said = f"{blocked} blocked" if blocked else "nothing blocked"
    if finished:
        return said, "ok"
    return (
        f"{said}; the check did not finish" if blocked else "the check did not finish"
    ), "stopped"


def _model_summary(event: Mapping[str, Any]) -> tuple[str, str]:
    stop = str(event.get("stop_reason") or "")
    detail = STOP_DETAIL.get(stop, stop or "cut off")
    return detail, ("failed" if stop == "refusal" else "ok")


def steps_of(entry: str, events: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """A trace's steps, in order. A model call's end and the check's summary complete their step."""
    steps: list[dict[str, Any]] = []
    open_call: dict[str, Any] | None = None  # the model call whose end has not arrived
    check_step: dict[str, Any] | None = None
    # The user's live look, item 4: this model turn's tool-call steps by box and tool, so repeated
    # identical calls are one step ("get_price ×8"). A new model call starts a new turn.
    turn_tools: dict[tuple[str, str], dict[str, Any]] = {}
    went_out: int | None = None  # the time of the event before this one
    for event in events:
        before, went_out = went_out, int(event.get("t_ms", 0))
        kind = event.get("kind")
        if kind == "model_call" and open_call is not None:
            open_call["detail"], open_call["status"] = _model_summary(event)
            open_call = None
            continue
        if kind == "check" and check_step is not None:
            check_step["detail"], check_step["status"] = _check_summary(event)
            continue
        step = step_of(entry, event)
        if step is None:
            continue
        step = {**step, "t_ms": int(event.get("t_ms", 0)), "seq": event.get("seq")}
        last = steps[-1] if steps else None
        if "read" in step and _folded_read(entry, steps, step):
            continue
        if (
            step.pop("merge", False)
            and last is not None
            and last.get("merged_from") == step["node"]
        ):
            last["label"] = f"{last['label']} · {step['label']}"
            last["status"] = max(last["status"], step["status"], key=WORST.index)
            last["ai"] = last["ai"] or step["ai"]
            continue
        if kind == "audit" and entry in ACTOR_NODES:
            step["merged_from"] = step["node"]
            # An agent's first audited action arrives after its model call; it was handed the work
            # when the event before it happened, so the wait is the agent's, not the step before
            # (the user's console sweep, item 1: "Handoff desk · 9.8 s" was the Care agent's).
            _starts_when_handed_over(step, steps, before)
        if kind == "tool_call":
            same = turn_tools.get((step["node"], step["label"]))
            if same is not None:
                same["repeats"] = int(same.get("repeats", 1)) + 1
                same["label"] = f"{same['tool_label']} ×{same['repeats']}"
                same["status"] = max(same["status"], step["status"], key=WORST.index)
                continue
            step["tool_label"] = step["label"]
            turn_tools[(step["node"], step["label"])] = step
        if kind == "model_start":
            # The call went out when the event before it happened (a tool result handed back, or
            # the first search done); `message_start` comes when the response arrives, and a replay
            # or the runner hands over the whole response at once. The wait is the model's: its
            # step starts there (the user's replay look, 2026-12-03).
            _starts_when_handed_over(step, steps, before)
            turn_tools = {}
            open_call = step
        elif kind == "model_call":
            step["detail"], step["status"] = _model_summary(event)
        elif kind == "check_start":
            check_step = step
        elif kind == "check":
            step["detail"], step["status"] = _check_summary(event)
            _before_the_answer(steps, step)
            continue
        steps.append(step)
    for step in steps:
        for working in ("merged_from", "tool_label", "repeats", "read", "reads", "fails"):
            step.pop(working, None)
    _durations(steps, events)
    return steps


def _starts_when_handed_over(
    step: dict[str, Any], steps: Sequence[Mapping[str, Any]], before: int | None
) -> None:
    """A model's or an agent's step starts when the event before it happened, never before the
    step before it (so the replay never runs backwards)."""
    if before is not None and steps:
        step["t_ms"] = max(int(steps[-1]["t_ms"]), min(before, int(step["t_ms"])))


def _folded_read(entry: str, steps: list[dict[str, Any]], read: dict[str, Any]) -> bool:
    """True when a read is not a step of its own. Before the checkout leaves Validate, reads in a
    row are one Validate step: each action named once, any failure kept, the worst status. After
    it, an ok read is no step and a failed one is folded into the step before it, never hidden."""
    last = steps[-1] if steps else None
    failed = read["status"] != "ok"
    if last is None or last["node"] not in (entry, VALIDATE):
        if last is not None and failed:
            last["label"] = f"{last['label']} · {read['label']}"
            last["status"] = max(last["status"], read["status"], key=WORST.index)
        return True
    into = last if "reads" in last else read
    if into is read:
        read["reads"], read["fails"] = [], []
    if read["read"] not in into["reads"]:
        into["reads"].append(read["read"])
    if failed:
        into["fails"].append(read["label"])
    into["status"] = max(into["status"], read["status"], key=WORST.index)
    into["label"] = " · ".join(into["reads"]) + ": " + ("; ".join(into["fails"]) or "ok")
    return into is not read


def _durations(steps: list[dict[str, Any]], events: Sequence[Mapping[str, Any]]) -> None:
    """Each step's real duration: to the next step's start, the last to the trace's end. None while
    the trace runs. Shown as text, and the replay's pace (capped there, never here)."""
    end = next((e for e in events if e.get("kind") == "end"), None)
    finish = None if end is None else end.get("total_ms", end.get("t_ms"))
    for here, after in zip(steps, [*steps[1:], None], strict=True):
        until = after["t_ms"] if after is not None else finish
        here["duration_ms"] = (
            max(0, int(until) - int(here["t_ms"])) if isinstance(until, int | float) else None
        )


def _before_the_answer(steps: list[dict[str, Any]], check: dict[str, Any]) -> None:
    """A check with no started step goes in before the answer: the check decides text as it streams,
    before any is released, so it ran before the answer was shown. Its time is the answer's, so the
    replay never runs backwards. A trace stored before `check_start` is shown in the same order as
    a new one."""
    answer = next((i for i, s in enumerate(steps) if s["node"] == "answer"), None)
    if answer is None:
        steps.append(check)
        return
    check["label"] = "Checking as the answer streams"
    check["t_ms"] = min(int(check["t_ms"]), int(steps[answer]["t_ms"]))
    steps.insert(answer, check)


def _usage(events: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    found = [e for e in events if e.get("kind") == "usage"]
    if not found:
        return None
    u = found[-1]
    return {
        "calls": [_named(call) for call in u.get("calls") or [] if isinstance(call, Mapping)],
        "input_tokens": u.get("input_tokens"),
        "output_tokens": u.get("output_tokens"),
        "cache_read_tokens": u.get("cache_read_tokens"),
        "cache_write_tokens": u.get("cache_write_tokens"),
        "cache_hit_rate": u.get("cache_hit_rate"),
        "cost_usd": u.get("cost_usd"),
    }


def _named(call: Mapping[str, Any]) -> dict[str, Any]:
    """A recorded call as staff read it: the box that made it and its model's family name
    ("Shopper Assistant", "Sonnet"); the figures are the recording's, untouched."""
    label = str(call.get("label", ""))
    model = str(call.get("model", ""))
    return {
        **call,
        "label": TITLES.get(CALL_NAMES.get(label, ""), label),
        "model": agent_map.model_label(model) if model else model,
        "model_id": model,
    }


def _timing(events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    first = next((e.get("t_ms") for e in events if e.get("kind") == "first_word"), None)
    end = next((e.get("total_ms") for e in events if e.get("kind") == "end"), None)
    return {"first_word_ms": first, "total_ms": end}


NO_MODEL = "no_model"


def _served(start: Mapping[str, Any], no_ai: bool) -> str:
    """How the trace's model calls were served, as its proxy said at the start (the user's live
    look, item 1): live or replay; anything else, or a trace from before the question was asked, is
    unknown, never replay. `no_model`: no model call on this trace, so nothing was served (the
    user's checkout look, item 3: never null, never a "Live" badge)."""
    if no_ai:
        return NO_MODEL
    value = start.get("served")
    return value if value in ("live", "replay") else "unknown"


def assemble(events: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Traces from events, newest first. A trace whose start is not among the events is left out:
    it began before the window, so its entry point is unknown."""
    by_trace: dict[str, list[Mapping[str, Any]]] = {}
    for event in events:
        trace_id = event.get("trace")
        if isinstance(trace_id, str):
            by_trace.setdefault(trace_id, []).append(event)
    out = []
    for trace_id, raw in by_trace.items():
        try:
            one = _assembled(trace_id, raw)
        except Exception as error:  # noqa: BLE001 - one bad line never hides every other trace
            log.error("trace skipped: %s", type(error).__name__)
            continue
        if one is not None:
            out.append(one)
    out.sort(key=lambda t: (str(t.get("at") or ""), t["id"]), reverse=True)
    return out


def _assembled(trace_id: str, raw: list[Mapping[str, Any]]) -> dict[str, Any] | None:
    found = sorted(raw, key=lambda e: int(e.get("seq", 0)))
    start = next((e for e in found if e.get("kind") == "start"), None)
    if start is None:
        return None
    entry = str(start.get("entry", ""))
    kind, title = ENTRY_KIND.get(entry, ("other", entry))
    message = next((e.get("text") for e in found if e.get("kind") == "message"), None)
    if entry == "shopper-chat" and any(
        e.get("kind") == "card_check" and e.get("refused") for e in found
    ):
        title = REFUSED_CHAT  # the user's live look, item 5: no card text, as before
    answer = next((e.get("text") for e in found if e.get("kind") == "answer_text"), None)
    end = next((e for e in found if e.get("kind") == "end"), None)
    steps = steps_of(entry, found)
    no_ai = not any(step["ai"] for step in steps)
    return {
        "id": trace_id,
        "entry": entry,
        "kind": kind,
        "title": message if isinstance(message, str) else title,
        "at": start.get("at"),
        "refs": list(end.get("refs") or []) if end else [],
        "outcome": str(end.get("outcome")) if end else "running",
        "complete": end is not None,
        "no_ai": no_ai,
        "served": _served(start, no_ai),
        "sample": False,
        "message": message,
        "answer": answer,
        "steps": steps,
        "guardrails": guardrails.for_trace(entry, found),
        "usage": _usage(found),
        "timing": _timing(found),
    }


def stream_item(event: Mapping[str, Any], entry: str) -> dict[str, Any]:
    """One streamed event as the console's live view reads it: its trace, its time, and the map
    step it is, if any. Text, guardrails and cost come from the trace once it ends."""
    item: dict[str, Any] = {
        "trace": event.get("trace"),
        "seq": event.get("seq"),
        "t_ms": event.get("t_ms"),
        "kind": event.get("kind"),
        "entry": entry,
    }
    step = step_of(entry, event)
    if step is not None:
        item["step"] = step
    if event.get("kind") == "end":
        item["outcome"] = event.get("outcome")
    return item
