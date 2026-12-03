"""OPS-1 part 2, the security review's fixes
(docs/reviews/2026-12-03-OPS-1p2-security-review.raw.md).

M1 (hard rule 1): model-written text (the answer as shown, a tool call's arguments) reaches the
trace file. Card data in any field, at any depth, is withheld before the event is written, so the
file on disk never holds it, whatever the console's screen does later.
L3: a store file that is a symlink is never followed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from northwind_common import trace

pytestmark = pytest.mark.req("OPS-1")

# Sandbox test card numbers only (hard rule 3).
SPACED = "4242 4242 4242 4242"
DASHED = "4000-0566-5566-5556"
WIDE = "４２４２４２４２４２４２４２４２"  # full-width digits: NFKC makes them a card number


def _events(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.mark.parametrize("card", [SPACED, DASHED, WIDE])
def test_card_data_in_an_answer_or_tool_arguments_never_reaches_the_trace_file(
    tmp_path: Path, card: str
) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("answer_text", text=f"Use the test card {card} to pay.")
        current.emit(
            "tool_call",
            node="shopper-assistant",
            calls=[{"name": "search_products", "args": {"text": card, "nested": [card]}}],
        )
        current.emit("step", label=f"card {card}")
        current.end("ok")
    raw = (tmp_path / "traces.jsonl").read_text(encoding="utf-8")
    digits = "".join(c for c in card if c.isdigit())
    assert card not in raw
    assert digits not in "".join(c for c in raw if c.isdigit())
    events = _events(tmp_path / "traces.jsonl")
    answer = next(e for e in events if e["kind"] == "answer_text")
    assert answer["text"] == trace.CARD_WITHHELD
    call = next(e for e in events if e["kind"] == "tool_call")
    assert call["calls"][0]["name"] == "search_products"
    assert call["calls"][0]["args"] == {
        "text": trace.CARD_WITHHELD,
        "nested": [trace.CARD_WITHHELD],
    }


def test_text_without_card_data_is_kept_as_written(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("answer_text", text="The Larkfell jacket is $129 [P0016].")
        current.end("ok")
    [answer] = [e for e in _events(tmp_path / "traces.jsonl") if e["kind"] == "answer_text"]
    assert answer["text"] == "The Larkfell jacket is $129 [P0016]."


def test_a_trace_file_that_is_a_symlink_is_not_followed(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.jsonl"
    target.write_text("")
    store = tmp_path / "store"
    store.mkdir()
    os.symlink(target, store / "traces.jsonl")
    sink = trace.JsonlTraceSink(store / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("answer_text", text="hello")
        current.end("ok")
    assert target.read_text() == "", "the trace was written through the symlink"


# --- the scoped re-review: N1 (second layer), N3, N6 ---


@pytest.mark.parametrize("sep", ["\\n", "\\t"])
def test_a_json_string_holding_a_split_card_is_withheld_too(tmp_path: Path, sep: str) -> None:
    """A field an emitter JSON-encoded itself is decoded for the check (N1's second layer)."""
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    encoded = '{"text": "' + sep.join(["4242"] * 4) + '"}'
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("tool_call", args=encoded)
    assert "4242" not in (tmp_path / "traces.jsonl").read_text()


def test_a_hard_link_to_a_file_elsewhere_is_never_written_through(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.jsonl"
    target.write_text("")
    store = tmp_path / "store"
    store.mkdir()
    os.link(target, store / "traces.jsonl")
    sink = trace.JsonlTraceSink(store / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("answer_text", text="hello")
    assert target.read_text() == ""
    assert sink.size() == 0


def test_a_fifo_is_refused_at_once_never_waited_on(tmp_path: Path) -> None:
    fifo = tmp_path / "audit.jsonl"
    os.mkfifo(fifo)
    with pytest.raises(OSError):
        trace.open_store_file(fifo)


def test_an_event_that_cannot_be_checked_is_dropped_never_raised(tmp_path: Path) -> None:
    looped: dict[str, Any] = {}
    looped["self"] = looped
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("step", detail=looped)
        assert current.dropped == 1
    assert "detail" not in (tmp_path / "traces.jsonl").read_text()


# --- the user's stop-9 decision: the exact line is scanned last, before it is written ---


@pytest.mark.parametrize(
    "event",
    [
        {"kind": "answer_text", "text": SPACED},
        {"kind": "step", "detail": {"a": "4242\n4242\n4242\n4242"}},
        {"kind": "step", "parts": ["4242", "4242", "4242", "4242"]},
    ],
    ids=["plain", "escaped-newlines", "split-across-strings"],
)
def test_the_written_line_is_what_was_checked(tmp_path: Path, event: dict[str, Any]) -> None:
    """Whatever reaches the sink, by `emit` or not, the exact serialized line is checked before it
    is written; a line holding card data is replaced by its event's identity and a marker."""
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    sink.write({"trace": "tr-abcdefghijkl", "seq": 3, "t_ms": 7, **event})
    [written] = _events(tmp_path / "traces.jsonl")
    assert "4242" not in (tmp_path / "traces.jsonl").read_text()
    assert written == {
        "trace": "tr-abcdefghijkl",
        "seq": 3,
        "t_ms": 7,
        "kind": event["kind"],
        "withheld": trace.CARD_WITHHELD,
    }
