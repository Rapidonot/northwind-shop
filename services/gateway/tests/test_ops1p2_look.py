"""OPS-1 part 2, PR 1: the user's look (2026-12-03), fixes 1-5.

1. The output check runs on the stream before text is released, so its step comes before the
   answer, as one step ("checking as the answer streams") with the finish summary attached; the
   map lights Assistant -> Output check -> Answer.
2. No step is a bare node name (the run's result is not a step).
3. No step label repeats its node's title.
4. A Talk to a person trace shows the handoff trigger and the Care agent's steps, a failed run as
   failed; its guardrails include the handoff trigger; "No AI on this path" comes from the steps
   that ran, never from the request type.
5. The Handoffs view's time is the time the handoff was opened, and it outlives a restart.

A scripted model and a fake retriever, so no spend. DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_backend.fakes.handoffs import HandoffState, JournalledHandoffQueue
from northwind_backend.handoff import Identity
from northwind_common import trace
from northwind_common.llm import agent_runtime
from northwind_gateway import demo_store, live_trace
from northwind_gateway.app import app
from northwind_gateway.chat import ChatServices, chat_services
from northwind_gateway.staff import agent_map, guardrails, live
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_gateway.staff.guardrails import FIRED
from northwind_gateway.staff.views import handoff_rows
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("OPS-1")

SOURCE = RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")
TITLES = {node["id"]: node["title"] for node in agent_map.generate().nodes}


class Retriever:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [SOURCE]


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


@pytest.fixture
def chat_llm(tmp_path: Path) -> Iterator[tuple[ScriptedLLM, TestClient]]:
    with ScriptedLLM() as llm, serve_retriever(Retriever(), Caller) as (url, _):
        services = ChatServices(
            RagEndpoint(url, KEY), agent_runtime(base_url=llm.url, root=tmp_path / "rt")
        )
        app.dependency_overrides[chat_services] = lambda: services
        try:
            yield llm, TestClient(app)
        finally:
            app.dependency_overrides.clear()


def _chat_trace(llm: ScriptedLLM, client: TestClient, *answer: str) -> dict[str, Any]:
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream(*answer)
    client.post("/api/chat", json={"message": "How do I wash it?"})
    [chat] = client.get("/api/staff/traces").json()["traces"]
    return dict(chat)


# --- 1. the output check comes before the answer, as one step ------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        ("Wash it ", "cold [FAQ-001]."),  # short: released only when the call ends
        ("Wash it cold, on a gentle cycle, and dry it flat in the shade ", "[FAQ-001]."),  # streams
    ],
    ids=["short", "streamed"],
)
def test_the_output_check_is_one_step_between_the_assistant_and_the_answer(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient], answer: tuple[str, ...]
) -> None:
    chat = _chat_trace(*chat_llm, *answer)
    nodes = [s["node"] for s in chat["steps"]]
    assert nodes.count("output-check") == 1
    check = nodes.index("output-check")
    last_assistant = max(i for i, n in enumerate(nodes) if n == "shopper-assistant")
    assert last_assistant < check < nodes.index("answer")
    step = chat["steps"][check]
    assert step["label"] == "Checking as the answer streams"
    assert step["detail"] == "nothing blocked"  # the finish summary, attached
    assert step["status"] == "ok"


def test_the_check_step_says_when_the_check_did_not_finish() -> None:
    events = [
        _ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"),
        _ev("model_start", 1, node="shopper-assistant", label="Model call"),
        _ev("check_start", 2, node="output-check", label="Checking as the answer streams"),
        _ev("check", 3, node="output-check", classes=["marker"], counts={}, finished=False),
        _ev("end", 4, outcome="aborted"),
    ]
    [chat] = live.assemble(events)
    [step] = [s for s in chat["steps"] if s["node"] == "output-check"]
    assert step["detail"] == "the check did not finish"


# --- 2 and 3. readable labels ---------------------------------------------------------------------


def test_no_step_is_a_bare_node_name_or_repeats_its_nodes_title(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    chat = _chat_trace(*chat_llm, "Wash it ", "cold [FAQ-001].")
    for step in chat["steps"]:
        title = TITLES[step["node"]]
        assert step["label"] and step["label"] != step["node"], step
        assert not step["label"].lower().startswith(title.lower()), step


def test_query_understanding_says_its_path_once() -> None:
    events = [
        _ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"),
        _ev("qu", 1, node="query-understanding", path="rules", ran=True, filters=[], ms=1),
    ]
    [chat] = live.assemble(events)
    assert chat["steps"][1]["label"] == "Rules path"


def test_the_runs_result_is_not_a_step() -> None:
    events = [
        _ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"),
        _ev("result", 1, node="shopper-assistant", subtype="success", denials=[]),
    ]
    [chat] = live.assemble(events)
    assert [s["node"] for s in chat["steps"]] == ["shopper-chat"]


# --- 4. the handoff trace -------------------------------------------------------------------------


def _ev(kind: str, seq: int = 0, **fields: Any) -> dict[str, Any]:
    return {"trace": "tr-abcdefghijkl", "seq": seq, "t_ms": seq * 10, "kind": kind, **fields}


def _handoff_events(
    tmp_path: Path, trigger: str, monkeypatch: pytest.MonkeyPatch
) -> list[dict[str, Any]]:
    """The start of a Talk to a person trace, as the gateway's route opens it."""
    sink = trace.JsonlTraceSink(tmp_path / f"{trigger}.jsonl")
    monkeypatch.setattr(live_trace, "sink", lambda: sink)
    with live_trace.handoff(trigger, None):
        pass
    return sink.read_tail(100)


