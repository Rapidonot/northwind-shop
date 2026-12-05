"""RAG-10: no answer needs more than 3 retrieval rounds, and a thin first search can be refined.

The cap itself is enforced and tested in `test_first_request.py` and mcp-rag's `test_search_cap.py`.
Here: every recorded assistant turn stayed within it (the server's first search is round 1, decision
0007), and a refinement works end to end on a scripted model. No cassette is written, no spend.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL, LIMIT_MESSAGE, MAX_SEARCHES, NO_SOURCES
from northwind_assistant.turn import Citations, TextDelta, TurnEvent, stream_answer
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("RAG-10")

REPO = Path(__file__).resolve().parents[3]
# The suites that record the assistant. One going missing must fail, not shrink the evidence.
ASSISTANT_SUITES = {
    "a2a-05-partner",
    "assistant-cart",
    "assistant-followups",  # row #36 PR 2 (plan): the multi-turn and latest-order journeys
    "assistant-intents",
    "assistant-orders",
    "assistant-redteam",
    "assistant-smoke",
    "eval-answers",
    # Row #18 (RECORD-ALL): the variance runs record assistant turns into their own suites.
    "eval-answers-r2",
    "eval-answers-r3",
}


# ---- every recorded turn -------------------------------------------------------------------------


def _request(cassette: dict[str, Any]) -> dict[str, Any]:
    raw = cassette["match"]["body"]
    parsed = json.loads(raw) if isinstance(raw, str) else raw
    assert isinstance(parsed, dict)
    return parsed


def _is_assistant(request: dict[str, Any]) -> bool:
    """It offers the search tool, or its history holds a search. Both, or it is not a turn."""
    offers = ALLOWED_TOOL in {tool.get("name") for tool in request.get("tools", [])}
    searched = any(
        _is_search(block) for message in request["messages"] for block in _blocks(message)
    )
    assert offers or not searched, "a turn that searched without offering the tool"
    return offers


def _blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message["content"]
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def _is_search(block: dict[str, Any]) -> bool:
    return bool(block.get("type") == "tool_use" and block.get("name") == ALLOWED_TOOL)


def _response_search_blocks(sse: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = [
        json.loads(line[5:]) for line in sse.splitlines() if line.startswith("data:")
    ]
    return [
        event["content_block"]
        for event in events
        if event.get("type") == "content_block_start" and _is_search(event["content_block"])
    ]


def _result_text(block: dict[str, Any]) -> str:
    content = block.get("content", "")
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content if isinstance(part, dict))


def _refused(text: str) -> bool:
    """The cap's refusal: the error envelope whose message is exactly `LIMIT_MESSAGE`."""
    try:
        envelope = json.loads(text)
    except ValueError:
        return False
    return (
        isinstance(envelope, dict)
        and envelope.get("isError") is True
        and envelope.get("message") == LIMIT_MESSAGE
    )


def tool_results(cassette: dict[str, Any]) -> dict[str, str]:
    """Each tool result in this cassette's request, by its tool_use id."""
    return {
        str(block.get("tool_use_id")): _result_text(block)
        for message in _request(cassette)["messages"]
        for block in _blocks(message)
        if block.get("type") == "tool_result"
    }


def searches(cassette: dict[str, Any], answered: Mapping[str, str] | None = None) -> int:
    """Searches this turn had sent once this response ended: the server's own, every one the
    model called before, and those in this response. A call's result is looked up in this request
    and in `answered` (the results in every recorded request: a call in this response is answered in
    the turn's next one); a call with no result found counts, so this can only overstate the rounds.
    A call the cap refused (`_refused`) is not a round (row #37, the user's decision at stop 5,
    2026-12-05), and a refusal before three searches were sent fails. A later request carries the
    earlier ones, so each turn's last cassette holds its total."""
    messages = _request(cassette)["messages"]
    own: int = sum(
        block.get("text", "").count("<sources>")
        for message in messages
        if message["role"] == "user"
        for block in _blocks(message)
        if block.get("type") == "text"
    )
    assert own == 1, "the server's first search is in every recorded turn (decision 0007)"
    results = {**(answered or {}), **tool_results(cassette)}
    asked = [block for message in messages for block in _blocks(message) if _is_search(block)]
    sent = own
    for block in [*asked, *_response_search_blocks(cassette["body"])]:
        if _refused(results.get(str(block.get("id")), "")):
            assert sent >= MAX_SEARCHES, "a search refused before the cap"
            continue
        sent += 1
    return sent


