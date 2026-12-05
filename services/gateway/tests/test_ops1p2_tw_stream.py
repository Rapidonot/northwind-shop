"""OPS-1 part 2, adversarial (test-writer): the live stream, `GET /api/staff/stream` (0029 §3,
plan item 3, criterion P3).

- Guard: every method on the stream path, and a trailing slash, is the unknown-path 404 with the
  console off; with it on only GET answers.
- Fail closed: with the screen unable to run, the stream and the traces view send nothing.
- Order and offsets: events written while the stream is open arrive once, in order, with a step
  whose entry came from a start the stream did not see being written; a line cut by a write in
  progress is sent whole when it completes; an offset from before a purge does not stall it.

DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_common import trace
from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.staff import routes, screen
from northwind_gateway.staff.flag import DEMO_STAFF_ENV

pytestmark = pytest.mark.req("OPS-1")

UNKNOWN = "/api/no-such-path-anywhere"


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    monkeypatch.setattr(routes, "STREAM_SECONDS", 1.0)
    monkeypatch.setattr(routes, "POLL_SECONDS", 0.05)
    demo_store.reset()
    yield root
    demo_store.reset()


def _frames(text: str) -> list[tuple[str, Any]]:
    out = []
    for frame in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


def _items(text: str) -> list[dict[str, Any]]:
    return [i for name, data in _frames(text) if name == "trace" for i in data["events"]]


def _later(delay: float, work: Any) -> threading.Thread:
    def run() -> None:
        time.sleep(delay)
        work()

    thread = threading.Thread(target=run)
    thread.start()
    return thread


def _ev(tid: str, seq: int, kind: str, **fields: Any) -> dict[str, Any]:
    return {"trace": tid, "seq": seq, "t_ms": seq, "kind": kind, **fields}


# --- the guard ---


@pytest.mark.parametrize("method", routes.ALL_METHODS)
@pytest.mark.parametrize("path", [routes.STREAM_PATH, f"{routes.STREAM_PATH}/", "/api/staff/"])
def test_with_the_console_off_every_method_on_the_stream_is_the_unknown_path_404(
    monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    client = TestClient(app)
    reply = client.request(method, f"{path}?offset=0")
    unknown = client.request(method, UNKNOWN)
    assert reply.status_code == 404 and reply.content == unknown.content


@pytest.mark.parametrize("method", [m for m in routes.ALL_METHODS if m != "GET"])
def test_with_the_console_on_only_get_reaches_the_stream(store_on: Path, method: str) -> None:
    client = TestClient(app)
    reply = client.request(method, routes.STREAM_PATH)
    assert reply.status_code == 404 and reply.content == client.request(method, UNKNOWN).content


def test_a_trailing_slash_on_the_stream_is_not_a_redirect_with_the_console_on(
    store_on: Path,
) -> None:
    reply = TestClient(app).get(f"{routes.STREAM_PATH}/", follow_redirects=False)
    assert reply.status_code == 404


# --- fail closed ---


def test_with_the_screen_unable_to_run_the_stream_and_the_traces_view_send_nothing(
    store_on: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = demo_store.demo_store()
    assert store is not None
    with trace.tracing("shopper-chat", store.traces) as current:
        assert current is not None
        current.emit("step", node="northwind-rag", label="a visible label")
    monkeypatch.setattr(screen, "ANSWER_KEY", tmp_path / "missing.json")
    client = TestClient(app)
    for path in (f"{routes.STREAM_PATH}?offset=0", "/api/staff/traces"):
        reply = client.get(path)
        assert reply.status_code == 503, path
        assert "a visible label" not in reply.text
        assert reply.json() == routes.UNAVAILABLE


# --- order and offsets ---


def test_events_written_while_open_arrive_once_in_order_with_the_entry_seen_at_connect(
    store_on: Path,
) -> None:
    store = demo_store.demo_store()
    assert store is not None
    tid = "tr-abcdefghijkl"
    store.traces.write(_ev(tid, 0, "start", entry="shopper-chat", at="2026-12-03T10:00:00Z"))

    def more() -> None:
        for n in range(1, 6):
            store.traces.write(_ev(tid, n, "step", node="northwind-rag", label=f"s{n}"))
            time.sleep(0.03)
        store.traces.write(_ev(tid, 6, "end", outcome="ok"))

    thread = _later(0.2, more)
    text = TestClient(app).get(routes.STREAM_PATH).text  # from the end: the start is not sent
    thread.join()
    items = _items(text)
    assert [i["seq"] for i in items] == [1, 2, 3, 4, 5, 6]
    assert all(i["entry"] == "shopper-chat" for i in items)
    assert [i["step"]["label"] for i in items if "step" in i] == ["s1", "s2", "s3", "s4", "s5"]
    offsets = [data["offset"] for name, data in _frames(text) if name in {"trace", "bye"}]
    assert offsets == sorted(offsets) and offsets[-1] == store.traces.size()


def test_a_line_cut_by_a_write_in_progress_is_sent_whole_when_it_completes(
    store_on: Path,
) -> None:
    store = demo_store.demo_store()
    assert store is not None
    tid = "tr-abcdefghijkl"
    store.traces.write(_ev(tid, 0, "start", entry="shopper-chat", at="2026-12-03T10:00:00Z"))
    line = (json.dumps(_ev(tid, 1, "step", node="northwind-rag", label="whole")) + "\n").encode()
    half = len(line) // 2

    def cut() -> None:
        with store.traces.path.open("ab") as handle:
            handle.write(line[:half])
        time.sleep(0.3)
        with store.traces.path.open("ab") as handle:
            handle.write(line[half:])

    thread = _later(0.1, cut)
    text = TestClient(app).get(routes.STREAM_PATH).text
    thread.join()
    items = _items(text)
    assert [(i["seq"], i["step"]["label"]) for i in items] == [(1, "whole")]


def test_an_offset_from_before_a_purge_does_not_leave_the_console_deaf(
    store_on: Path,
) -> None:
    """The console reconnects from the last offset it was sent. After `make demo-purge` (and a
    restart) the file is shorter than that offset; events written then must still be delivered."""
    store = demo_store.demo_store()
    assert store is not None
    tid = "tr-abcdefghijkl"
    store.traces.write(_ev(tid, 0, "start", entry="shopper-chat", at="2026-12-03T10:00:00Z"))
    stale = store.traces.size() + 100_000

    def after_purge() -> None:
        store.traces.write(
            _ev("tr-bbbbbbbbbbbb", 0, "start", entry="pay-demo", at="2026-12-03T11:00:00Z")
        )

    thread = _later(0.2, after_purge)
    text = TestClient(app).get(f"{routes.STREAM_PATH}?offset={stale}").text
    thread.join()
    assert [i["trace"] for i in _items(text)] == ["tr-bbbbbbbbbbbb"], _frames(text)


@pytest.mark.parametrize("offset", ["-5", "abc", "1.5", ""])
def test_a_bad_offset_never_streams_a_server_error(store_on: Path, offset: str) -> None:
    reply = TestClient(app, raise_server_exceptions=False).get(
        f"{routes.STREAM_PATH}?offset={offset}"
    )
    assert reply.status_code in {200, 422}