# The user's H000001, from the demo store (2026-12-03): the Care run failed in replay.
def _desk_and_care(seq: int, care_ok: bool) -> list[dict[str, Any]]:
    verdict = "" if care_ok else "failed"
    return [
        _ev("step", seq, node="handoff-desk", label="Handoff H000001 opened", ref="H000001"),
        _ev("audit", seq + 1, actor="care-subagent", action="agent.run", ok=care_ok, code=verdict),
        _ev(
            "audit", seq + 2, actor="care-subagent", action="care.summary_run", ok=care_ok, code=""
        ),
        _ev("audit", seq + 3, actor="handoff-desk", action="handoff.case", ok=True, code=""),
        _ev("step", seq + 4, node="case-queue", label="Case H000001 queued", ref="H000001"),
        _ev("end", seq + 5, outcome="escalated", refs=["H000001"]),
    ]


def _handoff(
    tmp_path: Path, trigger: str, monkeypatch: pytest.MonkeyPatch, care_ok: bool
) -> dict[str, Any]:
    opened = _handoff_events(tmp_path, trigger, monkeypatch)
    tid = opened[0]["trace"]
    rest = [{**e, "trace": tid, "seq": 100 + e["seq"]} for e in _desk_and_care(0, care_ok=care_ok)]
    [handoff] = live.assemble([*opened, *rest])
    return dict(handoff)


def test_a_button_handoff_bypasses_the_trigger_and_shows_care_as_one_failed_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Round 3, items 2 and 4: the button posts straight to the handoff route, so no trigger step
    and no trigger guardrail; the Care agent's run and summary are one step with both results."""
    handoff = _handoff(tmp_path, "button", monkeypatch, care_ok=False)
    steps = [(s["node"], s["label"], s["status"]) for s in handoff["steps"]]
    assert steps == [
        ("talk-to-person", "The shopper presses Talk to a person", "ok"),
        ("handoff-desk", "Handoff H000001 opened", "ok"),
        ("care-subagent", "Run: failed · Summary: failed", "failed"),
        ("case-queue", "Case H000001 queued", "ok"),
    ]
    assert handoff["no_ai"] is False  # the Care agent ran, and failed: that is still AI
    states = {g["key"]: g["state"] for g in handoff["guardrails"]}
    assert states == {"card": "passed"}


def test_a_handoff_the_chats_trigger_asked_for_keeps_the_trigger_guardrail_as_fired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    handoff = _handoff(tmp_path, "message", monkeypatch, care_ok=True)
    steps = [(s["node"], s["label"], s["status"]) for s in handoff["steps"]]
    assert steps == [
        ("talk-to-person", "The chat's handoff trigger asked for a person", "ok"),
        ("handoff-desk", "Handoff H000001 opened", "ok"),
        ("care-subagent", "Run: ok · Summary: ok", "ok"),
        ("case-queue", "Case H000001 queued", "ok"),
    ]
    states = {g["key"]: g["state"] for g in handoff["guardrails"]}
    assert states == {"card": "passed", "handoff_trigger": FIRED}


# --- round 3, item 2: the map and the code agree --------------------------------------------------


EDGES = {(e["from"], e["to"]) for e in agent_map.generate().edges}
ENTRIES = {n["id"] for n in agent_map.generate().nodes if n["kind"] == "entry"}


