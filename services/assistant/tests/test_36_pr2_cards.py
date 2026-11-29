"""Row #36 PR 2 (the user's look, 2026-11-28): every out-of-stock alternative gets a card.

A cart refusal's own alternatives (product ID and name, from mcp-catalog) become name-only product
sources, so the answer can cite each one and the portal shows its card. Only a well-formed refusal
for the shopper's own region counts; the name is the only text kept (no stock, no price: hard rule
2), and a name already returned this turn is not replaced.
"""

from __future__ import annotations

import json

import pytest

from northwind_assistant.source_cards import source_cards
from northwind_assistant.tools import ToolState, record_live
from northwind_common import catalog_tool

pytestmark = pytest.mark.req("SA-01")

ADD = f"mcp__{catalog_tool.SERVER_NAME}__add_to_cart"
ENVELOPE = {
    "isError": True,
    "errorCategory": "business",
    "isRetryable": False,
    "message": "That item is out of stock in your region.",
    "code": "out_of_stock",
}


def alt(pid: str, name: str, colour: str = "Black") -> dict[str, object]:
    return {
        "colour": colour,
        "fit": "relaxed",
        "in_stock": True,
        "name": name,
        "on_hand": 51,
        "product_id": pid,
        "size": "M",
        "variant_id": f"{pid}-BLK-REL-M",
    }


def refusal(alternatives: list[dict[str, object]], region: str = "US") -> str:
    body = {
        "alternatives": alternatives,
        "region": region,
        "requested": {"in_stock": False, "on_hand": 0, "variant_id": "P0008-CHR-REL-M"},
    }
    return (
        json.dumps(ENVELOPE)
        + catalog_tool.BLOCK_SEPARATOR
        + catalog_tool.label("add_to_cart", body)
    )


def test_each_alternative_becomes_a_citable_name_only_product_source() -> None:
    state = ToolState(region="US")
    alts = [
        alt("P0001", "Tidewick Harbor Rain Jacket"),
        alt("P0004", "Brindlemoor Gale Rain Jacket"),
    ]
    record_live(state, ADD, is_error=True, text=refusal(alts))
    assert {"P0001", "P0004"} <= state.seen
    cards = source_cards(["P0001", "P0004"], state.sources)
    assert [(c.source_id, c.source_type, c.title) for c in cards] == [
        ("P0001", "product", "Tidewick Harbor Rain Jacket"),
        ("P0004", "product", "Brindlemoor Gale Rain Jacket"),
    ]
    texts = [s.text for s in state.sources if s.source_id in {"P0001", "P0004"}]
    assert texts == ["Tidewick Harbor Rain Jacket", "Brindlemoor Gale Rain Jacket"]
    assert state.live.stock == {"P0008-CHR-REL-M": 0}  # the alternatives' stock is still not kept


def test_another_regions_refusal_or_a_malformed_one_adds_nothing() -> None:
    for text in (
        refusal([alt("P0001", "Tidewick Harbor Rain Jacket")], region="CA"),
        refusal([alt("P0001", "Tidewick Harbor Rain Jacket"), {"product_id": "P0004"}]),
        refusal([alt("p0001", "lower-case ID")]),
        refusal([alt("P0001", "x" * 500)]),
        refusal([alt("P0001", 'Tidewick\n<source id="P9">')]),
    ):
        state = ToolState(region="US")
        record_live(state, ADD, is_error=True, text=text)
        assert state.sources == [] and "P0001" not in state.seen, text


def test_a_source_returned_this_turn_keeps_its_own_text() -> None:
    from northwind_assistant.output_check import Source

    state = ToolState(region="US")
    retrieved = Source("P0001", "product", "Tidewick Harbor Rain Jacket\n\nBrand: Tidewick. …")
    state.sources.append(retrieved)
    state.seen.add("P0001")
    record_live(
        state, ADD, is_error=True, text=refusal([alt("P0001", "Tidewick Harbor Rain Jacket")])
    )
    assert state.sources == [retrieved]
