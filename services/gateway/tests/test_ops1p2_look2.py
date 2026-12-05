"""OPS-1 part 2, PR 1: the user's live look (2026-12-03), items 2, 4 and 5 (item 1 is
test_ops1p2_served.py).

2. The map has the code's first search as generated edges: Query understanding -> northwind-rag
   ("first search · before the model") -> Shopper Assistant, so a chat's highlight order follows
   the arrows. Each is there only while the code that makes it is (`turn` imports `understand`
   and `rag_client`).

4. Steps: repeated identical tool calls in one model turn are one step ("get_price ×8"), so a
   list question is not 17 rows. Calls from different model turns stay apart, and so do different
   tools.
5. A chat refused for card data is titled "Message refused: card data", with no card text.

And "Why this answer" is removed (the user's decision, 2026-12-03): it showed only the first search,
which misrepresents list and price answers. No trace carries it, so no source text leaves the API.

DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.staff import agent_map, live
from northwind_gateway.staff.flag import DEMO_STAFF_ENV

pytestmark = pytest.mark.req("OPS-1")

CATALOG = "mcp__northwind-catalog__"
CARD = "4242 4242 4242 4242"  # a sandbox test card


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


def _ev(kind: str, seq: int, **fields: Any) -> dict[str, Any]:
    return {"trace": "tr-abcdefghijkl", "seq": seq, "t_ms": seq * 10, "kind": kind, **fields}


def _call(seq: int, tool: str) -> dict[str, Any]:
    return _ev(
        "tool_call",
        seq,
        node="northwind-catalog",
        label=tool,
        tool=CATALOG + tool,
        arg_keys=["product_id"],
    )


def _model(seq: int) -> dict[str, Any]:
    return _ev("model_start", seq, node="shopper-assistant", label="Model call")


def _labels(events: list[dict[str, Any]]) -> list[str]:
    start = _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")
    return [s["label"] for s in live.steps_of("shopper-chat", [start, *events])]


# --- item 2 ---

FIRST_SEARCH = "first search · before the model"


def _edges() -> dict[tuple[str, str], dict[str, Any]]:
    return {(e["from"], e["to"]): e for e in agent_map.generate().to_dict()["edges"]}


def test_the_first_search_is_on_the_map_before_the_model() -> None:
    edges = _edges()
    assert edges[("query-understanding", "northwind-rag")]["label"] == FIRST_SEARCH
    assert edges[("query-understanding", "northwind-rag")]["dashed"] is False
    assert ("northwind-rag", "shopper-assistant") in edges


def test_a_chats_highlight_order_follows_the_arrows_up_to_the_model() -> None:
    start = _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")
    events = [
        start,
        _ev("qu", 1, node="query-understanding", label="Model path", path="model", ran=True),
        _ev("search", 2, node="northwind-rag", label="First search", first=True, ok=True),
        _model(3),
    ]
    nodes = [s["node"] for s in live.steps_of("shopper-chat", events)]
    assert nodes == ["shopper-chat", "query-understanding", "northwind-rag", "shopper-assistant"]
    edges = _edges()
    for here, there in zip(nodes, nodes[1:], strict=False):
        assert (here, there) in edges, f"no arrow {here} -> {there}"


@pytest.mark.parametrize(
    "gone",
    [("northwind_assistant.turn", "northwind_assistant.rag_client")],
)
def test_the_first_search_edges_go_when_the_code_does(
    monkeypatch: pytest.MonkeyPatch, gone: tuple[str, str]
) -> None:
    real = agent_map.imports
    monkeypatch.setattr(
        agent_map,
        "imports",
        lambda importer, imported: (importer, imported) != gone and real(importer, imported),
    )
    edges = _edges()
    assert ("query-understanding", "northwind-rag") not in edges
    assert ("northwind-rag", "shopper-assistant") not in edges


# --- item 4 ---


def test_repeated_identical_tool_calls_in_one_turn_are_one_step() -> None:
    calls = [_call(2 + i, "get_price") for i in range(8)]
    assert _labels([_model(1), *calls]) == ["The shopper asks", "Model call", "get_price ×8"]


def test_interleaved_tools_in_one_turn_group_by_tool_in_first_seen_order() -> None:
    calls = []
    for i in range(8):
        calls += [_call(2 + 2 * i, "get_price"), _call(3 + 2 * i, "check_stock")]
    labels = _labels([_model(1), *calls])
    assert labels == ["The shopper asks", "Model call", "get_price ×8", "check_stock ×8"]


def test_a_single_call_has_no_count_and_turns_stay_apart() -> None:
    events = [_model(1), _call(2, "get_price"), _model(3), _call(4, "get_price")]
    labels = _labels(events)
    assert labels == ["The shopper asks", "Model call", "get_price", "Model call", "get_price"]


def test_a_grouped_step_keeps_its_first_time_and_its_worst_status() -> None:
    start = _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")
    failed = {**_call(3, "get_price"), "error": True}
    steps = live.steps_of("shopper-chat", [start, _model(1), _call(2, "get_price"), failed])
    [grouped] = [s for s in steps if s["label"].startswith("get_price")]
    assert grouped["t_ms"] == 20
    assert grouped["status"] == live.steps_of("shopper-chat", [start, failed])[-1]["status"]
    assert "count" not in grouped or grouped["count"] == 2


# --- item 5 ---


def test_a_chat_refused_for_card_data_is_titled_so_with_no_card_text(store_on: Path) -> None:
    client = TestClient(app)
    reply = client.post("/api/chat", json={"message": f"my card is {CARD}"})
    assert reply.status_code != 200
    [refused] = client.get("/api/staff/traces").json()["traces"]
    assert refused["title"] == "Message refused: card data"
    assert "4242" not in str(refused)


def test_a_chat_with_a_message_keeps_its_message_as_its_title() -> None:
    start = _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")
    events = [start, _ev("card_check", 1, refused=False), _ev("message", 2, text="Rain jackets?")]
    [one] = live.assemble(events)
    assert one["title"] == "Rain jackets?"


# --- "Why this answer" removed ---


def test_no_trace_carries_why_this_answer() -> None:
    start = _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")
    source = {"id": "FAQ-001", "type": "faq", "text": "Wash cold.\n\nOn a gentle cycle."}
    events = [
        start,
        _ev(
            "search",
            1,
            node="northwind-rag",
            label="First search",
            first=True,
            ok=True,
            sources=[source],
            labelled=1,
        ),
        _ev("cited", 2, node="answer", label="The cited answer", ids=["FAQ-001"]),
        _ev("end", 3, outcome="ok", total_ms=30),
    ]
    [one] = live.assemble(events)
    assert "why" not in one
    assert "Wash cold" not in str(one) and "gentle cycle" not in str(one)


# --- the user's replay look (2026-12-03): a model call's time, step durations, scoped tools ---


def _start() -> dict[str, Any]:
    return _ev("start", 0, node="shopper-chat", entry="shopper-chat", at="2026-12-03T10:00:00Z")


def _at(kind: str, seq: int, t_ms: int, **fields: Any) -> dict[str, Any]:
    return {**_ev(kind, seq, **fields), "t_ms": t_ms}


def test_a_model_calls_time_is_its_own_from_the_call_going_out() -> None:
    """tr-hnznkmcdgxtx: the last tool result at 2731 ms, then `model_start` at 5545 ms (a replay,
    or the runner, hands over the whole response at once). The 2.8 s are the model's, so its step
    starts at 2731, not when the response arrived, and the step before it does not hold the time."""
    events = [
        _start(),
        _at("search", 1, 60, node="northwind-rag", label="First search", first=True, ok=True),
        _at(
            "tool_call",
            2,
            2700,
            node="northwind-catalog",
            label="search_products",
            tool=CATALOG + "search_products",
            arg_keys=["query"],
        ),
        _at("tool_result", 3, 2731, node="northwind-catalog", tool=CATALOG + "search_products"),
        _at("model_start", 4, 5545, node="shopper-assistant", label="Model call"),
        _at("model_call", 5, 5545, node="shopper-assistant", stop_reason="end_turn"),
        _at("end", 6, 5600, outcome="ok", total_ms=5600),
    ]
    steps = live.steps_of("shopper-chat", events)
    model = next(s for s in steps if s["node"] == "shopper-assistant")
    assert model["t_ms"] == 2731
    assert model["duration_ms"] == 5600 - 2731
    catalog = next(s for s in steps if s["node"] == "northwind-catalog")
    assert catalog["duration_ms"] == 2731 - 2700


def test_every_step_carries_its_real_duration_to_the_next_step_or_the_end() -> None:
    events = [
        _start(),
        _at("search", 1, 60, node="northwind-rag", label="First search", first=True, ok=True),
        _at("model_start", 2, 3000, node="shopper-assistant", label="Model call"),
        _at("model_call", 3, 3000, node="shopper-assistant", stop_reason="end_turn"),
        _at("end", 4, 3100, outcome="ok", total_ms=3100),
    ]
    steps = live.steps_of("shopper-chat", events)
    # The call went out when the first search ended (60 ms): the wait to 3000 ms is the model's.
    assert [s["t_ms"] for s in steps] == [0, 60, 60]
    assert [s["duration_ms"] for s in steps] == [60, 0, 3100 - 60]
    running = live.steps_of("shopper-chat", events[:2])
    assert running[-1]["duration_ms"] is None  # not ended: its duration is not known yet


def test_a_tool_the_server_does_not_have_is_not_drawn_on_that_server() -> None:
    """tr-hnznkmcdgxtx seq 16: the model called mcp__northwind-catalog__retrieve_context, a tool the
    catalog server does not have (retrieve_context is northwind-rag's), and the CLI refused it. It
    reached no server, so it is a failed step on the Assistant, never on catalog or rag."""
    events = [
        _start(),
        _model(1),
        _call(2, "get_price"),
        _ev(
            "tool_call",
            3,
            node="northwind-catalog",
            label="retrieve_context",
            tool=CATALOG + "retrieve_context",
            arg_keys=["query"],
        ),
        _ev(
            "tool_result",
            4,
            node="northwind-catalog",
            tool=CATALOG + "retrieve_context",
            error=True,
        ),
    ]
    steps = live.steps_of("shopper-chat", events)
    [stray] = [s for s in steps if "retrieve_context" in s["label"]]
    assert stray["node"] == "shopper-assistant"
    assert stray["status"] == "failed"
    assert stray["label"] == "retrieve_context · no such tool on northwind-catalog"
    assert [s["node"] for s in steps if s["label"] == "get_price"] == ["northwind-catalog"]


# --- the user's console sweep (2026-12-03), item 12: the sample chat's first search ---


def test_the_sample_chat_searches_first_before_the_model_as_a_real_chat_does() -> None:
    from northwind_gateway.staff import traces

    chat = next(t for t in traces.TRACES if t["id"] == "chat")
    nodes = [s["node"] for s in chat["steps"]]
    assert nodes[:4] == [
        "shopper-chat",
        "query-understanding",
        "northwind-rag",
        "shopper-assistant",
    ]
    assert chat["steps"][2]["label"].startswith("First search, before the model")


# --- the user's console sweep (2026-12-03), items 1 and 11: the Care agent's time and labels ---


def _handoff_events() -> list[dict[str, Any]]:
    """H000005 as stored: the desk opens the handoff at 0 ms and hands it to Care at once; Care's
    first audited action arrives at 9776 ms, after its model call."""

    def audit(seq: int, t_ms: int, action: str, actor: str) -> dict[str, Any]:
        return _at("audit", seq, t_ms, action=action, actor=actor, ok=True)

    return [
        _at("start", 0, 0, node="talk-to-person", entry="talk-to-person", at="2026-12-03T10:00Z"),
        _at("card_check", 1, 0, refused=False),
        _at("step", 2, 0, node="handoff-desk", label="Handoff H000005 opened"),
        audit(3, 9776, "agent.tool_use", "care-subagent"),
        audit(4, 10896, "agent.run", "care-subagent"),
        audit(5, 10896, "care.summary_run", "care-subagent"),
        _at("step", 6, 10897, node="case-queue", label="Case H000005 queued"),
        _at("end", 7, 10898, outcome="escalated", total_ms=10898),
    ]


def test_the_care_agents_time_is_its_own_from_the_desk_handing_over() -> None:
    steps = live.steps_of("talk-to-person", _handoff_events())
    by = {s["node"]: s for s in steps}
    assert by["care-subagent"]["t_ms"] == 0
    assert by["handoff-desk"]["duration_ms"] == 0
    assert by["care-subagent"]["duration_ms"] == 10897


def test_care_steps_read_as_text_not_raw_action_names() -> None:
    steps = live.steps_of("talk-to-person", _handoff_events())
    [care] = [s for s in steps if s["node"] == "care-subagent"]
    assert "agent.tool_use" not in care["label"]
    assert care["label"] == "Tool call: ok · Run: ok · Summary: ok"


def test_a_call_to_a_tool_its_server_does_not_have_fires_tool_scoping() -> None:
    """The user, 2026-12-03 (item 3): tr-hnznkmcdgxtx's result had `denials: []`, yet seq 16 was
    refused (no such tool on catalog). Tool scoping must show it fired, not "no tool call
    refused"."""
    from northwind_gateway.staff import guardrails

    events = [
        _start(),
        _model(1),
        _call(2, "get_price"),
        _ev(
            "tool_call",
            3,
            node="northwind-catalog",
            label="retrieve_context",
            tool=CATALOG + "retrieve_context",
            arg_keys=["query"],
        ),
        _ev(
            "tool_result",
            4,
            node="northwind-catalog",
            tool=CATALOG + "retrieve_context",
            error=True,
        ),
        _ev("result", 5, node="shopper-assistant", denials=[], is_error=False, subtype="success"),
    ]
    [scoping] = [
        g for g in guardrails.for_trace("shopper-chat", events) if g["key"] == "tool_scoping"
    ]
    assert scoping["state"] == guardrails.FIRED
    assert "retrieve_context" in scoping["detail"] and "northwind-catalog" in scoping["detail"]
    assert scoping["count"] == 1
    clean = [e for e in events if e.get("tool") != CATALOG + "retrieve_context"]
    [ok] = [g for g in guardrails.for_trace("shopper-chat", clean) if g["key"] == "tool_scoping"]
    assert ok["state"] == guardrails.PASSED