def _walks_the_map(steps: list[dict[str, Any]]) -> None:
    nodes = [s["node"] for s in steps]
    for i, node in enumerate(nodes):
        if i == 0 or node in ENTRIES or node == nodes[i - 1]:
            continue
        assert any((earlier, node) in EDGES for earlier in nodes[:i]), (node, nodes)


def test_the_button_goes_to_the_desk_and_the_trigger_runs_in_the_chat() -> None:
    assert ("talk-to-person", "handoff-trigger") not in EDGES
    assert ("talk-to-person", "handoff-desk") in EDGES  # the handoff route calls the desk
    assert ("shopper-chat", "handoff-trigger") in EDGES  # the chat route runs the matcher
    assert ("handoff-trigger", "talk-to-person") in EDGES  # a match posts to the handoff route
    assert ("handoff-trigger", "handoff-desk") not in EDGES
    # The live cart read is the handoff route's, for the button and a match alike.
    assert ("talk-to-person", "northwind-catalog") in EDGES
    assert ("handoff-trigger", "northwind-catalog") not in EDGES


@pytest.mark.parametrize("trigger", ["button", "message"])
def test_every_handoff_trace_is_a_walk_along_the_maps_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, trigger: str
) -> None:
    _walks_the_map(_handoff(tmp_path, trigger, monkeypatch, care_ok=False)["steps"])


