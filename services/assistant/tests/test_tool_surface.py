"""The assistant's tool surface is frozen (CC-10 C6, C7'; the user's Q5: fixed now, and #12 and #16
add tools before RECORD-ALL, each changing this list and re-recording).

"Frozen" is the transport, the server name, the tool name, its description and its schema, as the
CLI sends them to the model. A change here changes every recorded request, so it is a reviewed
change with a re-record, never a drive-by.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.turn import assistant_options, stream_answer
from northwind_assistant.understand import MARKER as UNDERSTAND_MARKER
from northwind_common.llm import agent_runtime
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = [pytest.mark.req("CC-10"), pytest.mark.req("SA-02")]

REPO = Path(__file__).resolve().parents[3]
# (name, sha256 of the description, sha256 of the canonical input schema), as sent.
GOLDEN = [
    (
        "mcp__northwind-rag__retrieve_context",
        "13fb0ff71833847d3e516c26c831160281a8eb974e5ae920e9a11a97244b8483",
        "417da8f2c6b94ea7f2a3fbb85d0e309c5378b35ce28ca011eb616ce3a0e7d16a",
    )
]
# Row #12 (RAG-09; the user's approval under stop 5, 2026-11-14): with mcp-catalog attached, as the
# gateway and the evals always run, the CLI sends these six, re-frozen from the W1 recording at this
# head. `GOLDEN` above stays the surface with no catalog. Row #16 (CHK-01; an exact-set update
# approved with its plan): the four cart tools join, captured from a scripted turn at this head;
# the five catalog entries are unchanged. The recordings match again once W1 and W2 re-record.
ATTACHED = [
    (
        "mcp__northwind-catalog__add_to_cart",
        "01c9788335c07b97f2a3dfd955afab39a3765cf565bfa29b9cf16374871033dd",
        "e39556514bafb877fd6a8d86132d65dce77f1853994dd2dc07acd5a48cf9eb34",
    ),
    (
        "mcp__northwind-catalog__check_stock",
        "61dd32e4d5d6db39c96f9beab69959efadcb1e6c6580c1e8586591492bc3a4f6",  # row #36 PR 2, item 31
        "4ed0912153ead4e8018c78cd2e31495c25f1774aae0e754ee54b883691bc3d58",
    ),
    (
        "mcp__northwind-catalog__get_cart",
        "575691aab0d302feb4302763a6bd30057b78234320b59d5054b0fd08e4b38755",
        "d746974fa9afd5e951f76f9af38954b0ad7f436f2120dc974da65e5ee39f856f",
    ),
    (
        "mcp__northwind-catalog__get_price",
        "83d66f5cff6811a6eed2ac75c50aaae10ca4d591b20663920becb0e0f9b5fd31",
        "4ed0912153ead4e8018c78cd2e31495c25f1774aae0e754ee54b883691bc3d58",
    ),
    (
        "mcp__northwind-catalog__get_product",
        "fa3abc1cc0eb9e7f4d1723d02cb96bbddb3d73f2eab2f5a55a667e7f6a965791",
        "69b3a2699535310a93dde26df21c8be2d59aba444de5f73b67caba5eeaf6bfe9",
    ),
    (
        "mcp__northwind-catalog__get_variant",
        "35f139456c6291f447d2c49e43a307eea73d369c1a704597caa715f88e768149",
        "4ed0912153ead4e8018c78cd2e31495c25f1774aae0e754ee54b883691bc3d58",
    ),
    (
        "mcp__northwind-catalog__remove_from_cart",
        "9f98750f9bd3e6ec1b5ec314dd1f5347e67bf94553e7918a817660f94f988802",
        "2a0b6bf5fece06fcd1be53ee63ac0451a9b72089102cde92b2894a9978b0bea3",
    ),
    (
        # Row #36 PR 2: the attribute filters. Row #37 (plan D2/D3, approved 2026-12-03): the
        # description and `text` line only; with both put back, c24e7447…/839d821b… again.
        "mcp__northwind-catalog__search_products",
        "9daa95c7fbbe36e6114083aac49aeb109d3411d4f1a3a033a260a0653c2ebb19",
        "e5cb38b7eb83fd7bad0c3f3091610650cc2b4aa96eff0c6b5f55556407be2859",
    ),
    (
        "mcp__northwind-catalog__set_cart_quantity",
        "03280ddad3276ee8cb718a71a8f5e4bb1a9e165cdd666f570b0b0d964cb559a9",
        "aeeadcc2cdc1c1da0dbb87497309d9a2c0672092f75184f871f9792445660ae5",
    ),
    *GOLDEN,
]
# Row #36 PR 2 (the user's decision 2, 2026-11-29): a signed-in turn also attaches mcp-orders and
# mcp-policy (tool_scopes, PRD §7), so the signed-in chips' recordings in assistant-smoke offer
# these 14. Frozen from window 2's three signed-in requests (all three equal) and tied to a live
# signed-in turn by `test_the_signed_in_surface_is_frozen`; the 10 shared entries are ATTACHED's.
SIGNED_IN_ATTACHED = [
    *(entry for entry in ATTACHED if entry not in GOLDEN),
    (
        "mcp__northwind-orders__get_order",
        "c8a6d01fa15d45d1798cf542b904d3b23b1415b2e343e88399600a7b37409f1d",
        "951d7b2ec8e513ab1257eca732450a3242bd500474ca59751b64cc40f464368f",
    ),
    (
        "mcp__northwind-orders__list_my_orders",
        "bc8d398953e826260c51e98a492e256aff60980050f035f11e974ea465d4bdc1",
        "99334726611ccf58a148b0814696bfa6fe08c1b2d027e946beccf5a74331c9aa",
    ),
    (
        "mcp__northwind-orders__request_return",
        "654c4efc668bb2d8eb07520ac612cc480980d80d93a900c854ff6126e418659b",
        "c66d2dfff6a2c5c439c1ef8cba2107fc16e94f09002e66b6e919d8c507ffa096",
    ),
    (
        "mcp__northwind-policy__evaluate_return_eligibility",
        "816e07496eaf0b3bef87c0fe8c012b185aba06fb78f5e57c3d4ee29def4c0ef4",
        "d1532b314a801a293a726213c837613300dd837a328791702a12b7d520880629",
    ),
    *GOLDEN,
]
# The recorded test whose requests are signed in (test_smoke_e2e.py, `SIGNED_IN_CHIPS`).
SIGNED_IN_TEST = "test_a_suggestion_chip_signed_in_answers_as_it_does_signed_out["
RECORDED_SUITES = ("assistant-smoke", "assistant-redteam")


class One:
    def search(self, query: str, caller: Caller) -> Sequence[RetrievedChunk]:
        return [RetrievedChunk("c1", "document", "FAQ-001", "faq", "Wash cold.")]


def surface(tools: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    def digest(value: Any) -> str:
        text = (
            value
            if isinstance(value, str)
            else json.dumps(value, sort_keys=True, separators=(",", ":"))
        )
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    return [(t["name"], digest(t["description"]), digest(t["input_schema"])) for t in tools]


def test_the_assistant_tool_surface_is_frozen(tmp_path: Path) -> None:
    with ScriptedLLM() as llm, serve_retriever(One(), Caller) as (url, _):
        llm.reply_stream("ok")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)

        async def go() -> None:
            async for _ in stream_answer("hi", Caller(region="US"), RagEndpoint(url, KEY), runtime):
                pass

        asyncio.run(go())
    assert surface(llm.requests[0]["body"]["tools"]) == GOLDEN


def test_the_transport_and_server_are_frozen(tmp_path: Path) -> None:
    options = assistant_options(
        Caller(region="US"), "http://127.0.0.1:9/mcp", "t", agent_runtime(root=tmp_path)
    )
    assert options.mcp_servers == {
        "northwind-rag": {
            "type": "http",
            "url": "http://127.0.0.1:9/mcp",
            "headers": {"Authorization": "Bearer t"},
        }
    }
    assert options.allowed_tools == ["mcp__northwind-rag__retrieve_context"]
    assert options.tools == []


@pytest.mark.parametrize("suite", RECORDED_SUITES)
def test_every_recorded_request_offers_the_frozen_surface(suite: str) -> None:
    """The recordings are what replays: they must have been made on this surface (D)."""
    cassettes = sorted((REPO / "cassettes" / suite).glob("*.json"))
    assert cassettes, f"no cassettes in {suite}"
    for path in cassettes:
        cassette = json.loads(path.read_text(encoding="utf-8"))
        raw = cassette["match"]["body"]
        body = json.loads(raw) if isinstance(raw, str) else raw
        if UNDERSTAND_MARKER in json.dumps(body.get("system", "")):
            # Row #11 (approved under stop 5): the query-understanding call offers no tools at all.
            assert "tools" not in body, path.name
            continue
        signed_in = suite == "assistant-smoke" and SIGNED_IN_TEST in cassette["test_id"]
        assert surface(body["tools"]) == (SIGNED_IN_ATTACHED if signed_in else ATTACHED), path.name


@pytest.mark.req("NFR-01")
def test_the_signed_in_group_is_the_three_chips_alone() -> None:
    """The split above is by recorded test id: only the signed-in chip test's requests are held to
    the signed-in surface, and there are exactly its three chips' first requests and no others."""
    ids = [
        json.loads(path.read_text(encoding="utf-8"))["test_id"]
        for path in (REPO / "cassettes" / "assistant-smoke").glob("*.json")
    ]
    signed_in = sorted(i.split(SIGNED_IN_TEST, 1)[1] for i in ids if SIGNED_IN_TEST in i)
    assert signed_in == ["care]", "false_policy]", "product]"]