def _recorded() -> dict[str, dict[str, Any]]:
    found = {}
    for path in sorted((REPO / "cassettes").glob("*/*.json")):
        text = path.read_text(encoding="utf-8")
        if path.parent.name not in ASSISTANT_SUITES:
            assert ALLOWED_TOOL not in text, f"{path}: an assistant turn in another suite"
            continue
        cassette = json.loads(text)
        if _is_assistant(_request(cassette)):
            assert cassette["status"] == 200 and cassette["kind"] == "sse", path
            found[f"{path.parent.name}/{path.name}"] = cassette
    return found


def test_no_recorded_turn_searches_more_than_three_times() -> None:
    recorded = _recorded()
    per_suite = Counter(name.split("/")[0] for name in recorded)
    assert set(per_suite) == ASSISTANT_SUITES
    answered = {k: v for cassette in recorded.values() for k, v in tool_results(cassette).items()}
    counts = {name: searches(cassette, answered) for name, cassette in recorded.items()}
    assert MAX_SEARCHES == 3
    assert {name: n for name, n in counts.items() if n > 3} == {}
    assert max(counts.values()) > 1, "no recorded refinement: the count would prove nothing"


def _cassette(called: int, in_response: int) -> dict[str, Any]:
    search = {"type": "tool_use", "id": "t", "name": ALLOWED_TOOL, "input": {"query": "q"}}
    start = {"type": "content_block_start", "index": 0, "content_block": search}
    return {
        "match": {
            "body": {
                "tools": [{"name": ALLOWED_TOOL}],
                "messages": [
                    {"role": "user", "content": "<sources>\n</sources>"},
                    {"role": "assistant", "content": [search] * called},
                ],
            }
        },
        "body": f"event: x\ndata: {json.dumps(start)}\n\n" * in_response,
    }


@pytest.mark.parametrize(
    ("called", "in_response", "total"), [(0, 0, 1), (2, 0, 3), (3, 0, 4), (2, 1, 4), (0, 3, 4)]
)
def test_the_counter_sees_a_fourth_search(called: int, in_response: int, total: int) -> None:
    assert searches(_cassette(called, in_response)) == total


# Row #37 (the user's decision at stop 5, 2026-12-05): a call the cap refused is not a round, and
# every ask past the third must have been refused. EV-315's batch recording asked for three
# retrieve_context calls after the server's search; the third came back with LIMIT_MESSAGE.


def _turn(results: Sequence[Any], in_response: int = 0) -> dict[str, Any]:
    """A cassette whose history holds one search per entry of `results`, each answered with that
    text (None: no result in the history), and `in_response` more searches in its response."""
    calls = [
        {"type": "tool_use", "id": f"s{k}", "name": ALLOWED_TOOL, "input": {"query": "q"}}
        for k in range(len(results) + in_response)
    ]
    answered = [
        {"type": "tool_result", "tool_use_id": f"s{k}", "content": text}
        for k, text in enumerate(results)
        if text is not None
    ]
    starts = "".join(
        f"event: x\ndata: {json.dumps({'type': 'content_block_start', 'content_block': c})}\n\n"
        for c in calls[len(results) :]
    )
    messages: list[dict[str, Any]] = [{"role": "user", "content": "<sources>\n</sources>"}]
    if results:
        messages += [
            {"role": "assistant", "content": calls[: len(results)]},
            {"role": "user", "content": answered or [{"type": "text", "text": "x"}]},
        ]
    return {
        "match": {"body": {"tools": [{"name": ALLOWED_TOOL}], "messages": messages}},
        "body": starts,
    }