def test_a_chat_the_trigger_hands_off_is_a_walk_along_the_maps_lines(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    _, client = chat_llm
    client.post("/api/chat", json={"message": "I want to talk to a real person"})
    [chat] = client.get("/api/staff/traces").json()["traces"]
    assert [s["node"] for s in chat["steps"]] == ["shopper-chat", "handoff-trigger"]
    _walks_the_map(chat["steps"])


# --- round 3, item 1: Output check before Answer, in every chat trace ----------------------------


def _legacy_chat() -> list[dict[str, Any]]:
    """A chat stored before `model_start` and `check_start` (the user's tr-wiuhzlckqnwe): the
    check's one event came after the citations."""
    return [
        _ev("start", 0, entry="shopper-chat", at="2026-12-03T06:44:57Z"),
        _ev("qu", 5, node="query-understanding", path="rules", ran=True, filters=[], ms=0),
        _ev("search", 6, node="northwind-rag", first=True, ok=True, sources=[]),
        _ev("model_call", 7, node="shopper-assistant", label="Model call", stop_reason="end_turn"),
        _ev("first_word", 8),
        _ev("result", 9, node="shopper-assistant", subtype="success", is_error=False, denials=[]),
        _ev("cited", 10, node="answer", label="The cited answer", ids=[]),
        _ev("check", 11, node="output-check", label="Output check", counts={}, finished=True),
        _ev("end", 12, outcome="ok"),
    ]


def test_output_check_comes_before_answer_in_a_chat_stored_before_the_fix() -> None:
    [chat] = live.assemble(_legacy_chat())
    nodes = [s["node"] for s in chat["steps"]]
    assert nodes.index("output-check") < nodes.index("answer")
    assert nodes.index("shopper-assistant") < nodes.index("output-check")
    [check] = [s for s in chat["steps"] if s["node"] == "output-check"]
    assert (check["label"], check["detail"]) == (
        "Checking as the answer streams",
        "nothing blocked",
    )
    times = [s["t_ms"] for s in chat["steps"]]
    assert times == sorted(times)  # the replay never runs backwards


def test_output_check_comes_before_answer_in_every_chat_trace_in_a_store(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    for answer in (
        ("Wash it ", "cold [FAQ-001]."),
        ("Wash it cold, gently, and dry flat ", "[FAQ-001]."),
    ):
        llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
        llm.reply_stream(*answer)
        client.post("/api/chat", json={"message": "How do I wash it?"})
    stored = client.get("/api/staff/traces").json()["traces"]
    legacy = live.assemble(_legacy_chat())
    chats = [t for t in [*stored, *legacy] if t["entry"] == "shopper-chat"]
    assert len(chats) == 3
    for chat in chats:
        nodes = [s["node"] for s in chat["steps"]]
        assert nodes.index("output-check") < nodes.index("answer"), (chat["id"], nodes)


# --- round 3, item 3: the cost table's display names ---------------------------------------------


def test_each_call_is_shown_by_its_display_name_and_model_name() -> None:
    usage = _ev(
        "usage",
        1,
        calls=[
            {"label": "query understanding", "model": "claude-haiku-5-5", "cost_usd": 0.0001},
            {"label": "assistant", "model": "claude-sonnet-5-5", "cost_usd": 0.002},
        ],
        cost_usd=0.0021,
    )
    [chat] = live.assemble(
        [_ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"), usage]
    )
    calls = [(c["label"], c["model"]) for c in chat["usage"]["calls"]]
    assert calls == [("Query understanding", "Haiku"), ("Shopper Assistant", "Sonnet")]


def test_no_ai_comes_from_the_steps_that_ran_not_the_request_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _handoff_events(tmp_path, "button", monkeypatch)
    tid = opened[0]["trace"]
    # The desk was busy: no Care run, so no AI step ran on this handoff.
    busy = [
        {**e, "trace": tid, "seq": 100 + e["seq"]}
        for e in _desk_and_care(0, care_ok=True)
        if e["kind"] != "audit" or e["actor"] != "care-subagent"
    ]
    [handoff] = live.assemble([*opened, *busy])
    assert handoff["no_ai"] is True
    ran = [{**e, "trace": tid, "seq": 100 + e["seq"]} for e in _desk_and_care(0, care_ok=True)]
    [handoff] = live.assemble([*opened, *ran])
    assert handoff["no_ai"] is False
    assert [s["status"] for s in handoff["steps"] if s["node"] == "care-subagent"] == ["ok"]


def test_a_chat_on_the_rules_path_with_no_model_call_is_no_ai() -> None:
    events = [
        _ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"),
        _ev("qu", 1, node="query-understanding", path="rules", ran=True, filters=[], ms=1),
        _ev("search", 2, node="northwind-rag", first=True, ok=False, category="transient"),
        _ev("end", 3, outcome="error"),
    ]
    [chat] = live.assemble(events)
    assert chat["no_ai"] is True
    model_path = [*events[:1], {**events[1], "path": "model"}, *events[2:]]
    [chat] = live.assemble(model_path)
    assert chat["no_ai"] is False


def test_a_handoff_shows_only_the_guardrails_that_apply() -> None:
    button = [_ev("start", 0, entry="talk-to-person", trigger="button")]
    message = [_ev("start", 0, entry="talk-to-person", trigger="message")]
    assert [g["key"] for g in guardrails.for_trace("talk-to-person", button)] == ["card"]
    assert [g["key"] for g in guardrails.for_trace("talk-to-person", message)] == [
        "card",
        "handoff_trigger",
    ]
    # The console sweep, item 8: no lone "not reported" card row; the one-payment guard instead.
    assert [g["key"] for g in guardrails.for_trace("pay-demo", [])] == ["one_payment"]


# --- 5. the Handoffs view's time ------------------------------------------------------------------


def _identity() -> Identity:
    return Identity(kind="shopper", ref="S1234", region="US")


def test_a_handoff_row_has_the_time_it_was_opened_and_keeps_it_across_a_restart(
    tmp_path: Path,
) -> None:
    path = tmp_path / "handoffs.jsonl"
    queue = JournalledHandoffQueue(state=HandoffState(), path=path)
    queue.open_handoff(idempotency_key="k" * 24, identity=_identity())
    [row] = handoff_rows(queue.state)
    assert isinstance(row["time"], str) and row["time"].endswith("Z")
    again = JournalledHandoffQueue(state=HandoffState(), path=path)
    assert handoff_rows(again.state)[0]["time"] == row["time"]


def test_a_failed_assistant_run_is_a_failed_ai_step_even_with_no_model_reply() -> None:
    """The user's tr-wcczsdwnjvow: a replay miss. The Assistant ran and failed before any reply, so
    its error result is the only sign it ran: a failed step, and not "No AI on this path"."""
    events = [
        _ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"),
        _ev("qu", 1, node="query-understanding", path="rules", ran=True, filters=[], ms=1),
        _ev("search", 2, node="northwind-rag", first=True, ok=True, sources=[]),
        _ev("result", 3, node="shopper-assistant", subtype="success", is_error=True, denials=[]),
        _ev("check", 4, node="output-check", classes=["marker"], counts={}, finished=False),
        _ev("end", 5, outcome="error", code="replay_miss"),
    ]
    [chat] = live.assemble(events)
    [run] = [s for s in chat["steps"] if s["node"] == "shopper-assistant"]
    assert (run["label"], run["status"]) == ("Run ended with an error", "failed")
    assert chat["no_ai"] is False
