"""OPS-1 part 2 (decision 0029 §3): the demo store, one directory of JSONL files.

- Opened only with the console on, and never in the default directory under pytest: every test
  here points DEMO_STORE_DIR at `tmp_path` (the user's rule at approval, 2026-12-03).
- Refused under `~/.northwind/` and inside any git checkout, symlinks resolved first.
- The audit log is the hash-chained `JsonlAuditSink`, one per store, and outlives a restart.
- The trace log reads whole lines only, from an offset or from the end; a damaged line is skipped.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from northwind_backend.audit import AuditContext, InMemoryAuditSink, JsonlAuditSink, read_jsonl_tail
from northwind_common import trace
from northwind_gateway import demo_store
from northwind_gateway.staff.flag import DEMO_STAFF_ENV

pytestmark = pytest.mark.req("OPS-1")


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


def test_with_the_console_off_there_is_no_store_and_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "store"
    monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    assert demo_store.demo_store() is None
    assert isinstance(demo_store.audit_sink(), InMemoryAuditSink)
    assert not root.exists()


def test_under_pytest_the_default_directory_is_never_opened(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.delenv(demo_store.DEMO_STORE_ENV, raising=False)
    demo_store.reset()
    try:
        assert demo_store.store_dir() is None
        assert demo_store.demo_store() is None
    finally:
        demo_store.reset()


def test_the_default_is_outside_the_northwind_directory() -> None:
    default = Path(demo_store.DEFAULT_DIR).expanduser().resolve()
    northwind = Path("~/.northwind").expanduser().resolve()
    assert not default.is_relative_to(northwind)


def test_under_the_northwind_directory_is_refused() -> None:
    inside = Path("~/.northwind/demo").expanduser()
    assert demo_store.refused_reason(inside) == "under ~/.northwind"
    assert demo_store.refused_reason(Path("~/.northwind").expanduser()) == "under ~/.northwind"


def test_inside_a_git_checkout_is_refused_even_through_a_symlink(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    assert demo_store.refused_reason(checkout / "store") == "inside a git checkout"
    link = tmp_path / "link"
    link.symlink_to(checkout)
    assert demo_store.refused_reason(link / "store") == "inside a git checkout"
    assert demo_store.refused_reason(tmp_path / "elsewhere") is None


def test_a_refused_directory_gives_no_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(checkout / "store"))
    demo_store.reset()
    try:
        assert demo_store.demo_store() is None
        assert not (checkout / "store").exists()
    finally:
        demo_store.reset()


def test_the_store_is_made_private(store_on: Path) -> None:
    store = demo_store.demo_store()
    assert store is not None and store.root == store_on.absolute()
    assert store_on.stat().st_mode & 0o777 == 0o700
    store.traces.write({"trace": "tr-abcdefghijkl", "seq": 0, "kind": "start"})
    assert (store_on / demo_store.TRACES).stat().st_mode & 0o777 == 0o600


def test_the_audit_log_is_one_durable_chain_that_outlives_a_restart(store_on: Path) -> None:
    sink = demo_store.audit_sink()
    assert isinstance(sink, JsonlAuditSink)
    assert demo_store.audit_sink() is sink  # the checkout and the desk share it
    AuditContext(sink, correlation_id="c1", actor="checkout").record(
        "order.confirm", {"order_id": "O0001"}, {"ok": True}
    )
    demo_store.reset()  # the restart
    again = demo_store.audit_sink()
    assert again is not sink
    events, total = read_jsonl_tail(store_on / demo_store.AUDIT, 10)
    assert total == len(events) == len(again.read_all()) >= 1
    assert {e.action for e in events} == {"order.confirm"}


def test_a_broken_audit_chain_is_refused_and_the_process_keeps_audit_in_memory(
    store_on: Path,
) -> None:
    sink = demo_store.audit_sink()
    AuditContext(sink, correlation_id="c1", actor="checkout").record(
        "order.confirm", {"order_id": "O0001"}, {"ok": True}
    )
    path = store_on / demo_store.AUDIT
    lines = path.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["actor"] = "someone-else"
    path.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n", encoding="utf-8")
    demo_store.reset()
    assert isinstance(demo_store.audit_sink(), InMemoryAuditSink)


def test_the_trace_log_reads_whole_lines_from_an_offset_and_from_the_end(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        for n in range(5):
            current.emit("step", node="n", label=str(n))
        current.end("ok")
    events = sink.read_tail(100)
    assert [e["seq"] for e in events] == list(range(len(events)))
    assert events[0]["kind"] == "start" and events[-1]["kind"] == "end"
    assert sink.read_tail(2) == events[-2:]

    found, offset = sink.read_from(0)
    assert found == events and offset == sink.size()
    with (tmp_path / "traces.jsonl").open("ab") as handle:
        handle.write(b'{"trace": "tr-abcdefghijkl", "seq": 99')  # a write still in progress
    later, still = sink.read_from(offset)
    assert later == [] and still == offset


def test_a_damaged_or_foreign_line_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "traces.jsonl"
    sink = trace.JsonlTraceSink(path)
    sink.write({"trace": "tr-abcdefghijkl", "seq": 0, "kind": "start"})
    with path.open("ab") as handle:
        handle.write(b"not json\n")
        handle.write(b'{"seq": 1, "kind": "step"}\n')  # no trace id
        handle.write(b"[1, 2]\n")
    sink.write({"trace": "tr-abcdefghijkl", "seq": 1, "kind": "end"})
    assert [e["seq"] for e in sink.read_tail(10)] == [0, 1]


def test_an_oversized_event_is_dropped_and_counted_never_cut(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    with trace.tracing("shopper-chat", sink) as current:
        assert current is not None
        current.emit("answer_text", text="x" * (trace.MAX_LINE_BYTES + 1))
        assert current.dropped == 1
    assert all(e["kind"] != "answer_text" for e in sink.read_tail(10))


def test_a_failing_sink_never_fails_the_request() -> None:
    class Broken:
        def write(self, event: object) -> None:
            raise OSError("disk full")

    with trace.tracing("shopper-chat", Broken()) as current:
        assert current is not None
        trace.emit("step", node="n")
        current.end("ok")
        assert current.dropped == 3  # start, step, end


def test_with_no_sink_there_is_no_trace_and_emitting_does_nothing() -> None:
    with trace.tracing("shopper-chat", None) as current:
        assert current is None
        assert trace.current() is None
        trace.emit("step", node="n")  # no error, nothing anywhere
    assert trace.current() is None


def test_trace_ids_hold_no_digits() -> None:
    """A trace ID beside a time or an amount must never read as card digits to the screen."""
    for _ in range(50):
        trace_id = trace.new_trace_id()
        assert trace_id.startswith("tr-") and not any(c.isdigit() for c in trace_id)
