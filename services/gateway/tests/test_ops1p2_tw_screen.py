"""OPS-1 part 2, adversarial (test-writer): every string leaving `/api/staff` is screened, whatever
store field it started in (hard rules 1, 4 and 7; decision 0029 §8, plan ground rule 5).

The author's tests plant one card number in one step label. These plant card numbers in the
forms the card check is built for (plain, spaced, dashed, dotted, full-width), key-shaped secrets
and an internal-only canary, in every text field a trace event carries and in the fields the
stream forwards (the trace ID and the entry included, which a damaged or hand-edited store line
could fill with anything), and read them back through both `GET /api/staff/traces` and
`GET /api/staff/stream`. DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_gateway import demo_store
from northwind_gateway.app import app
from northwind_gateway.staff import routes, screen
from northwind_gateway.staff.flag import DEMO_STAFF_ENV

pytestmark = pytest.mark.req("OPS-1")

FULLWIDTH = "".join(chr(0xFF10 + int(c)) for c in "4242424242424242")
CARDS = [
    "4242424242424242",
    "4242 4242 4242 4242",
    "4242-4242-4242-4242",
    "4242.4242.4242.4242",
    FULLWIDTH,
    "４２４２ ４２４２ ４２４２ ４２４２",
    "4242\n4242\n4242\n4242",
    "my card is 4242 4242 4242 4242 thanks",
]
SECRETS = [
    "sk-ant-api03-abcdefghijklmnop",
    "sk-abcdefghijklmnopqrstuvwxyz",
    "Bearer abcdefghijklmnop1234567890",
    "x-api-key: abcd1234efgh5678",
]


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    monkeypatch.setattr(routes, "STREAM_SECONDS", 0.4)
    monkeypatch.setattr(routes, "POLL_SECONDS", 0.05)
    demo_store.reset()
    yield root
    demo_store.reset()


def _write(*events: dict[str, Any]) -> None:
    """Appended as bytes, as a person editing the file by hand would: the sink itself now withholds
    card data before it writes (the user's stop-9 decision), so only lines put in the file by
    other means test the console's own screen."""
    store = demo_store.demo_store()
    assert store is not None
    store.root.mkdir(parents=True, exist_ok=True)
    with store.traces.path.open("ab") as handle:
        handle.write("".join(json.dumps(event) + "\n" for event in events).encode())


def _trace_with(bad: str, tid: str = "tr-abcdefghijkl") -> list[dict[str, Any]]:
    """One chat trace with `bad` in every text field an event can carry."""
    base = {"trace": tid, "t_ms": 1}
    return [
        {
            **base,
            "seq": 0,
            "kind": "start",
            "node": "shopper-chat",
            "entry": "shopper-chat",
            "at": "2026-12-03T10:00:00Z",
        },
        {**base, "seq": 1, "kind": "message", "text": bad},
        {**base, "seq": 2, "kind": "step", "node": "northwind-rag", "label": bad, "ref": bad},
        {
            **base,
            "seq": 3,
            "kind": "search",
            "node": "northwind-rag",
            "first": True,
            "ok": True,
            "sources": [{"id": bad, "type": bad, "text": f"{bad}\n\n{bad}"}],
        },
        {**base, "seq": 4, "kind": "result", "node": "shopper-assistant", "denials": [bad]},
        {**base, "seq": 5, "kind": "cited", "node": "answer", "label": bad, "ids": [bad]},
        {
            **base,
            "seq": 6,
            "kind": "usage",
            "calls": [{"label": bad, "model": bad, "cost_usd": 0.0}],
            "cost_usd": 0.0,
        },
        {**base, "seq": 7, "kind": "answer_text", "text": bad},
        {**base, "seq": 8, "kind": "end", "outcome": "ok", "code": bad, "refs": [bad]},
    ]


def _sse_text(client: TestClient) -> str:
    reply = client.get(f"{routes.STREAM_PATH}?offset=0")
    assert reply.status_code == 200
    return reply.text


def _seen_in(body: str, bad: str) -> bool:
    """The string, raw or as the JSON that carries it, appears in the body."""
    plain = bad.strip()
    return (
        plain in body
        or json.dumps(bad)[1:-1] in body
        or json.dumps(bad, ensure_ascii=False)[1:-1] in body
    )


@pytest.mark.parametrize("bad", CARDS, ids=[f"card{i}" for i in range(len(CARDS))])
def test_a_card_number_in_any_trace_field_never_leaves_the_traces_view(
    store_on: Path, bad: str
) -> None:
    _write(*_trace_with(bad))
    client = TestClient(app)
    body = client.get("/api/staff/traces").text
    assert not _seen_in(body, bad), body
    assert "4242" not in body and "４２４２" not in body


@pytest.mark.parametrize("bad", CARDS, ids=[f"card{i}" for i in range(len(CARDS))])
def test_a_card_number_in_a_streamed_field_never_leaves_the_stream(
    store_on: Path, bad: str
) -> None:
    events = _trace_with(bad)
    _write(*events)
    text = _sse_text(TestClient(app))
    assert "4242" not in text and "４２４２" not in text, text


@pytest.mark.parametrize("bad", SECRETS, ids=[f"secret{i}" for i in range(len(SECRETS))])
def test_a_key_shaped_secret_in_any_trace_field_never_leaves_either_route(
    store_on: Path, bad: str
) -> None:
    _write(*_trace_with(bad))
    client = TestClient(app)
    for body in (client.get("/api/staff/traces").text, _sse_text(client)):
        assert "abcdefghijklmnop" not in body and "abcd1234efgh5678" not in body, body


def test_an_internal_only_canary_in_any_trace_field_never_leaves_either_route(
    store_on: Path,
) -> None:
    canary = sorted(screen.canaries())[0]
    _write(*_trace_with(f"see {canary} here"))
    client = TestClient(app)
    for body in (client.get("/api/staff/traces").text, _sse_text(client)):
        assert canary not in body, body


@pytest.mark.parametrize(
    "field", ["trace", "entry", "node", "outcome"], ids=["trace-id", "entry", "node", "outcome"]
)
def test_a_card_in_the_ids_the_stream_forwards_is_withheld(store_on: Path, field: str) -> None:
    """The stream sends each event's trace ID, entry, step and outcome as stored. A line a person
    edited by hand (the store is theirs to edit) may put anything there."""
    card = "4242424242424242"
    tid = card if field == "trace" else "tr-abcdefghijkl"
    entry = f"shopper-chat {card}" if field == "entry" else "shopper-chat"
    node = card if field == "node" else "northwind-rag"
    outcome = card if field == "outcome" else "ok"
    base = {"trace": tid, "t_ms": 1}
    _write(
        {**base, "seq": 0, "kind": "start", "entry": entry, "at": "2026-12-03T10:00:00Z"},
        {**base, "seq": 1, "kind": "step", "node": node, "label": "x"},
        {**base, "seq": 2, "kind": "end", "outcome": outcome},
    )
    client = TestClient(app)
    assert card not in _sse_text(client)
    assert card not in client.get("/api/staff/traces").text


def test_screened_text_is_withheld_not_blanked_so_staff_can_see_something_was_there(
    store_on: Path,
) -> None:
    _write(*_trace_with("4242 4242 4242 4242"))
    [one] = TestClient(app).get("/api/staff/traces").json()["traces"]
    assert one["message"] == screen.CARD_WITHHELD
    assert one["answer"] == screen.CARD_WITHHELD
