"""OPS-1 part 2, PR 1: the user's live look at a Pay (demo) checkout (2026-12-03).

1. The map draws the checkout in the code's real order: validate, fraud, then the stock hold (the
   claim and `inventory.reserve` run inside `authorize_payment`, after fraud), authorize, commit,
   capture, confirm. Pinned by a real traced Pay: its steps are a walk along the map's arrows.
2. `order.get` status reads are not validation: the reads before fraud are the one Validate step,
   later reads are no step (a failed one folds into the step before it), so the trace ends on
   Confirm.
3. A trace with no model call is served "no_model" ("No model call" on the badge), never null.
4. The web checkout's audited actor reads as code in Agent activity: "checkout (code)".
5. Its guardrails are the hard-rule-9 guard that emits an event (the one-payment claim), passed;
   no lone "Card numbers · Not reported" row. A card refusal on Pay still shows the card row.

DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

from northwind_backend.audit import AuditEvent
from northwind_gateway import demo_store
from northwind_gateway.staff import agent_map, guardrails, live, views
from northwind_gateway.staff.flag import DEMO_STAFF_ENV

from ._portal_world import World, pay, signed_in, world
from .test_sa01_pr2_checkout import bag_then_summary

pytestmark = [pytest.mark.req("OPS-1"), pytest.mark.req("CHK-02")]

A = "a" * 32
CHECKOUT_ORDER = [
    "pay-demo",
    "checkout-validate",
    "checkout-fraud",
    "checkout-hold",
    "checkout-authorize",
    "checkout-commit",
    "checkout-capture",
    "checkout-confirm",
]


@pytest.fixture
def traced(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[tuple[World, Path]]:
    store = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(store))
    demo_store.reset()
    with world(monkeypatch) as made:
        yield made, store
    demo_store.reset()


def _events(store: Path) -> list[dict[str, Any]]:
    path = store / demo_store.TRACES
    return [json.loads(x) for x in path.read_text("utf-8").splitlines() if x.strip()]


@pytest.fixture
def paid(traced: tuple[World, Path]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One real Pay (demo), placed: its assembled trace and its raw events."""
    w, store = traced
    cookie = signed_in(A)

    async def go(c: httpx.AsyncClient) -> httpx.Response:
        shown = await bag_then_summary(c, cookie)
        return await pay(c, cookie, shown["digest"])

    response = w.run(go)
    assert response.status_code == 200, response.text
    events = _events(store)
    [one] = live.assemble(events)
    assert one["entry"] == "pay-demo"
    return one, events


# --- item 1 ---


def _edges() -> set[tuple[str, str]]:
    return {(e["from"], e["to"]) for e in agent_map.generate().to_dict()["edges"]}


def test_the_map_draws_the_checkout_in_the_codes_order() -> None:
    edges = _edges()
    for here, there in zip(CHECKOUT_ORDER, CHECKOUT_ORDER[1:], strict=False):
        assert (here, there) in edges, f"no arrow {here} -> {there}"
    assert ("checkout-validate", "checkout-hold") not in edges
    assert ("checkout-hold", "checkout-fraud") not in edges


def test_a_real_pay_is_a_walk_along_the_maps_arrows_in_the_codes_order(
    paid: tuple[dict[str, Any], list[dict[str, Any]]],
) -> None:
    trace, _ = paid
    nodes = [s["node"] for s in trace["steps"]]
    edges = _edges()
    for here, there in zip(nodes, nodes[1:], strict=False):
        assert here == there or (here, there) in edges, f"no arrow {here} -> {there}: {nodes}"
    assert [n for n in CHECKOUT_ORDER if n in nodes] == CHECKOUT_ORDER


# --- item 2 ---


def test_a_paid_trace_has_one_validate_step_and_ends_on_confirm(
    paid: tuple[dict[str, Any], list[dict[str, Any]]],
) -> None:
    trace, events = paid
    steps = trace["steps"]
    assert sum(1 for e in events if e.get("action") == "order.get") > 1  # the reads did happen
    assert [s["node"] for s in steps].count("checkout-validate") == 1
    assert steps[-1]["node"] == "checkout-confirm"
    assert not any("order.get" in s["label"] for s in steps[2:])


def _audit(seq: int, action: str, ok: bool = True, code: str = "") -> dict[str, Any]:
    return {
        "trace": "tr-abcdefghijkl",
        "seq": seq,
        "t_ms": seq,
        "kind": "audit",
        "action": action,
        "actor": "orders-subagent",
        "ok": ok,
        "code": code,
    }


