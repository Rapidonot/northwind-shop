"""OPS-1 part 2, adversarial (test-writer): `northwind_common.trace` (decision 0029 §1, §3).

- A trace ID is in nothing but the sink: no field of any emitted event is read back from anything
  else, `emit` with no trace started writes nothing, and a nested or concurrent trace keeps its own.
- The durable sink after a crash: a torn last line must not swallow the next event.
- Reading from the end and from an offset agree, and a read never returns half a line.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from northwind_common import trace

pytestmark = pytest.mark.req("OPS-1")


class Memory:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def write(self, event: Any) -> None:
        self.events.append(dict(event))


def test_a_torn_last_line_does_not_swallow_the_next_event(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    sink = trace.JsonlTraceSink(path)
    sink.write({"trace": "tr-abcdefghijkl", "seq": 0, "kind": "start"})
    with path.open("ab") as handle:  # a process died part way through a line
        handle.write(b'{"trace": "tr-abcdefghijkl", "seq": 1, "ki')
    sink.write({"trace": "tr-bbbbbbbbbbbb", "seq": 0, "kind": "start"})
    seen = {(e["trace"], e["seq"]) for e in sink.read_tail(10)}
    assert ("tr-bbbbbbbbbbbb", 0) in seen, "the event written after the crash was lost"
    events, _ = sink.read_from(0)
    assert ("tr-bbbbbbbbbbbb", 0) in {(e["trace"], e["seq"]) for e in events}


def test_read_from_and_read_tail_agree_over_a_file_larger_than_one_chunk(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    for n in range(2_000):
        sink.write({"trace": "tr-abcdefghijkl", "seq": n, "kind": "step", "text": "é" * 40})
    everything, end = sink.read_from(0, limit_bytes=10**9)
    assert end == sink.size() and len(everything) == 2_000
    for limit in (1, 7, 500, 1_999, 2_000, 5_000):
        assert sink.read_tail(limit) == everything[-limit:]


def test_read_from_pages_never_split_or_repeat_an_event(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    for n in range(300):
        sink.write({"trace": "tr-abcdefghijkl", "seq": n, "kind": "step", "text": "x" * 50})
    seqs: list[int] = []
    offset = 0
    for _ in range(1_000):
        got, nxt = sink.read_from(offset, limit_bytes=777)
        seqs += [e["seq"] for e in got]
        if nxt == offset == sink.size():
            break
        offset = nxt
    assert seqs == list(range(300))


def test_two_traces_in_flight_keep_their_own_ids_across_tasks() -> None:
    sink = Memory()

    async def one(label: str) -> None:
        with trace.tracing("shopper-chat", sink):
            await asyncio.sleep(0.01)
            trace.emit("step", node="n", label=label)
            await asyncio.sleep(0.01)
            task = asyncio.create_task(asyncio.sleep(0))
            await task
            trace.emit("step", node="n", label=label + "-late")

    async def main() -> None:
        await asyncio.gather(one("a"), one("b"))

    asyncio.run(main())
    by_label: dict[str, set[str]] = {}
    for e in sink.events:
        if e["kind"] == "step":
            by_label.setdefault(str(e["label"]).split("-")[0], set()).add(e["trace"])
    assert len(by_label["a"]) == 1 and len(by_label["b"]) == 1
    assert by_label["a"] != by_label["b"]
    assert trace.current() is None


def test_after_the_block_nothing_leaks_into_the_next_request() -> None:
    sink = Memory()
    with trace.tracing("shopper-chat", sink):
        pass
    trace.emit("step", node="n", label="orphan")
    assert [e["kind"] for e in sink.events] == ["start"]


def test_an_event_line_is_valid_json_with_no_raw_newline(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "t.jsonl")
    sink.write({"trace": "tr-abcdefghijkl", "seq": 0, "kind": "message", "text": "a\nb\r\nc d"})
    raw = (tmp_path / "t.jsonl").read_bytes()
    assert raw.count(b"\n") == 1
    assert json.loads(raw)["text"] == "a\nb\r\nc d"
    assert sink.read_tail(5)[0]["text"] == "a\nb\r\nc d"


def test_the_end_event_is_written_once_however_often_it_is_asked_for() -> None:
    sink = Memory()
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.end("ok")
        current.end("error")
        current.end("aborted")
    assert [e["outcome"] for e in sink.events if e["kind"] == "end"] == ["ok"]


def test_the_traces_own_fields_cannot_be_overwritten_by_an_emitter() -> None:
    """`emit(..., trace=..., seq=...)` from a caller must not forge another trace's ID or order."""
    sink = Memory()
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("step", trace="tr-forgedforged", seq=99, t_ms=-1)
        [_, step] = sink.events
        assert step["trace"] == current.id and step["seq"] == 1 and step["t_ms"] >= 0