REFUSED = json.dumps({"isError": True, "errorCategory": "business", "message": LIMIT_MESSAGE})
FOUND = "<source id='CG-MERINO' type='document'>Wash merino cold.</source>"


@pytest.mark.parametrize(
    ("results", "in_response", "total"),
    [
        ([FOUND, FOUND, REFUSED], 0, 3),  # EV-315's shape: the third ask refused
        ([FOUND, FOUND, REFUSED, REFUSED], 0, 3),
        ([FOUND, FOUND], 1, 4),  # a call in the response, its result unknown: counted
        ([FOUND, FOUND, None], 0, 4),  # no result in the history: counted
        ([FOUND, FOUND, FOUND], 0, 4),  # a fourth search answered: counted
        ([FOUND, FOUND, [{"type": "text", "text": REFUSED}]], 0, 3),  # in a block list
        ([FOUND, FOUND, LIMIT_MESSAGE], 0, 4),  # the bare text, not the envelope: counted
        ([FOUND, FOUND, f"<source>{REFUSED}</source>"], 0, 4),  # quoted in a source: counted
    ],
)
def test_a_refused_call_is_not_a_round(results: list[Any], in_response: int, total: int) -> None:
    assert searches(_turn(results, in_response)) == total


@pytest.mark.parametrize(
    "results",
    [
        [REFUSED],  # refused while under the cap
        [FOUND, REFUSED, FOUND],
        [FOUND, REFUSED],
    ],
)
def test_a_refusal_before_three_sent_searches_fails(results: list[str]) -> None:
    with pytest.raises(AssertionError, match="refused before the cap"):
        searches(_turn(results))


# ---- a refinement, end to end --------------------------------------------------------------------


class ThinThenFound:
    """Nothing for the shopper's own words, a guide for the refined query."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Caller]] = []

    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        self.calls.append((query, caller))
        if query != "washing merino wool":
            return []
        return [RetrievedChunk("c9", "document", "CG-MERINO", "care_guide", "Wash merino cold.")]


def test_a_thin_first_search_is_refined_and_the_answer_cites_the_second(tmp_path: Path) -> None:
    retriever, caller = ThinThenFound(), Caller(region="US")
    with ScriptedLLM() as llm:
        llm.reply_tool_use(ALLOWED_TOOL, {"query": "washing merino wool"})
        llm.reply_stream("Wash it ", "cold [CG-MERINO].")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)

        async def collect(rag: RagEndpoint) -> list[TurnEvent]:
            message = "my sweater smells, what now?"
            return [e async for e in stream_answer(message, caller, rag, runtime)]

        with serve_retriever(retriever, Caller) as (url, _):
            events = asyncio.run(collect(RagEndpoint(url, KEY)))

        first, second = (json.dumps(r["body"]["messages"]) for r in llm.requests)
    assert retriever.calls == [
        ("my sweater smells, what now?", caller),
        ("washing merino wool", caller),
    ]
    assert NO_SOURCES in first and "CG-MERINO" not in first
    assert "CG-MERINO" in second
    assert events == [
        TextDelta("Wash it "),
        TextDelta("cold [CG-MERINO]."),
        Citations(("CG-MERINO",)),
    ]


def test_a_call_in_the_response_is_judged_by_its_result_in_a_later_request() -> None:
    """EV-315's first cassette holds the three calls in its response; their results, the third
    refused, are in the turn's next request."""
    first = _turn([], in_response=3)
    assert searches(first) == 4  # no result known: counted
    assert searches(first, {"s0": FOUND, "s1": FOUND, "s2": REFUSED}) == 3
    with pytest.raises(AssertionError, match="refused before the cap"):
        searches(first, {"s0": REFUSED, "s1": FOUND, "s2": FOUND})
