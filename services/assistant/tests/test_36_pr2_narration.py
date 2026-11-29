"""Row #36 PR 2 (the advisor's re-look, 2026-11-28, MUST 1): text from a model step that ends in a
tool call never reaches the shopper; only the final step is the answer.

Seen live: "Newest is O000418." before `get_order`, and "One line, condition not stated. Evaluate
with not_stated." before the return answer. The prompt alone did not stop it, so `run_turn` holds
a step's text until the step ends: dropped if it ends in `tool_use`, sent if it ends the turn. Text
past `HOLD_CHARS` streams as before, and if its step still ends in a tool call it is reset.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_assistant.turn import HOLD_CHARS, Reset, TextDelta, TurnEvent, stream_answer
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM, blocks_sse
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("SA-01")

USAGE = {"input_tokens": 10, "output_tokens": 5}


class One:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")]


def text_then_tool(llm: ScriptedLLM, text: str, n: int = 1) -> None:
    blocks: list[dict[str, Any]] = [
        {"type": "text", "chunks": [text[i : i + 40] for i in range(0, len(text), 40)]},
        {"type": "tool_use", "id": f"toolu_{n}", "name": ALLOWED_TOOL, "input": {"query": "wash"}},
    ]
    llm.reply_raw(
        200, blocks_sse("scripted", blocks, "tool_use", USAGE, f"msg_{n}"), "text/event-stream"
    )


def run(llm: ScriptedLLM, root: Path) -> list[TurnEvent]:
    runtime = agent_runtime(base_url=llm.url, root=root)
    with serve_retriever(One(), Caller) as (url, _):

        async def go() -> list[TurnEvent]:
            return [
                e
                async for e in stream_answer(
                    "How do I wash it?", Caller(region="US"), RagEndpoint(url, KEY), runtime
                )
            ]

        return asyncio.run(go())


def sent(events: list[TurnEvent]) -> str:
    return "".join(e.text for e in events if isinstance(e, TextDelta))


def shown(events: list[TurnEvent]) -> str:
    text = ""
    for event in events:
        if isinstance(event, Reset):
            text = ""
        elif isinstance(event, TextDelta):
            text += event.text
    return text


@pytest.mark.parametrize(
    "narration",
    ["Newest is O000418.", "One line, condition not stated. Evaluate with not_stated."],
)
def test_text_before_a_tool_call_is_never_sent(narration: str, tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        text_then_tool(llm, narration)
        llm.reply_stream("Wash it ", "cold [FAQ-001].")
        events = run(llm, tmp_path)
    assert narration not in sent(events)  # never sent, not only reset
    assert shown(events) == "Wash it cold [FAQ-001]."


def test_two_narrating_steps_then_the_answer(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        text_then_tool(llm, "Checking the guide.", 1)
        text_then_tool(llm, "Now the policy.", 2)
        llm.reply_stream("Wash it cold [FAQ-001].")
        events = run(llm, tmp_path)
    assert "Checking" not in sent(events) and "policy" not in sent(events)
    assert shown(events) == "Wash it cold [FAQ-001]."


def test_long_text_before_a_tool_call_is_reset(tmp_path: Path) -> None:
    long = "This step writes a lot before it calls a tool. " * ((HOLD_CHARS // 40) + 2)
    with ScriptedLLM() as llm:
        text_then_tool(llm, long)
        llm.reply_stream("Wash it cold [FAQ-001].")
        events = run(llm, tmp_path)
    assert shown(events) == "Wash it cold [FAQ-001]."
    assert any(isinstance(e, Reset) for e in events)


def test_the_hold_is_short() -> None:
    """The user's approval (2026-11-28): about 150-200 characters, plus the 0.5 s quiet."""
    assert 150 <= HOLD_CHARS <= 200


def test_a_final_answer_is_sent_whole(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply_stream("Wash it ", "cold ", "[FAQ-001].")
        events = run(llm, tmp_path)
    assert shown(events) == sent(events) == "Wash it cold [FAQ-001]."
