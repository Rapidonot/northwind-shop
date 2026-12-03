"""OPS-1 part 2 (decision 0029 §5, §7): what the assistant reports to a trace.

- Cost per query: `TurnUsage.per_call` reads a recorded call's stream the way `turn.py` does
  (`message_start`, then `message_delta`) and prices it with `northwind_common.pricing`; each call's
  tokens and cost equal what the proxy recorded in the cassette. No figure is computed elsewhere.
- The source-block pattern `trace_events` reads search results with is mcp-rag's, as `tools` reads
  it (a copy, so `tools.py` stays untouched for row #37; pinned equal here).
- With no trace (the eval answerer, every test that sets none), the hooks do nothing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant import tools, trace_events
from northwind_assistant.usage import TurnUsage
from northwind_common import trace

pytestmark = pytest.mark.req("OPS-1")

REPO = Path(__file__).resolve().parents[3]
SUITES = ("assistant-smoke", "assistant-followups")


def _recorded() -> list[dict[str, Any]]:
    found = []
    for suite in SUITES:
        for path in sorted((REPO / "cassettes" / suite).glob("*.json")):
            cassette = json.loads(path.read_text(encoding="utf-8"))
            if cassette.get("format") == "sse" or str(cassette.get("content_type", "")).startswith(
                "text/event-stream"
            ):
                found.append(cassette)
    return found


def _stream_events(body: str) -> list[dict[str, Any]]:
    out = []
    for line in body.splitlines():
        if line.startswith("data: "):
            try:
                out.append(json.loads(line[6:]))
            except ValueError:
                continue
    return out


def _measure(cassette: dict[str, Any]) -> dict[str, Any]:
    """One recorded call through `TurnUsage`, fed as `turn.py` feeds it."""
    usage = TurnUsage()
    for event in _stream_events(str(cassette["body"])):
        if event.get("type") == "message_start":
            usage.call_started(event.get("message"))
        elif event.get("type") == "message_delta":
            usage.call_updated(event.get("usage"))
    usage.flush()
    [call] = usage.per_call
    return call


def test_there_are_recorded_calls_to_pin_against() -> None:
    assert len(_recorded()) >= 5


@pytest.mark.parametrize("cassette", _recorded(), ids=lambda c: f"{c['suite']}-{c['seq']}")
def test_each_calls_cost_and_tokens_equal_the_recording(cassette: dict[str, Any]) -> None:
    call = _measure(cassette)
    recorded = cassette["usage"]
    assert call["model"] == cassette["model"]
    assert call["input_tokens"] == recorded["input_tokens"]
    assert call["output_tokens"] == recorded["output_tokens"]
    assert call["cache_read_tokens"] == recorded.get("cache_read_input_tokens", 0)
    assert call["cache_write_tokens"] == recorded.get("cache_creation_input_tokens", 0)
    assert call["cost_usd"] == pytest.approx(cassette["cost_usd"], abs=1e-9)


def test_the_totals_are_the_sum_of_the_calls() -> None:
    usage = TurnUsage()
    for cassette in _recorded()[:3]:
        for event in _stream_events(str(cassette["body"])):
            if event.get("type") == "message_start":
                usage.call_started(event.get("message"))
            elif event.get("type") == "message_delta":
                usage.call_updated(event.get("usage"))
    usage.flush()
    assert len(usage.per_call) == usage.calls == 3
    assert usage.cost_usd == pytest.approx(sum(c["cost_usd"] for c in usage.per_call), abs=1e-9)
    assert usage.output_tokens == sum(c["output_tokens"] for c in usage.per_call)


def test_query_understanding_is_its_own_labelled_call() -> None:
    usage = TurnUsage()
    usage.understanding("model", 120, "claude-haiku-5-5", {"input_tokens": 50, "output_tokens": 9})
    usage.call_started({"model": "claude-sonnet-5-5", "usage": {"input_tokens": 10}})
    usage.flush()
    assert [c["label"] for c in usage.per_call] == ["query understanding", "assistant"]


def test_the_usage_event_carries_the_same_figures(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "t.jsonl")
    usage = TurnUsage()
    usage.call_started({"model": "claude-sonnet-5-5", "usage": {"input_tokens": 10}})
    usage.call_updated({"output_tokens": 4})
    usage.flush()
    with trace.tracing("shopper-chat", sink):
        trace_events.usage(usage)
    [event] = [e for e in sink.read_tail(10) if e["kind"] == "usage"]
    assert event["calls"] == usage.per_call
    assert event["cost_usd"] == usage.cost_usd
    assert event["input_tokens"] == 10 and event["output_tokens"] == 4


def test_the_source_pattern_is_the_one_tools_reads() -> None:
    copied: re.Pattern[str] = trace_events.SOURCE_BLOCK
    original: re.Pattern[str] = tools._SOURCE_BLOCK
    assert copied.pattern == original.pattern and copied.flags == original.flags


def test_with_no_trace_every_hook_does_nothing() -> None:
    assert trace.current() is None
    trace_events.model_call("end_turn")
    trace_events.checked({"marker": 1}, finished=True)
    trace_events.cited(["A"])
    trace_events.usage(TurnUsage())
    trace_events.narrowed(True)
    assert trace.current() is None


def test_the_eval_harness_never_starts_a_trace() -> None:
    """Evals answer with `stream_answer` and no trace, so they write nowhere (decision 0029 §1)."""
    sources = (REPO / "evals" / "src").rglob("*.py")
    for path in sources:
        text = path.read_text(encoding="utf-8")
        assert "tracing(" not in text and "northwind_common.trace" not in text, path
