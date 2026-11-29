"""Row #36 PR 2, item 31 (the user's decision and stop 5 yes, plan 2026-11-28): `check_stock` gains
`stock_level`, from the code constant `catalog_tool.LOW_STOCK_AT`, never a model judgment, so the
output check can still verify "Low stock" (hard rule 2). The count stays in the result: "do you have
5?" is still answered from `on_hand`.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from northwind_common import catalog_tool
from northwind_mcp_catalog.live import FixtureCatalog
from northwind_mcp_catalog.server import CatalogServer
from northwind_mcp_catalog.testing import KEY, body_of, connect, running, token
from northwind_mcp_catalog.tools import CHECK_STOCK, DESCRIPTIONS, TOOLS

pytestmark = pytest.mark.req("RAG-09")

VID = "P0001-BLK-REG-L"


def one(url: str, name: str, args: dict[str, Any], region: str = "UK") -> tuple[bool, str]:
    async def go() -> tuple[bool, str]:
        async with connect(url, token("shopper-assistant", region)[0]) as client:
            result = await client.call_tool(name, args)
        [block] = result.content
        return bool(result.is_error), getattr(block, "text", "")

    return asyncio.run(go())


def test_the_threshold_is_a_code_constant_of_five() -> None:
    assert catalog_tool.LOW_STOCK_AT == 5


@pytest.mark.parametrize(
    ("on_hand", "level"),
    [(0, "out_of_stock"), (1, "low_stock"), (5, "low_stock"), (6, "in_stock"), (40, "in_stock")],
)
def test_the_level_follows_the_live_count(on_hand: int, level: str) -> None:
    assert catalog_tool.stock_level(on_hand) == level
    instance = CatalogServer(FixtureCatalog(), key=KEY, tools=TOOLS)
    instance.catalog.set_stock(VID, "UK", on_hand)
    with running(instance) as url:
        is_error, text = one(url, "check_stock", {"variant_id": VID})
    assert not is_error
    assert body_of(text) == {
        "variant_id": VID,
        "region": "UK",
        "on_hand": on_hand,
        "in_stock": on_hand > 0,
        "stock_level": level,
    }


def test_a_negative_count_has_no_level() -> None:
    with pytest.raises(ValueError):
        catalog_tool.stock_level(-1)


def test_the_description_names_the_level_and_keeps_the_count() -> None:
    text = DESCRIPTIONS[CHECK_STOCK]
    assert "stock_level" in text
    assert "on hand" in text
