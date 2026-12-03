"""OPS-1 part 2, the user's live look (2026-12-03), item 1: a live question was labelled as replay
("Recorded cost", "Replay timing", "replay spends nothing", the list blurb), because the labels came
from the gateway's own LLM_MODE when the console was read, not from how the trace's calls were
served.

The fix (the user's choice, "ask the proxy"): at each trace's start the gateway asks the proxy its
calls go to, once (`GET /_northwind/mode`), and stores `served` on the trace's start event:
live, replay or unknown. Labels come only from that stored field. A proxy that does not answer, or
answers anything but live or replay (record mixes both; a scripted server is neither), is unknown,
never replay. A trace with no model call has no `served` label at all.

DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from northwind_gateway import demo_store, live_trace
from northwind_gateway.app import app
from northwind_gateway.staff import live
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_llm_replay import proxy as replay_proxy
from northwind_llm_replay.proxy import ProxyConfig, RunningProxy
from northwind_llm_replay.scripted import ScriptedLLM

pytestmark = pytest.mark.req("OPS-1")


@pytest.fixture
def store_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    demo_store.reset()
    yield root
    demo_store.reset()


def _closed_port_url() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}"


def _ev(kind: str, seq: int = 0, **fields: Any) -> dict[str, Any]:
    return {"trace": "tr-abcdefghijkl", "seq": seq, "t_ms": seq * 10, "kind": kind, **fields}


def _chat(served: Any = None, *, model: bool = True) -> dict[str, Any]:
    start = _ev(
        "start",
        0,
        node="shopper-chat",
        entry="shopper-chat",
        at="2026-12-03T10:00:00Z",
        **({} if served is None else {"served": served}),
    )
    events = [start]
    if model:
        events += [
            _ev("model_start", 1, node="shopper-assistant", label="Model call"),
            _ev("usage", 2, calls=[{"label": "assistant", "cost_usd": 0.02}], cost_usd=0.02),
        ]
    events.append(_ev("end", 3, outcome="ok", total_ms=30))
    [one] = live.assemble(events)
    return one


def test_the_gateway_asks_the_proxys_own_path() -> None:
    assert live_trace.MODE_PATH == replay_proxy.MODE_PATH


@pytest.mark.parametrize("mode", ["replay", "live"])
def test_a_proxy_that_answers_live_or_replay_is_stored_as_that(
    store_on: Path, tmp_path: Path, mode: str
) -> None:
    cfg = ProxyConfig(mode=mode, suite="t", cassette_root=tmp_path / "cassettes")
    with RunningProxy(cfg) as running:
        assert asyncio.run(live_trace.served(running.url)) == mode


def test_record_mode_a_scripted_server_and_a_silent_proxy_are_unknown_never_replay(
    store_on: Path, tmp_path: Path
) -> None:
    cfg = ProxyConfig(mode="record", suite="t", cassette_root=tmp_path / "cassettes")
    with RunningProxy(cfg) as running:
        assert asyncio.run(live_trace.served(running.url)) == live_trace.UNKNOWN
    with ScriptedLLM() as llm:
        assert asyncio.run(live_trace.served(llm.url)) == live_trace.UNKNOWN
        assert llm.requests == []
    assert asyncio.run(live_trace.served(_closed_port_url())) == live_trace.UNKNOWN


def test_with_the_console_off_nothing_is_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(DEMO_STAFF_ENV, raising=False)
    demo_store.reset()
    try:
        with ScriptedLLM() as llm:
            assert asyncio.run(live_trace.served(llm.url)) is None
    finally:
        demo_store.reset()


@pytest.mark.parametrize(
    ("stored", "label"),
    [
        ("live", "live"),
        ("replay", "replay"),
        ("unknown", "unknown"),
        (None, "unknown"),
        ("x", "unknown"),
    ],
)
def test_labels_come_from_the_stored_field_never_from_llm_mode(
    monkeypatch: pytest.MonkeyPatch, stored: Any, label: str
) -> None:
    for env in (None, "live", "replay"):
        if env is None:
            monkeypatch.delenv("LLM_MODE", raising=False)
        else:
            monkeypatch.setenv("LLM_MODE", env)
        one = _chat(stored)
        assert one["served"] == label
        assert "recorded" not in (one["usage"] or {}) and "replay" not in one["timing"]


def test_a_trace_with_no_model_call_is_served_no_model_never_null() -> None:
    """The user's checkout look, item 6 (2026-12-03): "No model call", whatever the proxy said."""
    assert _chat("replay", model=False)["served"] == "no_model"
    assert _chat("live", model=False)["served"] == "no_model"


def test_the_traces_view_has_no_process_wide_live_flag(store_on: Path) -> None:
    """The list blurb is worked out from the traces present (the portal), not from LLM_MODE."""
    assert "live" not in TestClient(app).get("/api/staff/traces").json()
