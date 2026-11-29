"""Row #36 PR 2 (the advisor's re-look, 2026-11-28, MUST 2 and item 3): a filtered list answer,
through the real mcp-catalog, in three rounds: `search_products` (with each match's variant IDs),
one `get_price` per match in one round, then the answer listing every match, each priced.

Seen live: the same "jackets under 150" turn listed 2 of 7 in one run and 7 in the next. The prompt
now says every match, up to 10, each priced from one variant; this pins that such an answer gets
through whole: the search gives every match its variant IDs (no `get_product` round), every price is
vouched by its own `get_price` result, and nothing is cut by the output check.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.catalog_client import CatalogEndpoint
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.turn import Citations, Reset, TextDelta, TurnEvent, stream_answer
from northwind_common import catalog_tool
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM, blocks_sse
from northwind_mcp_catalog import testing as catalog_testing
from northwind_mcp_catalog.live import FixtureCatalog
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("SA-01")

SEARCH = f"mcp__{catalog_tool.SERVER_NAME}__search_products"
FILTERS = {"department": "Jackets", "water_protection": "waterproof", "price_max": 150}
SEVEN = ["P0001", "P0002", "P0003", "P0006", "P0007", "P0008", "P0014"]
USAGE = {"input_tokens": 10, "output_tokens": 5}


class One:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [RetrievedChunk("c1", "document", "FAQ-001", "faq", "Rain jackets guide.")]


def first_variant(store: FixtureCatalog, product_id: str) -> str:
    return next(v.variant_id for v in store.variants_of(product_id) if v.size == "M")


def test_jackets_under_150_lists_and_prices_all_seven_in_three_rounds(tmp_path: Path) -> None:
    store = FixtureCatalog()
    names = {p.product_id: p.name for p in store.products()}
    variants = {pid: first_variant(store, pid) for pid in SEVEN}
    found = {pid: store.price(variants[pid], "US") for pid in SEVEN}
    prices = {pid: price for pid, price in found.items() if price is not None}
    assert len(prices) == 7
    answer = "These are all the waterproof jackets within your budget:\n\n" + "\n".join(
        f"- {names[pid]}: ${prices[pid].amount} in size M" for pid in SEVEN
    )
    price_calls: list[dict[str, Any]] = [
        {
            "type": "tool_use",
            "id": f"toolu_p{n}",
            "name": catalog_tool.PRICE_TOOL,
            "input": {"variant_id": variants[pid]},
        }
        for n, pid in enumerate(SEVEN)
    ]
    with (
        catalog_testing.running(catalog_testing.server(store, key=KEY)) as catalog_url,
        serve_retriever(One(), Caller) as (rag_url, _),
        ScriptedLLM() as llm,
    ):
        llm.reply_tool_use(SEARCH, {**FILTERS, "limit": 10}, tool_id="toolu_s")
        llm.reply_raw(
            200,
            blocks_sse("scripted", price_calls, "tool_use", USAGE, "msg_p"),
            "text/event-stream",
        )
        llm.reply_stream(answer)
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)

        async def go() -> list[TurnEvent]:
            return [
                e
                async for e in stream_answer(
                    "Show me waterproof jackets under $150",
                    Caller(region="US"),
                    RagEndpoint(rag_url, KEY),
                    runtime,
                    CatalogEndpoint(catalog_url, KEY),
                )
            ]

        events = asyncio.run(go())
        requests = list(llm.requests)
    assert len(requests) == 3  # search, prices, answer: no get_product round
    searched = json.dumps(requests[1]["body"]["messages"])
    for pid in SEVEN:
        assert variants[pid] in searched  # the search gave each match its variant IDs
    shown = ""
    for event in events:
        if isinstance(event, Reset):
            shown = ""
        elif isinstance(event, TextDelta):
            shown += event.text
    assert shown == answer  # every name and every price got through the output check
    assert isinstance(events[-1], Citations)
