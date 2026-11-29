"""Row #36 PR 2, test-writer pass: the hold of tool-step text (SA-01; NFR-13's first token).

From the plan (the advisor's re-look, MUST 1, and the user's approval of 160): text in a model step
that ends in a tool call is never sent when short; a final answer is always delivered whole,
however long and however it is split; a long step that later ends in a tool call is taken back with
a reset; and a cut or reset never leaves partial text on the screen.

`shown` is what a portal is left with after the resets; `sent` is every character that ever left
the assistant. A narration that was never sent cannot flash on screen.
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
from northwind_assistant.turn import (
    HOLD_CHARS,
    HOLD_SECONDS,
    Citations,
    Reset,
    TextDelta,
    TurnError,
    TurnEvent,
    stream_answer,
)
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM, blocks_sse
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("SA-01")

USAGE = {"input_tokens": 10, "output_tokens": 5}
ANSWER = "Wash it cold [FAQ-001]."


class One:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")]


def chunked(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def step(llm: ScriptedLLM, text: str, stop: str, n: int, size: int = 10, tool: bool = True) -> None:
    blocks: list[dict[str, Any]] = []
    if text:
        blocks.append({"type": "text", "chunks": chunked(text, size)})
    if tool:
        blocks.append(
            {"type": "tool_use", "id": f"toolu_{n}", "name": ALLOWED_TOOL, "input": {"query": "w"}}
        )
    body = blocks_sse("scripted", blocks, stop, USAGE, f"msg_{n}")
    llm.reply_raw(200, body, "text/event-stream")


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


def screens(events: list[TurnEvent]) -> list[str]:
    """What the screen holds after each event: a flash of narration would show here."""
    text, out = "", []
    for event in events:
        if isinstance(event, Reset):
            text = ""
        elif isinstance(event, TextDelta):
            text += event.text
        out.append(text)
    return out


def prose(n: int) -> str:
    base = "Checking the care guide and policy before I answer you. "
    return (base * (n // len(base) + 1))[:n]


# -- the bounds ------------------------------------------------------------------------------------


def test_the_hold_bounds_are_the_approved_ones() -> None:
    assert HOLD_CHARS == 160
    assert HOLD_SECONDS == 0.5


# -- short text before a tool call is never sent ---------------------------------------------------


def test_text_one_short_of_the_hold_before_a_tool_call_is_never_sent(tmp_path: Path) -> None:
    narration = prose(HOLD_CHARS - 1)
    with ScriptedLLM() as llm:
        step(llm, narration, "tool_use", 1)
        llm.reply_stream(*chunked(ANSWER, 4))
        events = run(llm, tmp_path)
    assert narration[:20] not in sent(events)
    assert not any(
        isinstance(e, Reset) for e in events
    )  # nothing was sent, so nothing to take back
    assert shown(events) == ANSWER


def test_narration_is_never_on_the_screen_at_any_moment(tmp_path: Path) -> None:
    narration = "Newest is O000418."
    with ScriptedLLM() as llm:
        step(llm, narration, "tool_use", 1, size=3)
        llm.reply_stream(*chunked(ANSWER, 3))
        events = run(llm, tmp_path)
    assert all("Newest" not in screen for screen in screens(events))


def test_narration_in_one_single_delta_is_held_too(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        step(llm, "One line, condition not stated.", "tool_use", 1, size=500)
        llm.reply_stream(ANSWER)
        events = run(llm, tmp_path)
    assert "One line" not in sent(events)


def test_each_of_several_narrating_steps_is_held(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        for n in range(1, 5):
            step(llm, f"Step {n} narration here.", "tool_use", n)
        llm.reply_stream(ANSWER)
        events = run(llm, tmp_path)
    assert "narration" not in sent(events)
    assert shown(events) == ANSWER


def test_a_tool_call_with_no_text_sends_nothing_of_its_own(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        step(llm, "", "tool_use", 1)
        llm.reply_stream(ANSWER)
        events = run(llm, tmp_path)
    assert sent(events) == ANSWER
    assert not any(isinstance(e, Reset) for e in events)


# -- a final answer is always whole ----------------------------------------------------------------


@pytest.mark.parametrize("length", [HOLD_CHARS - 1, HOLD_CHARS, HOLD_CHARS + 1, 1500])
@pytest.mark.parametrize("size", [1, 500])
def test_a_final_answer_of_any_length_and_split_is_delivered_whole(
    length: int, size: int, tmp_path: Path
) -> None:
    answer = (prose(length - len(" [FAQ-001]")) + " [FAQ-001]")[-length:] if length > 12 else "Hi."
    with ScriptedLLM() as llm:
        llm.reply_stream(*chunked(answer, size))
        events = run(llm, tmp_path)
    assert shown(events) == sent(events) == answer
    assert not any(isinstance(e, Reset) for e in events)
    assert not any(isinstance(e, TurnError) for e in events)


def test_a_final_answer_after_a_narrating_tool_step_is_whole_and_alone(tmp_path: Path) -> None:
    long_answer = prose(900).strip() + " [FAQ-001]."
    with ScriptedLLM() as llm:
        step(llm, "Let me check.", "tool_use", 1)
        llm.reply_stream(*chunked(long_answer, 13))
        events = run(llm, tmp_path)
    assert shown(events) == long_answer
    assert "Let me check" not in sent(events)
    assert events[-1] == Citations(("FAQ-001",))


def test_text_and_a_tool_call_in_a_step_that_ends_the_turn_is_still_an_answer(
    tmp_path: Path,
) -> None:
    """A step ends the turn when its stop reason is not tool_use: the held text is the answer."""
    with ScriptedLLM() as llm:
        step(llm, ANSWER, "end_turn", 1, tool=False)
        events = run(llm, tmp_path)
    assert shown(events) == sent(events) == ANSWER


# -- a long step that later ends in a tool call is reset -------------------------------------------


def test_a_long_step_is_taken_back_when_it_ends_in_a_tool_call(tmp_path: Path) -> None:
    narration = prose(HOLD_CHARS + 120)
    with ScriptedLLM() as llm:
        step(llm, narration, "tool_use", 1)
        llm.reply_stream(*chunked(ANSWER, 5))
        events = run(llm, tmp_path)
    assert narration[:30] in sent(events)  # it streamed, past the hold
    resets = [i for i, e in enumerate(events) if isinstance(e, Reset)]
    assert len(resets) == 1
    assert narration[:30] not in "".join(screens(events)[resets[0] :])
    assert shown(events) == ANSWER


def test_two_long_steps_are_each_taken_back(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        step(llm, prose(HOLD_CHARS + 60), "tool_use", 1)
        step(llm, prose(HOLD_CHARS + 90).replace("Checking", "Looking"), "tool_use", 2)
        llm.reply_stream(*chunked(ANSWER, 5))
        events = run(llm, tmp_path)
    assert sum(isinstance(e, Reset) for e in events) == 2
    assert shown(events) == ANSWER


def test_a_short_step_then_a_long_one_then_the_answer(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        step(llm, "Short note.", "tool_use", 1)
        step(llm, prose(HOLD_CHARS + 50), "tool_use", 2)
        llm.reply_stream(*chunked(ANSWER, 5))
        events = run(llm, tmp_path)
    assert "Short note" not in sent(events)
    assert shown(events) == ANSWER


def test_what_a_reset_follows_is_always_text_that_was_sent(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        step(llm, prose(HOLD_CHARS + 80), "tool_use", 1)
        llm.reply_stream(ANSWER)
        events = run(llm, tmp_path)
    seen_text = False
    for event in events:
        if isinstance(event, TextDelta):
            seen_text = True
        if isinstance(event, Reset):
            assert seen_text  # a reset with nothing on screen is noise, never first
            seen_text = False


# -- cut streams never leave partial text on screen ------------------------------------------------


def test_a_cut_long_attempt_then_a_clean_retry_leaves_only_the_retry(tmp_path: Path) -> None:
    long_cut = prose(HOLD_CHARS + 200)
    with ScriptedLLM() as llm:
        llm.reply_cut_stream(long_cut)
        llm.reply_stream(*chunked(ANSWER, 6))
        events = run(llm, tmp_path)
    assert shown(events) == ANSWER
    assert long_cut[:30] not in shown(events)
    assert events[-1] == Citations(("FAQ-001",))


def test_a_cut_short_attempt_is_never_sent(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply_cut_stream("Wash it cold [FAQ-001] and then")
        llm.reply_stream(*chunked(ANSWER, 6))
        events = run(llm, tmp_path)
    assert "and then" not in sent(events)
    assert shown(events) == ANSWER


def test_a_cut_with_no_retry_ends_in_an_error_and_shows_nothing_held(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply_cut_stream("Wash it cold [FAQ-001] and then")
        events = run(llm, tmp_path)
    assert isinstance(events[-1], TurnError)
    assert not any(isinstance(e, Citations) for e in events)
    assert "and then" not in sent(events)


def test_a_long_cut_with_no_retry_ends_in_an_error_event(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply_cut_stream(prose(HOLD_CHARS + 200))
        events = run(llm, tmp_path)
    assert isinstance(events[-1], TurnError)
    assert not any(isinstance(e, Citations) for e in events)
