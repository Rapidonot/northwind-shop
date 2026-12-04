"""OPS-1 part 2, adversarial (test-writer): Talk to a person, real route and real desk,
with the console on (decision 0029 §3, §11).

- A button press has no trigger step and no trigger guardrail; a matched message does.
- Every handoff request's trace ends: a repeat (the desk builds nothing for a known shopper) and a
  refusal must not stay "running" on the console forever.
- A handoff's reference, its idempotency, its opened time and its Care step survive a restart of
  the gateway, and a journal line from before times were kept shows no time, never a guessed one.

A scripted model, so no spend. DEMO_STORE_DIR is always `tmp_path`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from northwind_assistant.caller import Caller
from northwind_backend.agents.care import SUMMARY_TOOL_NAME
from northwind_common import mcp_token
from northwind_common.llm import agent_runtime
from northwind_gateway import demo_store
from northwind_gateway import handoff as handoff_module
from northwind_gateway.app import app
from northwind_gateway.handoff import cart_reader, handoff_desk
from northwind_gateway.settings import shopper_caller
from northwind_gateway.staff.flag import DEMO_STAFF_ENV
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_catalog import testing as catalog_testing

pytestmark = pytest.mark.req("OPS-1")

SESSION = "0123456789abcdef0123456789abcdef"
SUMMARY = "The shopper wants a person to help choose between two jackets."
BUTTON = {"turns": [], "trigger": "button"}
MESSAGE = {"turns": [], "trigger": "message"}


class NoCart:
    async def read(self, caller: Caller) -> Any:
        return None


@pytest.fixture
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[ScriptedLLM, Path]]:
    root = tmp_path / "store"
    monkeypatch.setenv(DEMO_STAFF_ENV, "1")
    monkeypatch.setenv(demo_store.DEMO_STORE_ENV, str(root))
    monkeypatch.setenv(mcp_token.KEY_ENV, catalog_testing.KEY.decode())
    with ScriptedLLM() as llm:
        monkeypatch.setattr(
            handoff_module, "agent_runtime", lambda: agent_runtime(base_url=llm.url, root=tmp_path)
        )
        app.dependency_overrides[cart_reader] = lambda: NoCart()
        app.dependency_overrides[shopper_caller] = lambda: Caller(region="US", session=SESSION)
        _restart(monkeypatch)
        try:
            yield llm, root
        finally:
            app.dependency_overrides.clear()
            handoff_desk.cache_clear()
            demo_store.reset()


def _restart(monkeypatch: pytest.MonkeyPatch) -> None:
    """A new gateway process: nothing opened, the store and the desk built again from disk."""
    handoff_desk.cache_clear()
    monkeypatch.setattr(handoff_module, "_stores", None)
    monkeypatch.setattr(handoff_module, "_queue", None)
    demo_store.reset()


def _script_care(llm: ScriptedLLM) -> None:
    llm.reply_tool_use(SUMMARY_TOOL_NAME, {"summary": SUMMARY}, tool_id="toolu_s1")
    llm.reply("Done.")


def _run(work: Callable[[httpx.AsyncClient], Coroutine[Any, Any, Any]]) -> Any:
    async def go() -> Any:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            result = await work(client)
            await handoff_desk().settle()
            return result

    return asyncio.run(go())


def _post(body: dict[str, Any]) -> Any:
    async def work(c: httpx.AsyncClient) -> httpx.Response:
        return await c.post("/api/handoff", json=body)

    return _run(work)


def _get(path: str) -> Any:
    async def work(c: httpx.AsyncClient) -> httpx.Response:
        return await c.get(path)

    return _run(work)


def _handoff_traces() -> list[dict[str, Any]]:
    view = _get("/api/staff/traces").json()
    return [t for t in view["traces"] if t["entry"] == "talk-to-person"]


def test_a_button_press_has_no_trigger_step_and_no_trigger_guardrail(
    desk: tuple[ScriptedLLM, Path],
) -> None:
    llm, _ = desk
    _script_care(llm)
    assert _post(BUTTON).status_code == 202
    [trace] = _handoff_traces()
    nodes = [s["node"] for s in trace["steps"]]
    assert "handoff-trigger" not in nodes
    assert nodes[0] == "talk-to-person" and "handoff-desk" in nodes and "case-queue" in nodes
    assert [g["key"] for g in trace["guardrails"]] == ["card"]
    assert trace["outcome"] == "escalated" and trace["complete"] is True


def test_a_matched_message_shows_the_trigger_guardrail_as_fired(
    desk: tuple[ScriptedLLM, Path],
) -> None:
    llm, _ = desk
    _script_care(llm)
    assert _post(MESSAGE).status_code == 202
    [trace] = _handoff_traces()
    states = {g["key"]: g["state"] for g in trace["guardrails"]}
    assert states == {"card": "passed", "handoff_trigger": "fired"}


def test_a_repeat_request_ends_its_trace_too(desk: tuple[ScriptedLLM, Path]) -> None:
    """The desk builds nothing for a known shopper, so nothing else ends the second trace: it must
    not stay "running" on the console for ever."""
    llm, _ = desk
    _script_care(llm)
    first = _post(BUTTON)
    second = _post(BUTTON)
    assert first.status_code == second.status_code == 202
    assert (
        second.json()["repeat"] is True and second.json()["reference"] == first.json()["reference"]
    )
    traces = _handoff_traces()
    assert len(traces) == 2
    running = [t["id"] for t in traces if not t["complete"]]
    assert running == [], f"traces left running: {running}"


def test_a_refused_open_ends_its_trace(
    desk: tuple[ScriptedLLM, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the desk is full it opens nothing and no case step runs: the trace still has an end."""
    llm, _ = desk
    real = handoff_desk()
    monkeypatch.setattr(real, "_max_open", 0, raising=False)
    _script_care(llm)
    reply = _post(BUTTON)
    if reply.status_code == 202:
        pytest.fail("the full desk still opened a handoff: the test cannot reach the refusal")
    [trace] = _handoff_traces()
    assert trace["complete"] is True


def test_the_reference_the_time_and_the_repeat_survive_a_restart(
    desk: tuple[ScriptedLLM, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    llm, root = desk
    _script_care(llm)
    first = _post(BUTTON).json()
    [before] = _get("/api/staff/handoffs").json()["handoffs"]
    assert before["status"] == "queued" and before["time"]

    _restart(monkeypatch)
    [after] = _get("/api/staff/handoffs").json()["handoffs"]
    assert after == before  # the same row, summary and opened time included

    back = _post(BUTTON).json()  # the returning shopper
    assert back["reference"] == first["reference"] and back["repeat"] is True
    assert len(_get("/api/staff/handoffs").json()["handoffs"]) == 1
    journal = (root / demo_store.HANDOFFS).read_text("utf-8").splitlines()
    assert len(journal) == 2  # the open and the case; the repeat added nothing


def test_a_journal_line_with_no_time_shows_no_time_never_a_guessed_one(
    desk: tuple[ScriptedLLM, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    llm, root = desk
    _script_care(llm)
    _post(BUTTON)
    path = root / demo_store.HANDOFFS
    lines = [json.loads(x) for x in path.read_text("utf-8").splitlines()]
    for line in lines:
        line.pop("at", None)
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    _restart(monkeypatch)
    [row] = _get("/api/staff/handoffs").json()["handoffs"]
    assert row["time"] is None and row["status"] == "queued"
