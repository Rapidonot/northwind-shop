"""H-1, plan item 3: a turn whose model call the hosted proxy refuses as resting ends with the
`resting` code, through the real CLI and the real hosted proxy (live off, nothing recorded). $0.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from pathlib import Path
from typing import cast

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.turn import RESTING_TEXT, TurnError, TurnEvent, stream_answer
from northwind_common.llm import agent_runtime
from northwind_hosting.config import HostedSettings
from northwind_hosting.ledger import HostedLedger
from northwind_hosting.proxy import RESTING, HostedProxy, create_app
from northwind_llm_replay.scripted import ServerThread
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("H-1")

US = Caller(region="US")
# This test starts the real CLI as a subprocess: a hard bound, so a hung CLI fails the test
# instead of hanging the CI job (the user, 2026-12-05, after job 145509782229).
TURN_TIMEOUT_SECONDS = 120


class OneSource:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return (RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold."),)


def test_the_assistant_matches_the_hosted_proxys_resting_text() -> None:
    assert RESTING_TEXT == RESTING


def test_a_resting_proxy_ends_the_turn_with_the_resting_code(tmp_path: Path) -> None:
    (tmp_path / "cassettes" / "assistant-smoke").mkdir(parents=True)
    (tmp_path / "store").mkdir()
    settings = HostedSettings(
        ledger_path=tmp_path / "ledger.jsonl",
        store_dir=tmp_path / "store",
        cassette_root=tmp_path / "cassettes",
        suites=("assistant-smoke",),
        daily_cap_usd=5.0,
        total_cap_usd=20.0,
        live_at_start=False,
        port=0,
    )
    proxy = HostedProxy(
        settings, HostedLedger(settings.ledger_path, daily_cap_usd=5.0, total_cap_usd=20.0)
    )
    server = ServerThread(create_app(proxy))
    server.start()
    try:
        runtime = agent_runtime(base_url=server.url, root=tmp_path / "runtime")

        async def collect(rag: RagEndpoint) -> list[TurnEvent]:
            stream = cast(
                AsyncGenerator[TurnEvent, None],
                stream_answer("How do I wash it?", US, rag, runtime),
            )
            # Closed on a timeout too, so the SDK's cleanup stops the CLI process.
            async with aclosing(stream):
                return [e async for e in stream]

        with serve_retriever(OneSource(), Caller) as (url, _):
            events = asyncio.run(
                asyncio.wait_for(collect(RagEndpoint(url, KEY)), TURN_TIMEOUT_SECONDS)
            )
    finally:
        server.stop()
    assert events[-1] == TurnError("resting")
    assert not settings.ledger_path.exists()
