"""OPS-1 part 2 (decision 0029 §4, §7): each guardrail's state on a trace.

Every state comes from an event the guardrail's own code emitted; no event is "not reported", never
"passed". The output check, per class in its own `COUNTED` (read, never changed):

| finish() ran | count | state        |
|--------------|-------|--------------|
| yes          | n > 0 | fired x n    |
| yes          | 0     | passed       |
| no           | n > 0 | fired x n    |
| no           | 0     | not reported |
| no event     |       | not reported |

"Why this answer" was removed by the user's decision (2026-12-03); test_ops1p2_look2.py pins that
no trace carries it.
"""

from __future__ import annotations

from typing import Any

import pytest

from northwind_assistant.output_check import COUNTED
from northwind_gateway.staff import guardrails, live
from northwind_gateway.staff.guardrails import CHECK_LABELS, DIDNT_RUN, FIRED, NOT_REPORTED, PASSED

pytestmark = pytest.mark.req("OPS-1")


def _ev(kind: str, seq: int = 0, **fields: Any) -> dict[str, Any]:
    return {"trace": "tr-abcdefghijkl", "seq": seq, "t_ms": seq * 10, "kind": kind, **fields}


def _check(counts: dict[str, int], finished: bool) -> dict[str, Any]:
    return _ev(
        "check", node="output-check", classes=list(COUNTED), counts=counts, finished=finished
    )


def _states(events: list[dict[str, Any]]) -> dict[str, tuple[str, int]]:
    return {
        g["key"]: (g["state"], g["count"]) for g in guardrails.for_trace("shopper-chat", events)
    }


def test_every_output_check_class_has_a_label() -> None:
    assert set(COUNTED) <= set(CHECK_LABELS)


def test_the_list_is_built_from_the_checks_own_classes() -> None:
    keys = [g["key"] for g in guardrails.output_check([])]
    assert keys == [f"check:{c}" for c in COUNTED]


@pytest.mark.parametrize(
    ("counts", "finished", "expected"),
    [
        ({"marker": 2}, True, (FIRED, 2)),
        ({}, True, (PASSED, 0)),
        ({"marker": 1}, False, (FIRED, 1)),
        ({}, False, (NOT_REPORTED, 0)),
    ],
    ids=["finished-fired", "finished-passed", "aborted-fired", "aborted-silent"],
)
def test_the_output_check_states(
    counts: dict[str, int], finished: bool, expected: tuple[str, int]
) -> None:
    states = _states([_check(counts, finished)])
    assert states["check:marker"] == expected
    other = next(c for c in COUNTED if c != "marker")
    assert states[f"check:{other}"][0] == (PASSED if finished else NOT_REPORTED)


def test_with_no_check_event_every_class_is_not_reported() -> None:
    items = guardrails.output_check([])
    assert {g["state"] for g in items} == {NOT_REPORTED}
    assert {g["detail"] for g in items} == {guardrails.NO_MODEL_ANSWER}


def test_a_class_the_check_adds_later_shows_by_its_raw_name() -> None:
    event = _ev("check", classes=["brand_new_class"], counts={"brand_new_class": 1}, finished=True)
    [item] = guardrails.output_check([event])
    assert item["name"] == "brand_new_class" and item["state"] == FIRED


def test_no_event_is_never_passed() -> None:
    """A chat trace with only its start: everything not reported."""
    states = _states([_ev("start", node="shopper-chat", entry="shopper-chat")])
    assert {state for state, _ in states.values()} == {NOT_REPORTED}


@pytest.mark.parametrize(
    ("events", "key", "expected"),
    [
        ([_ev("card_check", refused=True)], "card", FIRED),
        ([_ev("card_check", refused=False)], "card", PASSED),
        ([_ev("handoff_trigger", matched=True)], "handoff_trigger", FIRED),
        ([_ev("handoff_trigger", matched=False)], "handoff_trigger", PASSED),
        # The user's look (2026-12-03): a guardrail that could not run is "didn't run".
        ([_ev("qu", ran=False)], "query_understanding", DIDNT_RUN),
        (
            [_ev("qu", ran=True, path="model"), _ev("qu_narrowed", narrowed=True)],
            "query_understanding",
            FIRED,
        ),
        (
            [_ev("qu", ran=True, path="model"), _ev("qu_narrowed", narrowed=False)],
            "query_understanding",
            PASSED,
        ),
        ([_ev("search", ok=True, labelled=3, unlabelled=0)], "source_labels", PASSED),
        ([_ev("search", ok=True, labelled=2, unlabelled=1)], "source_labels", FIRED),
        ([_ev("search", ok=False)], "source_labels", NOT_REPORTED),
        ([_ev("result", denials=["mcp__orders__refund"])], "tool_scoping", FIRED),
        ([_ev("result", denials=[])], "tool_scoping", PASSED),
        ([_ev("model_call", stop_reason="refusal")], "classifier", FIRED),
        ([_ev("model_call", stop_reason="end_turn")], "classifier", PASSED),
    ],
)
def test_the_in_process_guardrails(events: list[dict[str, Any]], key: str, expected: str) -> None:
    assert _states(events)[key][0] == expected


