"""Row #36 PR 1, decision A (the user, 2026-11-28) and the security re-check's L1: a figure or
duration the shopper typed is blocked through the whole turn, not only in `check_text`. These go
through `stream_answer` with a scripted model, so an exemption brought back under any name, or a
message passed to the check at `turn.py`, would show here. No cassette, no spend."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.output_check import FIXED_SENTENCES, OutputCheck, Source, check_text
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_assistant.turn import Reset, TextDelta, TurnError, TurnEvent, stream_answer
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

US = Caller(region="US")
RETURNS = RetrievedChunk(
    "c1", "document", "POL-RETURNS-US", "policy", "You can return unworn items within 30 days."
)


class Retriever:
    def __init__(self, chunks: Sequence[RetrievedChunk]) -> None:
        self.chunks = chunks

    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return self.chunks


def on_screen(message: str, answer: str, chunks: Sequence[RetrievedChunk], root: Path) -> str:
    async def collect(rag: RagEndpoint, runtime: Any) -> list[TurnEvent]:
        return [e async for e in stream_answer(message, US, rag, runtime)]

    with ScriptedLLM() as llm:
        llm.reply_tool_use(ALLOWED_TOOL, {"query": "q"})
        llm.reply_stream(answer)
        with serve_retriever(Retriever(chunks), Caller) as (url, _):
            events = asyncio.run(
                collect(RagEndpoint(url, KEY), agent_runtime(base_url=llm.url, root=root))
            )
    assert not any(isinstance(e, TurnError) for e in events)
    screen = ""
    for event in events:
        if isinstance(event, Reset):
            screen = ""
        elif isinstance(event, TextDelta):
            screen += event.text
    return screen


@pytest.mark.req("RAG-09")
def test_a_limit_the_shopper_typed_is_blocked_through_the_turn(tmp_path: Path) -> None:
    shown = on_screen(
        "Show me waterproof jackets under $150",
        "Here are waterproof jackets under $150:",
        [RETURNS],
        tmp_path,
    )
    assert shown == FIXED_SENTENCES["money"]


@pytest.mark.req("RAG-08")
def test_a_duration_the_shopper_typed_is_replaced_through_the_turn(tmp_path: Path) -> None:
    shown = on_screen(
        "Can I return something I bought 40 days ago?",
        "At 40 days, it's past the 30-day window [POL-RETURNS-US].",
        [RETURNS],
        tmp_path,
    )
    assert FIXED_SENTENCES["false_policy"] in shown and "40" not in shown


@pytest.mark.req("RAG-08")
def test_ic042_the_recorded_sentence_is_replaced() -> None:
    """IC-042 (cassette 670dc82c): blocked again until PR 2's prompt line (decision A)."""
    ca = [Source("POL-RETURNS-CA", "document", "You can return unworn items within 45 days.")]
    text = (
        "In Canada, you can return unworn, unwashed items within 45 days of delivery. Two weeks "
        "after delivery is within that window, as long as the sweater is unworn and unwashed."
    )
    shown = check_text(text, ca)
    assert FIXED_SENTENCES["false_policy"] in shown and "Two weeks" not in shown


@pytest.mark.req("RAG-09")
def test_the_check_holds_exactly_these_fields() -> None:
    """An exact allow-list (re-check L1): a new field, such as a shopper message under any name,
    fails here and must be reviewed."""
    assert sorted(f.name for f in dataclasses.fields(OutputCheck)) == [
        "_after_drop", "_consumed", "_deltas", "_drop_from", "_dropping", "_exacts", "_finishing",
        "_fixed_at", "_fixed_to", "_folds", "_headings", "_lead", "_line_start", "_markers_to",
        "_matched_to",
        "_plain_since", "_raw", "_scan", "_shown", "_skip_space", "_undecided", "_visible", "_vlen",
        "_word_start", "_words_to", "_ws_start", "counts", "live", "region", "seen", "sources",
    ]  # fmt: skip
    # Row #36 PR 2, item 26 (reviewed): `region` is the caller's region code, for its free-shipping
    # threshold only; it holds no shopper text. Row #36 PR 2, scoped review 6's N2 (2026-12-02;
    # scoped review 7): `_finishing` is a bool, True only inside `finish()`; it holds no text.
