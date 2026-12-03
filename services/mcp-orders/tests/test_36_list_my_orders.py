"""Row #36 PR 2, item 12 (the user's stop 5 yes, plan 2026-11-28): `list_my_orders`, the assistant's
read-only list of the signed-in shopper's own newest orders (hard rules 2, 6, 7, 8, 10).

No arguments: the shopper and region come only from the verified token. The newest 5 orders, each
with its number, date and plain-words status only, inside `<order_data>` (it reaches a model). The
portal's `list_orders` is unchanged and still the portal's alone (`test_sa01_list_orders.py`).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from northwind_backend.fakes.orders import DATA
from northwind_common.order_tool import TAG
from northwind_common.tool_scopes import AGENT_TOOLS
from northwind_mcp_orders import testing
from northwind_mcp_orders.book import OrderBook
from northwind_mcp_orders.server import OrdersServer

pytestmark = pytest.mark.req("SA-01")

NAME = "list_my_orders"
DEMO = testing.DEMO_SHOPPER
ASSISTANT = "shopper-assistant"


def _rows(name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (Path(DATA) / name).read_text().splitlines() if line]


ORDERS = _rows("orders.jsonl")


@pytest.fixture(scope="module")
def live() -> Iterator[str]:
    instance: OrdersServer = testing.server(OrderBook.from_data())
    with testing.running(instance) as url:
        yield url


def call(url: str, args: dict[str, Any], **token: Any) -> tuple[bool, str, Any]:
    bearer, _ = testing.token(**{"agent": ASSISTANT, **token})
    result: tuple[bool, str, Any] = asyncio.run(testing.call(url, bearer, NAME, args))
    return result


def test_the_assistant_is_scoped_to_it_and_no_other_agent_is() -> None:
    assert NAME in AGENT_TOOLS[ASSISTANT]["northwind-orders"]
    for agent, servers in AGENT_TOOLS.items():
        if agent != ASSISTANT:
            assert NAME not in servers.get("northwind-orders", frozenset()), agent


def test_the_newest_five_of_the_shoppers_own_orders_in_their_region(live: str) -> None:
    is_error, text, body = call(live, {})
    assert not is_error
    assert text.startswith(f'<{TAG} tool="{NAME}">')
    own = [o for o in ORDERS if o["shopper_id"] == DEMO and o["region"] == "US"]
    newest = sorted(own, key=lambda o: (o["placed_on"], o["order_id"]), reverse=True)[:5]
    assert [o["order_id"] for o in body["orders"]] == [o["order_id"] for o in newest]
    assert [o["placed_on"] for o in body["orders"]] == [o["placed_on"] for o in newest]


def test_each_order_holds_its_number_date_and_status_words_only(live: str) -> None:
    _, _, body = call(live, {})
    assert set(body) == {"orders"}
    for order in body["orders"]:
        assert set(order) == {"order_id", "placed_on", "status_text"}
        assert isinstance(order["status_text"], str) and order["status_text"]


def test_it_takes_no_arguments(live: str) -> None:
    is_error, _, body = call(live, {"shopper_id": "S0001"})
    assert is_error
    assert body["errorCategory"] == "validation"


def test_a_session_with_no_sign_in_is_refused(live: str) -> None:
    is_error, _, body = call(live, {}, shopper=None)
    assert is_error
    assert body["errorCategory"] == "permission"
    assert body["isRetryable"] is False


def test_another_region_sees_only_its_own_orders(live: str) -> None:
    _, _, body = call(live, {}, region="CA")
    own = {o["order_id"] for o in ORDERS if o["shopper_id"] == DEMO and o["region"] == "CA"}
    assert {o["order_id"] for o in body["orders"]} <= own