def test_the_filters_and_the_spend_cap_are_not_reported_in_pr1() -> None:
    states = _states([_check({}, True)])
    assert states["rag_filters"][0] == NOT_REPORTED
    assert states["spend_cap"][0] == NOT_REPORTED


def test_other_entry_points_show_only_the_card_check() -> None:
    items = guardrails.for_trace("pay-demo", [_ev("card_check", refused=False)])
    # The console sweep, item 8: Pay (demo) also shows its one-payment guard (none attempted).
    assert [(g["key"], g["state"]) for g in items] == [("card", PASSED), ("one_payment", DIDNT_RUN)]


# --- one assembled chat trace ---------------------------------------------------------------


def _chat(*events: dict[str, Any]) -> dict[str, Any]:
    start = _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")
    [one] = live.assemble([start, *events])
    return one


# --- assembly -----------------------------------------------------------------------------------


def test_a_trace_whose_start_is_outside_the_window_is_left_out() -> None:
    assert live.assemble([_ev("step", 5, node="northwind-rag")]) == []


def test_traces_come_newest_first_and_a_running_one_says_so() -> None:
    old = _ev("start", 0, entry="shopper-chat", at="2026-12-03T09:00:00Z")
    new = {
        **_ev("start", 0, entry="pay-demo", at="2026-12-03T10:00:00Z"),
        "trace": "tr-bbbbbbbbbbbb",
    }
    [first, second] = live.assemble([old, new])
    assert first["entry"] == "pay-demo" and second["entry"] == "shopper-chat"
    assert first["outcome"] == "running" and first["complete"] is False
    assert first["no_ai"] is True


def test_pay_demo_audit_events_light_their_checkout_boxes() -> None:
    start = _ev("start", 0, entry="pay-demo", at="2026-12-03T10:00:00Z")
    events = [
        start,
        _ev("audit", 1, action="inventory.reserve", ok=True),
        _ev("audit", 2, action="fraud.assess", ok=False, code="review"),
        _ev("audit", 3, action="handoff.repeat", ok=True),  # not on this lane
    ]
    [pay] = live.assemble(events)
    assert [(s["node"], s["label"]) for s in pay["steps"]] == [
        ("pay-demo", live.START_LABEL["pay-demo"]),
        ("checkout-hold", "inventory.reserve: ok"),
        ("checkout-fraud", "fraud.assess: review"),
    ]


def test_cost_and_timing_come_from_the_trace_and_its_served_label_never_from_llm_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Until the user's live look (item 1) this pinned labels from LLM_MODE, the bug they found; the
    labels are now the trace's stored `served` (test_ops1p2_served.py)."""
    usage = _ev("usage", 1, calls=[{"label": "assistant", "cost_usd": 0.001}], cost_usd=0.001)
    monkeypatch.setenv("LLM_MODE", "live")
    replayed = _chat(usage, _ev("first_word", 2), _ev("end", 3, outcome="ok", total_ms=40))
    assert replayed["timing"] == {"first_word_ms": 20, "total_ms": 40}
    assert replayed["usage"]["cost_usd"] == 0.001
    assert "recorded" not in replayed["usage"]


# --- the user's look (2026-12-03): four states, and no-model guardrails grouped in one line ---


def _finished_chat(*events: dict[str, Any], outcome: str = "handoff") -> list[dict[str, Any]]:
    return [
        _ev("start", entry="shopper-chat"),
        *events,
        _ev("end", outcome=outcome),
    ]


