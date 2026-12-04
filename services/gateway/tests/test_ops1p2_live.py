"""OPS-1 part 2 (decision 0029 §1, §5, §8): the console's live traces, end to end through the app.

- The chat notice and the keeping of chat text are one switch (`capture_on`): the notice answers
  exactly when a demo store is open, and is otherwise the unknown-path 404.
- A chat turn becomes one trace: the message after the card check, the answer as shown, its steps in
  order. A message refused for card data keeps only that it was refused, never its text.
- `GET /api/staff/traces` and `GET /api/staff/stream` read the store; both screen what they send,
  and the stream answers 409 with no store and 404 with the console off.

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
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_common.llm import agent_runtime
from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.chat import ChatServices, chat_services
from northwind_gateway.demo_notice import NOTICE, NOTICE_PATH
from northwind_gateway.staff import routes
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_gateway.staff.screen import CARD_WITHHELD
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("OPS-1")

CARD = "4242" * 4  # a synthetic test card
UNKNOWN = "/api/no-such-path-anywhere"
SOURCE = RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")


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


def _stored(root: Path) -> list[dict[str, Any]]:
    path = root / demo_store.TRACES
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _sse(text: str) -> list[tuple[str, Any]]:
    out = []
    for frame in text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in frame.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines["data"])))
    return out


# --- the notice and capture are one switch ------------------------------------------------------


def test_the_notice_shows_exactly_when_chat_text_is_kept(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    reply = client.get(NOTICE_PATH)
    assert reply.status_code == 200 and reply.json() == {"notice": NOTICE}
    assert reply.headers["cache-control"] == "no-store"
    llm.reply_stream("Wash it cold [FAQ-001].")
    client.post("/api/chat", json={"message": "How do I wash it?"})
    assert any(e.get("text") == "How do I wash it?" for e in _stored(store_on))


@pytest.mark.parametrize("flag", [None, "1"])
def test_without_a_store_there_is_no_notice_and_nothing_is_kept(
    flag: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    chat_llm: tuple[ScriptedLLM, TestClient],
) -> None:
    """Off, or on with no store (under pytest, no DEMO_STORE_DIR): 200 with no notice, the same
    answer both ways. Not a 404: the portal reads it on every page load, and a 404 is a console
    error on each one (PR #69's e2e). Not cached, so a switch shows on the next load."""
    llm, client = chat_llm
    if flag is None:
        monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    else:
        monkeypatch.setenv(DEMO_STAFF_ENV, flag)
    monkeypatch.delenv(demo_store.DEMO_STORE_ENV, raising=False)
    demo_store.reset()
    reply = client.get(NOTICE_PATH)
    assert reply.status_code == 200 and reply.json() == {"notice": None}
    assert reply.headers["cache-control"] == "no-store"
    llm.reply_stream("Wash it cold [FAQ-001].")
    assert client.post("/api/chat", json={"message": "How do I wash it?"}).status_code == 200
    assert not any(tmp_path.rglob(demo_store.TRACES))


# --- a chat turn is one trace -------------------------------------------------------------------


def test_a_chat_turn_is_one_trace_with_its_text_and_steps(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    llm.reply_tool_use(ALLOWED_TOOL, {"query": "wash"})
    llm.reply_stream("Wash it ", "cold [FAQ-001].")
    client.post("/api/chat", json={"message": "How do I wash it?"})

    view = client.get("/api/staff/traces").json()
    assert view["available"] is True
    [chat] = view["traces"]
    assert chat["entry"] == "shopper-chat" and chat["complete"] and chat["outcome"] == "ok"
    assert chat["message"] == "How do I wash it?"
    assert chat["answer"] == "Wash it cold [FAQ-001]."
    assert chat["no_ai"] is False
    nodes = [s["node"] for s in chat["steps"]]
    assert nodes[0] == "shopper-chat"
    assert "northwind-rag" in nodes
    times = [s["t_ms"] for s in chat["steps"]]
    assert times == sorted(times)
    assert chat["timing"]["first_word_ms"] is not None and chat["usage"] is not None
    # The user's live look, item 1: the trace says how its calls were served, as the turn's own
    # proxy answered at its start. A scripted canned model is neither live nor replay.
    assert chat["served"] == "unknown"
    [start] = [e for e in _stored(store_on) if e.get("kind") == "start"]
    assert start["served"] == "unknown"
    assert all(r["path"].endswith("/v1/messages") for r in llm.requests)
    assert "why" not in chat  # "Why this answer" removed (the user's decision, 2026-12-03)
    states = {g["key"]: g["state"] for g in chat["guardrails"]}
    assert states["card"] == "passed" and states["check:marker"] == "passed"
    events = _stored(store_on)
    assert len({e["trace"] for e in events}) == 1


def test_a_message_refused_for_card_data_keeps_no_text(
    store_on: Path, chat_llm: tuple[ScriptedLLM, TestClient]
) -> None:
    llm, client = chat_llm
    reply = client.post("/api/chat", json={"message": f"my card is {CARD}"})
    assert reply.status_code == 422
    assert llm.requests == []
    raw = (store_on / demo_store.TRACES).read_text(encoding="utf-8")
    assert CARD not in raw and "my card is" not in raw
    [refused] = client.get("/api/staff/traces").json()["traces"]
    assert refused["outcome"] == "refused" and refused["message"] is None
    [card] = [g for g in refused["guardrails"] if g["key"] == "card"]
    assert card["state"] == "fired"


# --- the traces view and the stream -------------------------------------------------------------


def _plant(root: Path, label: str) -> None:
    """Appended to the file as bytes: the sink checks every line before it writes it and withholds
    card data itself (security review M1, the user's stop-9 decision), so only a line put in the
    file by other means can test the view's own screen."""
    import json

    store = demo_store.demo_store()
    assert store is not None
    tid = "tr-plantedplant"
    events: list[dict[str, Any]] = [
        {
            "kind": "start",
            "node": "shopper-chat",
            "entry": "shopper-chat",
            "at": "2026-12-03T10:00:00Z",
        },
        {"kind": "step", "node": "northwind-rag", "label": label},
        {"kind": "end", "outcome": "ok", "total_ms": 0},
    ]
    lines = [{"trace": tid, "seq": seq, "t_ms": 0, **event} for seq, event in enumerate(events)]
    with store.traces.path.open("ab") as handle:
        handle.write("".join(json.dumps(line) + "\n" for line in lines).encode())


def test_the_traces_view_screens_what_the_store_holds(store_on: Path) -> None:
    _plant(store_on, f"card {CARD} here")
    body = TestClient(app).get("/api/staff/traces").text
    assert CARD not in body and CARD_WITHHELD in body


def test_the_stream_sends_each_new_event_as_its_map_step_screened(
    store_on: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "STREAM_SECONDS", 0.5)
    monkeypatch.setattr(routes, "POLL_SECONDS", 0.05)
    _plant(store_on, f"card {CARD} here")
    reply = TestClient(app).get(f"{routes.STREAM_PATH}?offset=0")
    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("text/event-stream")
    assert reply.headers["cache-control"] == "no-store"
    assert CARD not in reply.text
    frames = _sse(reply.text)
    assert frames[0][0] == "hello" and frames[-1][0] == "bye"
    items = [i for name, data in frames if name == "trace" for i in data["events"]]
    assert [i["kind"] for i in items] == ["start", "step", "end"]
    assert [i["seq"] for i in items] == [0, 1, 2]
    assert items[0]["step"]["node"] == "shopper-chat"
    assert items[1]["step"] == {
        "node": "northwind-rag",
        "label": CARD_WITHHELD,
        "status": "ok",
        "ai": False,
    }
    assert items[2]["outcome"] == "ok"
    assert frames[-1][1]["offset"] == (store_on / demo_store.TRACES).stat().st_size


def test_the_stream_starts_at_the_end_when_given_no_offset(
    store_on: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "STREAM_SECONDS", 0.2)
    monkeypatch.setattr(routes, "POLL_SECONDS", 0.05)
    _plant(store_on, "old")
    frames = _sse(TestClient(app).get(routes.STREAM_PATH).text)
    assert [name for name, _ in frames] == ["hello", "bye"]


def test_the_stream_with_no_store_is_a_409_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.delenv(demo_store.DEMO_STORE_ENV, raising=False)
    demo_store.reset()
    reply = TestClient(app).get(routes.STREAM_PATH)
    assert reply.status_code == 409
    assert reply.json() == routes.NO_STORE_ENVELOPE
    traces = TestClient(app).get("/api/staff/traces").json()
    assert traces == {"available": False, "traces": []}
