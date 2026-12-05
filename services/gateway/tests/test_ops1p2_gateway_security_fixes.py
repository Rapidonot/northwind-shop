"""OPS-1 part 2, the security review's lows L1, L2, L3, L4 and L5
(docs/reviews/2026-12-03-OPS-1p2-security-review.raw.md). M1 is pinned in
services/common/tests/test_ops1p2_common_security_fixes.py.

- L1: under pytest, a DEMO_STORE_DIR outside the temp directory is never used.
- L2: a damaged store file never fails a request: the process falls back to memory.
- L3: a store file that is a symlink is never followed, for a write or a read.
- L4: two processes on one journal never give out the same reference.
- L5: the open live streams are capped.

DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from northwind_backend.audit import InMemoryAuditSink, JsonlAuditSink
from northwind_backend.errors import Ok
from northwind_backend.fakes.handoffs import HandoffState, JournalledHandoffQueue
from northwind_backend.handoff import Identity
from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.staff import routes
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


def _who(n: int) -> Identity:
    return Identity("session", (chr(ord("a") + n) * 32), "US")


# --- L1 ---


def test_under_pytest_a_store_outside_the_temp_directory_is_never_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    outside = Path.home() / "northwind-demo-store-never-in-a-test"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(outside))
    demo_store.reset()
    try:
        assert demo_store.refused_reason(outside) == "outside the temp directory under pytest"
        assert demo_store.demo_store() is None
        assert not outside.exists()
    finally:
        demo_store.reset()


def test_under_pytest_a_store_in_tmp_path_is_used(store_on: Path) -> None:
    store = demo_store.demo_store()
    assert store is not None and store.root == store_on.resolve()


# --- L2 ---


def test_an_audit_line_that_is_not_an_audit_event_falls_back_to_memory(store_on: Path) -> None:
    store_on.mkdir(parents=True)
    (store_on / demo_store.AUDIT).write_text('{"not": "an audit event"}\n')
    assert isinstance(demo_store.audit_sink(), InMemoryAuditSink)


def test_damaged_journal_lines_are_skipped_alone(tmp_path: Path) -> None:
    path = tmp_path / "handoffs.jsonl"
    first = JournalledHandoffQueue(state=HandoffState(), path=path)
    done = first.open_handoff(idempotency_key="k" * 24, identity=_who(1))
    assert isinstance(done, Ok)
    with path.open("ab") as handle:
        handle.write(b"\xff\xfe not utf-8\n")
        handle.write(b'{"op": "file_case", "key": "x", "case": 5}\n')
        handle.write(b'{"op": "open_handoff", "key": "y", "identity": [1, 2]}\n')
    state = HandoffState()
    again = JournalledHandoffQueue(state=state, path=path)
    assert again.skipped == 3
    assert state.opened == {done.value: _who(1)}


# --- L3 ---


def test_a_symlinked_journal_or_audit_log_is_never_written_through(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.jsonl"
    target.write_text("")
    journal, audit = tmp_path / "handoffs.jsonl", tmp_path / "audit.jsonl"
    os.symlink(target, journal)
    os.symlink(target, audit)
    with pytest.raises(OSError):
        JournalledHandoffQueue(state=HandoffState(), path=journal)
    with pytest.raises(OSError):
        JsonlAuditSink(audit).append({"action": "x"})
    assert target.read_text() == ""


# --- L4 ---


def test_two_processes_on_one_journal_never_give_out_one_reference(tmp_path: Path) -> None:
    path = tmp_path / "handoffs.jsonl"
    one = JournalledHandoffQueue(state=HandoffState(), path=path)
    two = JournalledHandoffQueue(state=HandoffState(), path=path)
    a = one.open_handoff(idempotency_key="a" * 24, identity=_who(1))
    b = two.open_handoff(idempotency_key="b" * 24, identity=_who(2))
    c = one.open_handoff(idempotency_key="c" * 24, identity=_who(3))
    assert isinstance(a, Ok) and isinstance(b, Ok) and isinstance(c, Ok)
    assert len({a.value, b.value, c.value}) == 3
    state = HandoffState()
    restarted = JournalledHandoffQueue(state=state, path=path)
    assert restarted.skipped == 0
    assert state.opened == {a.value: _who(1), b.value: _who(2), c.value: _who(3)}


# --- L5 ---


def test_the_open_streams_are_capped(store_on: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "_open_streams", {})
    for _ in range(routes.MAX_STREAMS):
        assert routes._admit() is not None
    reply = TestClient(app).get(routes.STREAM_PATH)
    assert reply.status_code == 503
    assert reply.json() == routes.BUSY
    assert reply.json()["errorCategory"] == "transient" and reply.json()["isRetryable"] is True


def test_a_stream_is_counted_from_admission_and_a_lost_place_expires(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """N4: a burst cannot pass the cap together, and a stream whose body never ran (the client left
    first) does not hold its place for ever."""
    monkeypatch.setattr(routes, "_open_streams", {})
    tokens = [routes._admit() for _ in range(routes.MAX_STREAMS)]
    assert all(t is not None for t in tokens)
    assert routes._admit() is None
    stale = tokens[0]
    at, started = routes._open_streams[stale]
    routes._open_streams[stale] = (at - routes.STREAM_SECONDS - 10, started)
    assert routes._admit() is not None


def test_the_pytest_guard_holds_for_the_whole_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """N2: collection imports the app before any test runs, when PYTEST_CURRENT_TEST is unset."""
    monkeypatch.delenv(demo_store.UNDER_PYTEST, raising=False)
    assert demo_store.under_pytest()
    outside = Path.home() / "northwind-demo-store-never-in-a-test"
    assert demo_store.refused_reason(outside) == "outside the temp directory under pytest"


def test_n9_only_a_stream_that_never_started_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    """The second re-review's N9: a running stream that stopped reading keeps its place."""
    monkeypatch.setattr(routes, "_open_streams", {})
    tokens = [routes._admit() for _ in range(routes.MAX_STREAMS)]
    assert all(t is not None for t in tokens)
    long_ago = routes.STREAM_SECONDS + 10
    started, unstarted = tokens[0], tokens[1]
    routes._started(started)
    for token in (started, unstarted):
        routes._open_streams[token] = (
            routes._open_streams[token][0] - long_ago,
            *routes._open_streams[token][1:],
        )
    assert routes._admit() is not None  # the unstarted place expired
    assert started in routes._open_streams
    assert routes._admit() is None  # the started one did not