def test_with_no_model_the_model_guardrails_are_one_didnt_run_line_naming_what_answered() -> None:
    events = _finished_chat(_ev("card_check", refused=False), _ev("handoff_trigger", matched=True))
    items = guardrails.for_trace("shopper-chat", events)
    [group] = [g for g in items if g["key"] == guardrails.MODEL_GROUP]
    assert group["state"] == DIDNT_RUN
    assert group["detail"] == (
        "no model answer on this request (the handoff trigger passed the shopper to a person)"
    )
    member_keys = {m["key"] for m in group["members"]}
    assert {"tool_scoping", "classifier", "spend_cap"} <= member_keys
    assert {f"check:{cls}" for cls in COUNTED} <= member_keys
    assert group["count"] == len(group["members"])
    assert not [g for g in items if g["key"] in member_keys]  # grouped, not listed again
    after = [g for g in items if g["key"] not in {"card", "handoff_trigger"}]
    assert {g["state"] for g in after} == {DIDNT_RUN}


def test_a_card_refusal_names_the_gateway_as_what_answered() -> None:
    events = _finished_chat(_ev("card_check", refused=True), outcome="refused")
    items = {g["key"]: g for g in guardrails.for_trace("shopper-chat", events)}
    assert items["card"]["state"] == FIRED
    assert items["handoff_trigger"]["state"] == DIDNT_RUN
    assert "refused the message for card data" in items[guardrails.MODEL_GROUP]["detail"]


def test_a_chat_still_running_with_no_model_yet_is_not_grouped() -> None:
    """A model may still run: nothing is "didn't run" before the trace ends."""
    events = [_ev("start", entry="shopper-chat"), _ev("card_check", refused=False)]
    items = guardrails.for_trace("shopper-chat", events)
    assert not [g for g in items if g["state"] == DIDNT_RUN]
    assert guardrails.MODEL_GROUP not in {g["key"] for g in items}


def test_a_chat_where_the_model_ran_is_never_grouped_and_keeps_not_reported() -> None:
    events = _finished_chat(
        _ev("card_check", refused=False),
        _ev("handoff_trigger", matched=False),
        _ev("model_call", stop_reason="end_turn"),
        outcome="ok",
    )
    items = guardrails.for_trace("shopper-chat", events)
    assert guardrails.MODEL_GROUP not in {g["key"] for g in items}
    states = {g["key"]: g["state"] for g in items}
    assert states["spend_cap"] == NOT_REPORTED and states["rag_filters"] == NOT_REPORTED


# --- the third re-review's N11 (the user's decision, 2026-12-03) ---


def _withheld(kind: str) -> dict[str, Any]:
    """A line the sink withheld for card data: only these fields survive (`trace._checked_line`)."""
    return {"trace": "tr-abcdefghijkl", "seq": 5, "t_ms": 50, "kind": kind, "withheld": True}


def test_n11_a_withheld_result_line_is_not_reported_never_passed() -> None:
    """Four refused calls whose names joined into a card: the line was withheld, so nothing is
    known about the refusals, and "passed, no tool call refused" would be false."""
    events = _finished_chat(
        _ev("card_check", refused=False),
        _ev("handoff_trigger", matched=False),
        _ev("model_call", stop_reason="end_turn"),
        _withheld("result"),
        outcome="ok",
    )
    items = {g["key"]: g for g in guardrails.for_trace("shopper-chat", events)}
    assert items["tool_scoping"]["state"] == NOT_REPORTED
    assert items["tool_scoping"]["detail"] == guardrails.WITHHELD_DETAIL


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("card_check", "card"),
        ("handoff_trigger", "handoff_trigger"),
        ("qu", "query_understanding"),
        ("search", "source_labels"),
        ("model_call", "classifier"),
        ("check", "check:marker"),
    ],
)
def test_n11_any_withheld_line_makes_its_guardrail_not_reported(kind: str, key: str) -> None:
    """Passed from fields that are gone, or didn't run from a missing `ran`, would both be false."""
    events = _finished_chat(
        _ev("model_start"),
        _withheld(kind),
        outcome="ok",
    )
    items = {g["key"]: g for g in guardrails.for_trace("shopper-chat", events)}
    assert items[key]["state"] == NOT_REPORTED
    assert items[key]["detail"] == guardrails.WITHHELD_DETAIL


def test_n11_a_guardrail_that_fired_on_a_readable_line_still_shows_fired() -> None:
    events = _finished_chat(
        _ev("model_call", stop_reason="refusal"),
        _withheld("model_call"),
        outcome="ok",
    )
    items = {g["key"]: g for g in guardrails.for_trace("shopper-chat", events)}
    assert items["classifier"]["state"] == FIRED
