"""OPS-1 part 2, Pin 1 (decision 0029 §1): tracing never reaches a model's input.

The same scripted turns run with no trace and inside a trace. Every request the fake upstream
receives has the same replay key, in order: the proxy's own `match_key` and `request_hash`, which
cover the method, path, matched headers and the whole body after the one scrub rule (the SDK's
per-session `metadata.user_id`, which differs between any two runs, traced or not). So a recorded
cassette replays the same with tracing on. The raw requests are compared too, every header
included, less only what differs between any two untraced runs (`PER_RUN_HEADERS`,
`metadata.user_id`). The trace ID appears in no request and in no tool result. A scripted model, so
there is no cassette and no spend.
"""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.tools import ALLOWED_TOOL
from northwind_assistant.turn import TurnEvent, stream_answer
from northwind_common import trace
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM, blocks_sse
from northwind_llm_replay.scrub import match_key, request_hash, scrub
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

UK = Caller(region="UK")
USAGE = {"input_tokens": 10, "output_tokens": 5}
SOURCES = [
    RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold, dry flat."),
    RetrievedChunk("c2", "document", "POL-UK", "policy", "Returns within 30 days in the UK."),
]


class Retriever:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return SOURCES


def _script(llm: ScriptedLLM, blocks: list[dict[str, Any]], stop: str = "end_turn") -> None:
    body = blocks_sse("claude-sonnet-5-5", blocks, stop, USAGE, f"msg_p{len(llm.queue)}")
    llm.reply_raw(200, body, "text/event-stream")


def _tool_use(query: str, n: int) -> dict[str, Any]:
    return {
        "type": "tool_use",
        "id": f"toolu_p{n}",
        "name": ALLOWED_TOOL,
        "input": {"query": query},
    }


def _text(*chunks: str) -> dict[str, Any]:
    return {"type": "text", "chunks": list(chunks)}


def _plain(llm: ScriptedLLM) -> None:
    _script(llm, [_text("Wash it cold ", "and dry it flat [FAQ-001].")])


def _with_a_tool_call(llm: ScriptedLLM) -> None:
    _script(llm, [_tool_use("uk returns window", 1)], "tool_use")
    _script(llm, [_text("You can return it within 30 days [POL-UK].")])


def _run(
    script: Callable[[ScriptedLLM], None], root: Path, sink: trace.TraceSink | None
) -> tuple[list[dict[str, Any]], list[TurnEvent], str | None]:
    """One turn; returns the request bodies, the turn's events and the trace ID, if any."""
    with ScriptedLLM() as llm:
        script(llm)
        runtime = agent_runtime(base_url=llm.url, root=root)
        trace_id: str | None = None

        async def collect(rag: RagEndpoint) -> list[TurnEvent]:
            nonlocal trace_id
            context = trace.tracing("shopper-chat", sink) if sink else nullcontext()
            with context:
                current = trace.current()
                trace_id = current.id if current else None
                return [e async for e in stream_answer("how do I wash it?", UK, rag, runtime)]

        with serve_retriever(Retriever(), Caller) as (url, _):
            events = asyncio.run(collect(RagEndpoint(url, KEY)))
        return list(llm.requests), events, trace_id


def _replay_key(request: dict[str, Any]) -> str:
    """The hash the replay proxy looks a cassette up by."""
    return request_hash(
        match_key("POST", request["path"], request["headers"], scrub(request["body"]))
    )


def _bodies(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r["body"] for r in requests]


# What differs between two runs with no trace at all (measured on 2026-12-03): the scripted server's
# port (`host`) and the SDK's per-session IDs (`x-claude-code-session-id`, `metadata.user_id`).
# Everything else, every other header included, must be identical with tracing on. The replay key is
# looser (it covers only `anthropic-version` and `anthropic-beta` of the headers), so this pin
# compares the raw requests as well as the key.
PER_RUN_HEADERS = frozenset({"host", "x-claude-code-session-id"})


def _raw(request: dict[str, Any]) -> dict[str, Any]:
    """A request as sent, less the per-run fields only."""
    body = copy.deepcopy(request["body"])
    metadata = body.get("metadata")
    if isinstance(metadata, dict):
        metadata.pop("user_id", None)
    headers = {k: v for k, v in request["headers"].items() if k not in PER_RUN_HEADERS}
    return {"path": request["path"], "query": request["query"], "headers": headers, "body": body}


def _tool_results(bodies: list[dict[str, Any]]) -> list[Any]:
    return [
        block
        for body in bodies
        for message in body.get("messages", [])
        if isinstance(message.get("content"), list)
        for block in message["content"]
        if block.get("type") == "tool_result"
    ]


@pytest.mark.req("OPS-1")
@pytest.mark.parametrize("script", [_plain, _with_a_tool_call], ids=["plain", "tool-call"])
def test_tracing_changes_no_byte_of_any_model_request(
    script: Callable[[ScriptedLLM], None], tmp_path: Path
) -> None:
    off, off_events, none = _run(script, tmp_path / "off", None)
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    on, on_events, trace_id = _run(script, tmp_path / "on", sink)

    assert none is None and trace_id is not None
    assert off, "the scripted turn made no model request"
    assert [_replay_key(r) for r in on] == [_replay_key(r) for r in off]
    assert [_raw(r) for r in on] == [_raw(r) for r in off]
    assert on_events == off_events
    # the trace did record the turn, so the pin is not vacuous
    recorded = sink.read_tail(1000)
    kinds = {e["kind"] for e in recorded}
    assert {"start", "search", "model_call", "check"} <= kinds
    assert all(e["trace"] == trace_id for e in recorded)


@pytest.mark.req("OPS-1")
def test_the_trace_id_appears_in_no_request_and_no_tool_result(tmp_path: Path) -> None:
    sink = trace.JsonlTraceSink(tmp_path / "traces.jsonl")
    requests, _, trace_id = _run(_with_a_tool_call, tmp_path, sink)
    bodies = _bodies(requests)
    assert trace_id is not None
    assert trace_id not in json.dumps([r["headers"] for r in requests])
    results = _tool_results(bodies)
    assert results, "the scripted turn made no tool call"
    assert trace_id not in json.dumps(bodies)
    assert trace_id not in json.dumps(results)