def _pay_steps(*events: dict[str, Any]) -> list[dict[str, Any]]:
    start = {"trace": "tr-abcdefghijkl", "seq": 0, "t_ms": 0, "kind": "start", "entry": "pay-demo"}
    return live.steps_of("pay-demo", [start, *events])


def test_the_reads_before_fraud_are_the_one_validate_step() -> None:
    steps = _pay_steps(
        _audit(1, "order.get"),
        _audit(2, "catalog.stock"),
        _audit(3, "catalog.price"),
        _audit(4, "order.get"),
        _audit(5, "fraud.assess"),
    )
    assert [s["node"] for s in steps] == ["pay-demo", "checkout-validate", "checkout-fraud"]
    assert steps[1]["status"] == "ok"


def test_a_failed_read_after_validation_is_not_hidden() -> None:
    steps = _pay_steps(
        _audit(1, "order.get"),
        _audit(2, "fraud.assess"),
        _audit(3, "order.get", ok=False, code="unavailable"),
    )
    assert [s["node"] for s in steps] == ["pay-demo", "checkout-validate", "checkout-fraud"]
    assert steps[-1]["status"] == "failed"
    assert "order.get: unavailable" in steps[-1]["label"]


def test_a_failed_validation_read_fails_the_validate_step() -> None:
    steps = _pay_steps(_audit(1, "order.get"), _audit(2, "catalog.price", ok=False, code="down"))
    assert [s["node"] for s in steps] == ["pay-demo", "checkout-validate"]
    assert steps[-1]["status"] == "failed"


# --- item 3 ---


def test_a_trace_with_no_model_call_is_served_no_model(
    paid: tuple[dict[str, Any], list[dict[str, Any]]],
) -> None:
    trace, _ = paid
    assert trace["no_ai"] is True
    assert trace["served"] == "no_model"


# --- item 4 ---


def _event(actor: str, correlation: str) -> AuditEvent:
    return AuditEvent(
        seq=1,
        event_id="e1",
        at=datetime(2026, 12, 3, 10, 0, tzinfo=UTC).isoformat(),
        correlation_id=correlation,
        parent_id=None,
        actor=actor,
        action="order.get",
        phase="outcome",
        action_id="a1",
        inputs={"order_id": "O900001"},
        outcome={"ok": True},
        prev_hash="0" * 64,
        hash="1" * 64,
    )


def test_the_web_checkouts_actor_reads_as_code_in_agent_activity() -> None:
    assert views._row(_event("orders-subagent", "checkout-O900001"))["actor"] == "checkout (code)"


def test_the_backend_order_agent_keeps_its_name() -> None:
    assert views._row(_event("orders-subagent", "O000123"))["actor"] == "orders-subagent"


# --- item 5 ---


def test_a_paid_checkout_shows_the_one_payment_guard_passed_and_no_lone_card_row(
    paid: tuple[dict[str, Any], list[dict[str, Any]]],
) -> None:
    trace, _ = paid
    shown = [(g["key"], g["state"]) for g in trace["guardrails"]]
    assert shown == [("one_payment", guardrails.PASSED)]


def test_a_claim_another_run_holds_is_the_one_payment_guard_fired() -> None:
    events = [_audit(1, "order.claim_payment", ok=False, code="claimed_by_another_run")]
    [one] = guardrails.for_trace("pay-demo", events)
    assert (one["key"], one["state"]) == ("one_payment", guardrails.FIRED)


def test_a_card_refused_pay_shows_the_card_row_and_no_payment() -> None:
    events = [{"kind": "card_check", "refused": True}]
    shown = [(g["key"], g["state"]) for g in guardrails.for_trace("pay-demo", events)]
    assert shown == [("card", guardrails.FIRED), ("one_payment", guardrails.DIDNT_RUN)]


# --- the user's console sweep, item 10: a Pay (demo) order is in the Orders totals ---


def test_a_paid_order_is_in_the_orders_totals_and_the_header_count(
    traced: tuple[World, Path],
) -> None:
    w, _ = traced
    cookie = signed_in(A)

    async def go(c: httpx.AsyncClient) -> tuple[Any, Any, Any]:
        shown = await bag_then_summary(c, cookie)
        placed = await pay(c, cookie, shown["digest"])
        orders = await c.get("/api/staff/orders")
        overview = await c.get("/api/staff/overview")
        return placed, orders, overview

    placed, orders, overview = w.run(go)
    assert placed.status_code == 200, placed.text
    order_id = placed.json()["order_id"]
    body = orders.json()
    assert order_id in [r["order_id"] for r in body["rows"]]
    assert body["counts"]["total"] == len(body["rows"])
    assert body["counts"]["total"] == overview.json()["catalog"]["orders"]
    assert overview.json()["orders"]["total"] == body["counts"]["total"]


