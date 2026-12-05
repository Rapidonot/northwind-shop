"""OPS-1 part 2, Pin 1, the backend's half (decision 0029 §1): a handoff traced end to end sends the
Care agent the same requests as one with no trace, by the replay proxy's own key, and the trace ID
reaches none of them. The raw requests are compared too, every header included, less only what
differs between any two untraced runs. On the deterministic fakes and a scripted model, so no
spend."""

from __future__ import annotations

import copy
import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from northwind_backend.errors import Ok
from northwind_backend.handoff import HandoffRequest
from northwind_common import trace
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_llm_replay.scrub import match_key, request_hash, scrub

from ._driver import transcript
from .test_sa06_handoff import CART, SESSION, Harness, script_summary

pytestmark = pytest.mark.req("OPS-1")

TURNS = transcript("Which jacket size fits me? I want to talk to a person.", "I'm an AI.")


def _handoff(root: Path, sink: trace.TraceSink | None) -> tuple[list[dict[str, Any]], str | None]:
    with ScriptedLLM() as llm:
        script_summary(llm)
        h = Harness(llm, root)
        context = trace.tracing("talk-to-person", sink) if sink else nullcontext()
        with context:
            current = trace.current()
            [receipt] = h.go(HandoffRequest(SESSION, "button", TURNS, CART))
        assert isinstance(receipt, Ok)
        return list(llm.requests), current.id if current else None


def _replay_key(request: dict[str, Any]) -> str:
    return request_hash(
        match_key("POST", request["path"], request["headers"], scrub(request["body"]))
    )


# What differs between two runs with no trace at all (measured on 2026-12-03): the scripted server's
# port (`host`) and the SDK's per-session IDs (`x-claude-code-session-id`, `metadata.user_id`).
# Everything else, every other header included, must be identical with tracing on. The replay key is
# looser (it covers only `anthropic-version` and `anthropic-beta` of the headers), so this pin
# compares the raw requests as well as the key.
PER_RUN_HEADERS = frozenset({"host", "x-claude-code-session-id"})


def _raw(request: dict[str, Any]) -> dict[str, Any]:
    """A request as sent, less the per-run fields only."""
    body = copy.deepcopy(request["body"])
    metadata = body.get("metadata")
    if isinstance(metadata, dict):
        metadata.pop("user_id", None)
    headers = {k: v for k, v in request["headers"].items() if k not in PER_RUN_HEADERS}
    return {"path": request["path"], "query": request["query"], "headers": headers, "body": body}


def test_a_traced_handoff_sends_care_the_same_requests(tmp_path: Path) -> None:
    off, none = _handoff(tmp_path / "off", None)
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    on, trace_id = _handoff(tmp_path / "on", sink)

    assert none is None and trace_id is not None
    assert off, "the Care run made no model request"
    assert [_replay_key(r) for r in on] == [_replay_key(r) for r in off]
    assert [_raw(r) for r in on] == [_raw(r) for r in off]
    assert trace_id not in json.dumps([[r["headers"], r["body"]] for r in on])
    # the trace did follow the build task, so the pin is not vacuous
    events = sink.read_tail(1000)
    assert {e["trace"] for e in events} == {trace_id}
    nodes = [e.get("node") for e in events if e["kind"] == "step"]
    assert "case-queue" in nodes
    # The Care agent's run is on the trace as its audited actions (the console's Care box), and ran.
    care = [
        (e["action"], e["ok"])
        for e in events
        if e["kind"] == "audit" and e["actor"] == "care-subagent"
    ]
    assert ("agent.run", True) in care and ("care.summary_run", True) in care
    assert events[-1]["kind"] == "end" and events[-1]["outcome"] == "escalated"