@pytest.mark.req("NFR-01")
def test_the_signed_in_surface_is_frozen(tmp_path: Path) -> None:
    """What a live signed-in turn sends today (catalog, orders and policy attached, as the gateway
    does for a signed-in shopper) equals what the signed-in recordings hold."""
    from northwind_assistant.catalog_client import CatalogEndpoint
    from northwind_assistant.orders_client import OrdersEndpoint, PolicyEndpoint
    from northwind_mcp_catalog import testing as catalog_testing
    from northwind_mcp_orders import testing as orders_testing
    from northwind_mcp_policy import testing as policy_testing

    with (
        ScriptedLLM() as llm,
        serve_retriever(One(), Caller) as (url, _),
        catalog_testing.running(catalog_testing.server(key=KEY)) as catalog_url,
        orders_testing.running(orders_testing.server(key=KEY)) as orders_url,
        policy_testing.running(policy_testing.server(key=KEY)) as policy_url,
    ):
        llm.reply_stream("ok")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)
        caller = Caller(region="US", session="0" * 31 + "c", shopper_id="S0188")

        async def go() -> None:
            async for _ in stream_answer(
                "hi",
                caller,
                RagEndpoint(url, KEY),
                runtime,
                CatalogEndpoint(catalog_url, KEY),
                orders=OrdersEndpoint(orders_url, KEY),
                policy=PolicyEndpoint(policy_url, KEY),
            ):
                pass

        asyncio.run(go())
    assert surface(llm.requests[0]["body"]["tools"]) == SIGNED_IN_ATTACHED


@pytest.mark.req("RAG-09")
def test_the_attached_surface_is_frozen(tmp_path: Path) -> None:
    """What a live turn with the catalog attached sends today equals what the recordings hold."""
    from northwind_assistant.catalog_client import CatalogEndpoint
    from northwind_mcp_catalog import testing as catalog_testing

    with (
        ScriptedLLM() as llm,
        serve_retriever(One(), Caller) as (url, _),
        catalog_testing.running(catalog_testing.server(key=KEY)) as catalog_url,
    ):
        llm.reply_stream("ok")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)
        catalog = CatalogEndpoint(catalog_url, KEY)

        async def go() -> None:
            caller = Caller(region="US")
            async for _ in stream_answer("hi", caller, RagEndpoint(url, KEY), runtime, catalog):
                pass

        asyncio.run(go())
    assert surface(llm.requests[0]["body"]["tools"]) == ATTACHED