# --- the user's answer (2026-12-03): no duplicate Pay (demo) order numbers after a restart ---


def _pay_once(w: World, session: str) -> str:
    cookie = signed_in(session)

    async def go(c: httpx.AsyncClient) -> httpx.Response:
        shown = await bag_then_summary(c, cookie)
        return await pay(c, cookie, shown["digest"])

    done = w.run(go)
    assert done.status_code == 200, done.text
    order_id: str = done.json()["order_id"]
    return order_id


def _restart() -> None:
    """A new gateway process on the same demo store: the desk and the store are built again."""
    from northwind_gateway import checkout, demo_orders

    checkout.checkout_desk.cache_clear()
    demo_orders.demo_orders.cache_clear()
    demo_store.reset()


def test_after_a_restart_the_next_pay_gets_a_new_number(traced: tuple[World, Path]) -> None:
    w, _ = traced
    first = _pay_once(w, A)
    _restart()
    second = _pay_once(w, "b" * 32)
    assert first == "O900001"
    assert second == "O900002"


def test_the_number_comes_from_the_checkouts_own_audit_lines_only(
    traced: tuple[World, Path],
) -> None:
    """A visitor's chat text cannot move the counter: only the checkout's own audit lines are read
    (correlation `checkout-O9xxxxx`), so typing "O999999" exhausts nothing."""
    from northwind_gateway import checkout

    w, store = traced
    assert w is not None
    path = store / demo_store.TRACES
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {
                    "trace": "tr-abcdefghijkl",
                    "seq": 1,
                    "kind": "message",
                    "text": "where is O999999?",
                }
            )
            + "\n"
        )
    _restart()
    assert checkout.checkout_desk().can_order("S0188")
    assert _pay_once(w, A) == "O900001"


# --- security re-review 4, L1: an unreadable log never restarts the numbers ---


class _Flaky:
    """An audit sink whose reads fail `failures` times, then return `events`."""

    def __init__(self, failures: int, events: tuple[AuditEvent, ...] = ()) -> None:
        self.failures, self.events = failures, events

    def append(self, *_: Any, **__: Any) -> None:
        raise AssertionError("not appended to here")

    def read_all(self) -> tuple[AuditEvent, ...]:
        if self.failures > 0:
            self.failures -= 1
            raise OSError("EMFILE")
        return self.events


def test_a_log_read_that_fails_once_is_read_again() -> None:
    from northwind_gateway import checkout

    desk = checkout.CheckoutDesk(sink=_Flaky(1, (_event("orders-subagent", "checkout-O900007"),)))  # type: ignore[arg-type]
    assert desk.can_order("S0188")
    assert desk._next == 900_008


def test_a_log_that_cannot_be_read_refuses_demo_orders_rather_than_reuse_numbers() -> None:
    from northwind_gateway import checkout

    desk = checkout.CheckoutDesk(sink=_Flaky(2))  # type: ignore[arg-type]
    assert not desk.can_order("S0188")


# --- security re-review 4, L2: "no such tool" only when no agent has it on that server ---


def test_a_tool_the_server_has_but_the_assistant_may_not_use_is_called_out_of_scope() -> None:
    from northwind_common import tool_scopes

    owned = {
        (server, tool)
        for agent, servers in tool_scopes.AGENT_TOOLS.items()
        if agent != "shopper-assistant"
        for server, tools in servers.items()
        for tool in tools
        if server in agent_map.SERVERS
        and tool not in tool_scopes.allowed_tools("shopper-assistant", server)
    }
    assert owned, "no tool outside the Assistant's scope on a mapped server to test with"
    server, tool = sorted(owned)[0]
    event = {"kind": "tool_call", "tool": f"mcp__{server}__{tool}", "node": server, "label": tool}
    step = live.step_of("shopper-chat", event)
    assert step is not None
    assert step["label"] == f"{tool} · not in the Shopper Assistant's scope on {server}"
    [scoping] = [
        g for g in guardrails.for_trace("shopper-chat", [event]) if g["key"] == "tool_scoping"
    ]
    assert f"{tool} (not in the Shopper Assistant's scope on {server})" in scoping["detail"]
