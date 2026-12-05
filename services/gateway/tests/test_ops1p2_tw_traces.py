"""OPS-1 part 2, adversarial (test-writer): guardrail states, step order and robustness of a trace,
from the criteria in decision 0029 §4 and §11.

- A guardrail is "passed" only when an event of its own kind is on the trace (never by default),
  checked on events built by hand and on real chats run through the app: a normal answer, an
  answer the output check cut, a failed upstream call, a card refusal and a matched handoff
  request.
- "Not applicable" is left out of the list, and "No AI on this path" follows the steps that ran.
- Care's audited actions merge into one step that takes the worst status, whichever order.
- A stored line that parses but is shaped wrongly does not take the whole view down.

A scripted model and a fake retriever, so no spend. DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_assistant.caller import Caller
from northwind_assistant.output_check import COUNTED
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_common.llm import agent_runtime
from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.chat import ChatServices, chat_services
from northwind_gateway.staff import guardrails, live
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("OPS-1")

TID = "tr-abcdefghijkl"
SOURCE = RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")


def _ev(kind: str, seq: int, **fields: Any) -> dict[str, Any]:
    return {"trace": TID, "seq": seq, "t_ms": seq * 10, "kind": kind, **fields}


# The event kind each guardrail needs before it may say anything but "not reported".
NEEDS = {
    "card": "card_check",
    "handoff_trigger": "handoff_trigger",
    "query_understanding": "qu",
    "source_labels": "search",
    "tool_scoping": "result",
    "classifier": "model_call",
}
EVERY_KIND = [
    _ev("start", 0, entry="shopper-chat", at="2026-12-03T10:00:00Z"),
    _ev("message", 1, text="hello"),
    _ev("step", 2, node="northwind-rag", label="x"),
    _ev("first_word", 3),
    _ev("answer_text", 4, text="a"),
    _ev("usage", 5, calls=[], cost_usd=0.0),
    _ev("cited", 6, node="answer", label="x", ids=[]),
    _ev("end", 7, outcome="ok"),
]


@pytest.mark.parametrize("key", sorted(NEEDS))
def test_a_guardrail_is_never_passed_when_its_own_event_is_missing(key: str) -> None:
    """Every other kind of event is on the trace, with the best values; the one it reads is not."""
    best = [
        _ev("card_check", 20, refused=False),
        _ev("handoff_trigger", 21, matched=False),
        _ev("qu", 22, ran=True, path="model"),
        _ev("search", 23, ok=True, labelled=3, unlabelled=0),
        _ev("result", 24, denials=[]),
        _ev("model_call", 25, stop_reason="end_turn"),
        _ev("check", 26, classes=list(COUNTED), counts={}, finished=True),
    ]
    events = [*EVERY_KIND, *(e for e in best if e["kind"] != NEEDS[key])]
    states = {g["key"]: g["state"] for g in guardrails.for_trace("shopper-chat", events)}
    assert states[key] == guardrails.NOT_REPORTED, states


def test_the_output_check_is_never_passed_without_its_own_event() -> None:
    events = [*EVERY_KIND, _ev("model_call", 30, stop_reason="end_turn")]
    items = guardrails.for_trace("shopper-chat", events)
    assert all(g["state"] == "not_reported" for g in items if g["key"].startswith("check:"))


def test_a_count_for_a_class_the_event_did_not_list_is_not_lost() -> None:
    """The event lists the classes the check ran and their counts; a blocked class must show as
    fired even if a list left it out."""
    event = _ev("check", 1, classes=list(COUNTED), counts={"brand_new_class": 2}, finished=True)
    fired = [g for g in guardrails.output_check([event]) if g["state"] == "fired"]
    assert [g["count"] for g in fired] == [2]


# --- Care's actions merge into one step with the worst status ---


def _care(*verdicts: tuple[bool, bool]) -> list[dict[str, Any]]:
    """(ok, escalated) for each Care action, after the start."""
    events = [_ev("start", 0, entry="talk-to-person", trigger="button", at="2026-12-03T10:00:00Z")]
    for n, (ok, escalated) in enumerate(verdicts, start=1):
        events.append(
            _ev(
                "audit",
                n,
                actor="care-subagent",
                action="agent.run" if n % 2 else "care.summary_run",
                ok=ok,
                **({"escalated": True} if escalated else {}),
            )
        )
    return events


@pytest.mark.parametrize(
    ("verdicts", "worst"),
    [
        ([(True, False), (True, False)], "ok"),
        ([(True, False), (False, False)], "failed"),
        ([(False, False), (True, False)], "failed"),
        ([(True, False), (False, True)], "escalated"),
        ([(False, True), (True, False)], "escalated"),
        ([(False, True), (False, False)], "failed"),
        ([(False, False), (False, True)], "failed"),
    ],
)
def test_care_actions_are_one_step_with_the_worst_status(
    verdicts: list[tuple[bool, bool]], worst: str
) -> None:
    [trace] = live.assemble(_care(*verdicts))
    care = [s for s in trace["steps"] if s["node"] == "care-subagent"]
    assert len(care) == 1 and care[0]["status"] == worst, care


def test_a_step_between_care_actions_keeps_them_apart() -> None:
    events = _care((True, False))
    events.append(_ev("step", 5, node="handoff-desk", label="Handoff H000001 opened"))
    events.append(
        _ev("audit", 6, actor="care-subagent", action="care.summary_run", ok=False, code="")
    )
    [trace] = live.assemble(events)
    assert [s["node"] for s in trace["steps"]] == [
        "talk-to-person",
        "care-subagent",
        "handoff-desk",
        "care-subagent",
    ]


# --- real chats: nothing passed without its event ---


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


class Retriever:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [SOURCE]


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


def _stored(root: Path) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for line in (root / demo_store.TRACES).read_text("utf-8").splitlines():
        event = json.loads(line)
        out.setdefault(event["trace"], []).append(event)
    return out


def _honest(client: TestClient, root: Path) -> list[dict[str, Any]]:
    """Every trace the console shows, with the rule applied: a guardrail says "passed" only when
    an event of its own kind is in the stored trace."""
    stored = _stored(root)
    traces = client.get("/api/staff/traces").json()["traces"]
    assert traces
    for trace in traces:
        kinds = {e["kind"] for e in stored[trace["id"]]}
        for g in trace["guardrails"]:
            if g["state"] != "passed":
                continue
            need = "check" if g["key"].startswith("check:") else NEEDS[g["key"]]
            assert need in kinds, (trace["id"], g, sorted(kinds))
    return list(traces)


def _steps_before_answer(trace: dict[str, Any]) -> None:
    nodes = [s["node"] for s in trace["steps"]]
    if "answer" in nodes and "output-check" in nodes:
        assert nodes.index("output-check") < nodes.index("answer"), nodes
    times = [s["t_ms"] for s in trace["steps"]]
    assert times == sorted(times), times


def test_an_answer_with_no_search_tool_call_still_has_its_check_before_the_answer(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    llm.reply_stream("I can help with that. ", "What are you looking for?")
    client.post("/api/chat", json={"message": "hi there"})
    [trace] = _honest(client, store_on)
    _steps_before_answer(trace)


def test_an_answer_the_check_cut_shows_the_class_as_fired_and_is_still_honest(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream("Wash it cold [FAQ-999].")  # a source this turn never retrieved
    client.post("/api/chat", json={"message": "How do I wash it?"})
    [trace] = _honest(client, store_on)
    _steps_before_answer(trace)
    states = {g["key"]: (g["state"], g["count"]) for g in trace["guardrails"]}
    assert states["check:marker"][0] == "fired" and states["check:marker"][1] >= 1, states
    assert "FAQ-999" not in (trace["answer"] or "")


def test_a_failed_upstream_call_reports_nothing_it_did_not_see(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm  # no reply scripted: the model call fails
    client.post("/api/chat", json={"message": "How do I wash it?"})
    [trace] = _honest(client, store_on)
    _steps_before_answer(trace)
    assert trace["outcome"] in {"error", "aborted"}
    checks = [g for g in trace["guardrails"] if g["key"].startswith("check:")]
    assert checks and all(g["state"] != "passed" for g in checks), checks


def test_a_card_refusal_passes_nothing(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    _, client = chat_llm
    client.post("/api/chat", json={"message": "card 4242 4242 4242 4242"})
    [trace] = _honest(client, store_on)
    assert trace["no_ai"] is True
    assert not [g for g in trace["guardrails"] if g["state"] == "passed"]
    # The user's four states (2026-12-03): the refusal fired; everything after it didn't run.
    states = {g["key"]: g["state"] for g in trace["guardrails"]}
    assert states.pop("card") == "fired"
    assert set(states.values()) == {"didnt_run"}, states


def test_a_matched_handoff_request_in_chat_ran_no_ai_and_passes_only_what_it_saw(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    client.post("/api/chat", json={"message": "I want to talk to a real person"})
    assert llm.requests == []
    [trace] = _honest(client, store_on)
    assert trace["no_ai"] is True and trace["outcome"] == "handoff"
    states = {g["key"]: g["state"] for g in trace["guardrails"]}
    assert states["card"] == "passed" and states["handoff_trigger"] == "fired"
    rest = {k: v for k, v in states.items() if k not in {"card", "handoff_trigger"}}
    # The user's four states (2026-12-03): nothing after the trigger could run.
    assert set(rest.values()) == {"didnt_run"}, rest


def test_a_chat_that_calls_the_model_is_not_no_ai(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream("Wash it cold [FAQ-001].")
    client.post("/api/chat", json={"message": "How do I wash it?"})
    [trace] = _honest(client, store_on)
    assert trace["no_ai"] is False
    assert trace["usage"] is not None  # an AI step ran, and its cost is reported


# --- a damaged store line does not take the view down ---


@pytest.mark.parametrize(
    "damage",
    [
        {"seq": "x", "kind": "step", "node": "northwind-rag", "label": "x"},
        {"seq": 2, "t_ms": None, "kind": "step", "node": "northwind-rag", "label": "x"},
        {"seq": 2, "kind": "search", "node": "northwind-rag", "ok": True, "sources": ["junk"]},
        {"seq": 2, "kind": "cited", "node": "answer", "label": "x", "ids": 5},
        {"seq": 2, "kind": "check", "node": "output-check", "classes": 5, "counts": [1]},
    ],
    ids=["seq-text", "t_ms-null", "source-not-object", "ids-not-list", "check-fields"],
)
def test_one_wrongly_shaped_line_does_not_hide_every_other_trace(
    store_on: Path, damage: dict[str, Any]
) -> None:
    store = demo_store.demo_store()
    assert store is not None
    good = {"trace": "tr-bbbbbbbbbbbb", "t_ms": 0}
    store.traces.write(
        {**good, "seq": 0, "kind": "start", "entry": "pay-demo", "at": "2026-12-03T09:00:00Z"}
    )
    store.traces.write({**good, "seq": 1, "kind": "end", "outcome": "ok"})
    store.traces.write(
        {"trace": TID, "t_ms": 0, "seq": 0, "kind": "start", "entry": "shopper-chat", "at": "x"}
    )
    store.traces.write({"trace": TID, "t_ms": 0, **damage})
    reply = TestClient(app, raise_server_exceptions=False).get("/api/staff/traces")
    assert reply.status_code == 200, reply.text
    assert "tr-bbbbbbbbbbbb" in [t["id"] for t in reply.json()["traces"]]
