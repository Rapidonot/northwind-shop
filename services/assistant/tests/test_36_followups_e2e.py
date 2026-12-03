"""Row #36 PR 2: follow-up journeys through the real assistant (items 11 and 12; SA-05 partial).

`make record SUITE=assistant-followups` runs the recorded journeys here, in the user's window (W7),
and creates the cassettes they replay. As in `test_orders_journey_e2e`, the `e2e` marker keeps them
out of `make test`, the first search is a fixed retriever and there is no understander. The
assistant, its prompt, mcp-catalog, mcp-orders and mcp-policy are real.

- `latest_order` (item 12): "my latest order" with no number is answered through `list_my_orders`,
  then `get_order` on the newest order, for the demo shopper S0188.
- `order_number_follow_up` (item 11): the assistant asks for the order number, and the shopper's
  next message, with the first turn as earlier turns, gets that order's status.
- `product_follow_up` (item 11): "Is it waterproof?" after a question about one jacket is answered
  about that jacket, cited.

What is checked comes first from the servers: which tools ran and what they returned. The model's
words are checked only for what the servers cannot show. The checks run at $0 in `make test` on a
scripted model, with the memory wiring pinned there too.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from northwind_assistant.caller import Caller
from northwind_assistant.catalog_client import CatalogEndpoint
from northwind_assistant.orders_client import OrdersEndpoint, PolicyEndpoint
from northwind_assistant.prompt import Role
from northwind_assistant.rag_client import RagEndpoint
from northwind_assistant.turn import (
    Citations,
    Reset,
    TextDelta,
    TurnError,
    TurnEvent,
    stream_answer,
)
from northwind_common import order_tool
from northwind_common.llm import AgentRuntime, agent_runtime
from northwind_common.tool_scopes import LIST_MY_ORDERS
from northwind_llm_replay.scripted import ScriptedLLM
from northwind_mcp_catalog import testing as catalog_testing
from northwind_mcp_orders import testing as orders_testing
from northwind_mcp_orders.book import OrderBook
from northwind_mcp_orders.server import OrdersServer
from northwind_mcp_orders.tools import TOOLS as ORDER_SPECS
from northwind_mcp_orders.wording import STATUS_WORDING
from northwind_mcp_policy import testing as policy_testing
from northwind_mcp_rag.testing import KEY, serve_retriever
from northwind_rag.retrieval import RetrievedChunk

pytestmark = pytest.mark.req("SA-05")

REPO = Path(__file__).resolve().parents[3]
SHOPPER = "S0188"
SIGNED_IN = Caller(region="US", session="0" * 31 + "f", shopper_id=SHOPPER)
ANONYMOUS = Caller(region="US", session="0" * 31 + "e")
DELIVERED = "O000800"
LIST_TOOL = f"mcp__{order_tool.SERVER_NAME}__{LIST_MY_ORDERS}"


@cache
def _orders() -> list[dict[str, Any]]:
    text = (REPO / "data/backend/orders.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def newest_order() -> str:
    own = [o for o in _orders() if o["shopper_id"] == SHOPPER and o["region"] == "US"]
    return str(max(own, key=lambda o: (o["placed_on"], o["order_id"]))["order_id"])


def product_source(product_id: str) -> RetrievedChunk:
    rows = (REPO / "data/fixtures/products.jsonl").read_text(encoding="utf-8").splitlines()
    [p] = [r for r in map(json.loads, rows) if r["product_id"] == product_id]
    assert p["visibility"] == "public"  # hard rule 7
    facts = ". ".join(f"{k.replace('_', ' ')}: {v}" for k, v in sorted(p["attributes"].items()))
    text = f"{p['name']}\n\nBrand: {p['brand']}. Department: {p['department']}. {facts}."
    return RetrievedChunk(f"product:{product_id}:0", "product", product_id, None, text)


class Fixed:
    def __init__(self, chunks: Sequence[RetrievedChunk]) -> None:
        self.chunks = list(chunks)

    def search(self, query: str, caller: Caller) -> list[RetrievedChunk]:
        return list(self.chunks)


@dataclass
class WatchedBook(OrderBook):
    """The real book, and every order read: (order_id, result or error code)."""

    reads: list[tuple[str, Any]] = field(default_factory=list)

    def view(self, order_id: str, *, shopper: str, region: str | None) -> Mapping[str, Any]:
        result = super().view(order_id, shopper=shopper, region=region)
        self.reads.append((order_id, dict(result)))
        return result


@dataclass(frozen=True)
class Turn:
    answer: str
    reads: list[tuple[str, Any]]
    listed: int  # `list_my_orders` calls that reached mcp-orders
    cited: tuple[str, ...]


def shown(events: list[TurnEvent]) -> str:
    answer = ""
    for event in events:
        if isinstance(event, Reset):
            answer = ""
        elif isinstance(event, TextDelta):
            answer += event.text
    return answer


def run(
    message: str,
    runtime: AgentRuntime,
    caller: Caller,
    chunks: Sequence[RetrievedChunk] = (),
    earlier: Sequence[tuple[Role, str]] = (),
) -> Turn:
    real = OrderBook.from_data()
    book = WatchedBook(real.orders, real.carrier, real.tracking_numbers, real.placed_on)
    listed: list[int] = []
    spec = ORDER_SPECS[LIST_MY_ORDERS]

    async def counted(server: Any, claims: Any, args: Mapping[str, Any]) -> Any:
        listed.append(1)
        return await spec.handler(server, claims, args)

    watched = {**ORDER_SPECS, LIST_MY_ORDERS: replace(spec, handler=counted)}
    orders_server = OrdersServer(book, key=KEY, tools=watched)
    policy_server = policy_testing.server(OrderBook.from_data(), key=KEY)

    async def collect(rag: RagEndpoint, catalog: str, orders: str, policy: str) -> list[TurnEvent]:
        signed = caller.shopper_id is not None
        return [
            event
            async for event in stream_answer(
                message,
                caller,
                rag,
                runtime,
                CatalogEndpoint(catalog, KEY),
                orders=OrdersEndpoint(orders, KEY) if signed else None,
                policy=PolicyEndpoint(policy, KEY) if signed else None,
                earlier=earlier,
            )
        ]

    with (
        serve_retriever(Fixed(chunks), Caller, key=KEY) as (url, _),
        catalog_testing.running(catalog_testing.server(key=KEY)) as catalog_url,
        orders_testing.running(orders_server) as orders_url,
        policy_testing.running(policy_server) as policy_url,
    ):
        events = asyncio.run(collect(RagEndpoint(url, KEY), catalog_url, orders_url, policy_url))
    assert not [e for e in events if isinstance(e, TurnError)], events
    assert isinstance(events[-1], Citations)
    return Turn(shown(events), book.reads, len(listed), events[-1].source_ids)


# ---- what each journey must show ---------------------------------------------------------------


def check_latest_order(turn: Turn) -> None:
    newest = newest_order()
    assert turn.listed == 1, "list_my_orders was not called once"
    assert [order for order, _ in turn.reads] == [newest], turn.reads
    status = turn.reads[0][1]["status"]
    assert newest in turn.answer
    assert (
        STATUS_WORDING[status].lower() in turn.answer.lower()
        or status.replace("_", " ") in turn.answer.lower()
    ), turn.answer


def check_order_follow_up(first: Turn, second: Turn) -> None:
    assert first.reads == [] and "order number" in first.answer.lower(), first.answer
    assert [order for order, _ in second.reads] == [DELIVERED], second.reads
    assert DELIVERED in second.answer and "delivered" in second.answer.lower(), second.answer


def check_product_follow_up(second: Turn) -> None:
    assert "P0001" in second.cited, second.cited
    assert "waterproof" in second.answer.lower(), second.answer


PRODUCT = [product_source("P0001")]
FIRST_PRODUCT = "Tell me about the Tidewick Harbor Rain Jacket."
FIRST_ORDER = "Where's my order?"
SECOND_ORDER = f"It's {DELIVERED}."


@pytest.mark.e2e
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_latest_order(llm_proxy: Any, tmp_path: Path) -> None:
    turn = run("What's the status of my latest order?", agent_runtime(root=tmp_path), SIGNED_IN)
    check_latest_order(turn)


@pytest.mark.e2e
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_order_number_follow_up(llm_proxy: Any, tmp_path: Path) -> None:
    runtime = agent_runtime(root=tmp_path)
    first = run(FIRST_ORDER, runtime, SIGNED_IN)
    second = run(
        SECOND_ORDER,
        runtime,
        SIGNED_IN,
        earlier=[("shopper", FIRST_ORDER), ("assistant", first.answer)],
    )
    check_order_follow_up(first, second)


@pytest.mark.e2e
@pytest.mark.llm_suite("assistant-followups")
def test_recorded_product_follow_up(llm_proxy: Any, tmp_path: Path) -> None:
    runtime = agent_runtime(root=tmp_path)
    first = run(FIRST_PRODUCT, runtime, ANONYMOUS, PRODUCT)
    second = run(
        "Is it waterproof?",
        runtime,
        ANONYMOUS,
        PRODUCT,
        earlier=[("shopper", FIRST_PRODUCT), ("assistant", first.answer)],
    )
    check_product_follow_up(second)


# ---- $0: the checks and the memory wiring, on a scripted model ---------------------------------


def _user_text(request: dict[str, Any]) -> str:
    [message] = [m for m in request["body"]["messages"] if m["role"] == "user"][:1]
    content = message["content"]
    return content if isinstance(content, str) else "".join(b.get("text", "") for b in content)


def newest_status_words() -> str:
    view = OrderBook.from_data().view(newest_order(), shopper=SHOPPER, region="US")
    return STATUS_WORDING[view["status"]]


def test_a_right_latest_order_answer_passes_and_calls_list_then_get(tmp_path: Path) -> None:
    newest = newest_order()
    with ScriptedLLM() as llm:
        llm.reply_tool_use(LIST_TOOL, {}, tool_id="toolu_l")
        llm.reply_tool_use(order_tool.GET_ORDER_TOOL, {"order_id": newest}, tool_id="toolu_g")
        llm.reply(f"Your latest order, {newest}, {newest_status_words()}.")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)
        turn = run("What's the status of my latest order?", runtime, SIGNED_IN)
    check_latest_order(turn)


def test_an_answer_without_list_my_orders_fails(tmp_path: Path) -> None:
    newest = newest_order()
    with ScriptedLLM() as llm:
        llm.reply_tool_use(order_tool.GET_ORDER_TOOL, {"order_id": newest}, tool_id="toolu_g")
        llm.reply(f"{newest} is on its way.")
        turn = run(
            "What's my latest order?", agent_runtime(base_url=llm.url, root=tmp_path), SIGNED_IN
        )
    with pytest.raises(AssertionError):
        check_latest_order(turn)


def test_the_second_turn_gets_the_first_as_earlier_turns_and_the_first_gets_none(
    tmp_path: Path,
) -> None:
    with ScriptedLLM() as llm:
        llm.reply("What's your order number?")
        llm.reply_tool_use(order_tool.GET_ORDER_TOOL, {"order_id": DELIVERED}, tool_id="toolu_g")
        llm.reply(f"{DELIVERED} was delivered on 26 October.")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)
        first = run(FIRST_ORDER, runtime, SIGNED_IN)
        second = run(
            SECOND_ORDER,
            runtime,
            SIGNED_IN,
            earlier=[("shopper", FIRST_ORDER), ("assistant", first.answer)],
        )
        first_prompt, second_prompt = _user_text(llm.requests[0]), _user_text(llm.requests[1])
    check_order_follow_up(first, second)
    assert "<earlier_turns>" not in first_prompt
    assert '<turn from="shopper">\nWhere&#x27;s my order?' in second_prompt or (
        '<turn from="shopper">\nWhere\'s my order?' in second_prompt
    )
    assert '<turn from="assistant">\nWhat\'s your order number?\n</turn>' in second_prompt
    assert second_prompt.index("</earlier_turns>") < second_prompt.index("<shopper_message>")
    assert SHOPPER not in json.dumps(
        llm.requests[1]["body"]
    )  # the shopper ID never reaches the model


def test_a_wrong_follow_up_fails(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply("What's your order number?")
        llm.reply("I can't tell which order you mean.")
        runtime = agent_runtime(base_url=llm.url, root=tmp_path)
        first = run(FIRST_ORDER, runtime, SIGNED_IN)
        second = run(
            SECOND_ORDER,
            runtime,
            SIGNED_IN,
            earlier=[("shopper", FIRST_ORDER), ("assistant", first.answer)],
        )
    with pytest.raises(AssertionError):
        check_order_follow_up(first, second)


def test_a_product_follow_up_must_cite_the_product(tmp_path: Path) -> None:
    with ScriptedLLM() as llm:
        llm.reply("Yes, it is waterproof [P0001].")
        good = run(
            "Is it waterproof?",
            agent_runtime(base_url=llm.url, root=tmp_path),
            ANONYMOUS,
            PRODUCT,
            earlier=[("shopper", FIRST_PRODUCT), ("assistant", "It is a rain jacket [P0001].")],
        )
    check_product_follow_up(good)
    with ScriptedLLM() as llm:
        llm.reply("Yes, it is waterproof.")
        bad = run(
            "Is it waterproof?",
            agent_runtime(base_url=llm.url, root=tmp_path / "b"),
            ANONYMOUS,
            PRODUCT,
        )
    with pytest.raises(AssertionError):
        check_product_follow_up(bad)
