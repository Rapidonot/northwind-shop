"""Row #37, section 1, C3 (plan `docs/reviews/2026-12-03-37-plan.md`, approved 2026-12-03): every
product a `search_products` success returns becomes a name-only card source, so a list answer can
cite
each match and the portal draws its card.

Row #16's alternatives precedent: `_name_card`, `_ALT_NAME`, `_add_cards`. A card is the product's
ID and its name only: no attribute, price or stock (hard rule 2). The user's addition 1: a card
backs
only the product's identity, never an attribute (the prompt line and the judge pin are elsewhere).
All
or none: one malformed entry adds no card. At most `MAX_LIMIT` (20), the search's own cap. A search
with `text` adds cards too (a card only lets a product be cited); completeness counting is
unchanged.
"""

from __future__ import annotations

from typing import Any

import pytest

from northwind_assistant.output_check import Source, check_text
from northwind_assistant.tools import ToolState, record_live
from northwind_common import catalog_tool

pytestmark = pytest.mark.req("RAG-08")

JACKET = {"product_id": "P0016", "name": "Brindlemoor Quarry Storm Jacket", "brand": "Brindlemoor"}
ALDER = {"product_id": "P0015", "name": "Corvane Alder Rain Jacket", "brand": "Corvane"}


def label(value: object) -> str:
    return catalog_tool.label("search_products", value)


def result(products: list[Any], *, more: bool = False) -> str:
    return label({"products": products, "returned": len(products), "more": more})


def searched(
    text: str,
    args: object = None,
    *,
    is_error: bool = False,
    region: str | None = "US",
    state: ToolState | None = None,
) -> ToolState:
    state = state or ToolState(region=region)
    if args is None:
        args = {"subcategory": "rain_shell"}
    record_live(state, catalog_tool.SEARCH_TOOL, is_error=is_error, text=text, args=args)
    return state


def test_each_returned_product_becomes_a_name_only_card() -> None:
    state = searched(result([JACKET, ALDER]))
    assert state.sources == [
        Source("P0016", "product", "Brindlemoor Quarry Storm Jacket"),
        Source("P0015", "product", "Corvane Alder Rain Jacket"),
    ]
    assert state.seen == {"P0016", "P0015"}


@pytest.mark.parametrize(
    "args",
    [
        {"text": "rain jacket"},
        {"text": "rain jacket", "water_protection": "waterproof"},
        {"subcategory": "rain_shell", "limit": 20},
        {},
    ],
)
def test_cards_come_from_any_well_formed_search_text_or_not(args: object) -> None:
    assert searched(result([JACKET]), args).seen == {"P0016"}


def test_a_search_with_more_true_still_gives_cards_but_no_full_set_count() -> None:
    state = searched(result([JACKET, ALDER], more=True))
    assert state.seen == {"P0016", "P0015"}
    assert not state.live.full_searches


def test_a_text_search_gives_cards_but_no_full_set_count() -> None:
    state = searched(result([JACKET]), {"text": "rain jacket"})
    assert state.seen == {"P0016"} and not state.live.full_searches


def test_a_card_holds_the_name_and_brand_line_never_another_field() -> None:
    """Row #37 (the user's look, cosmetic): the brand and department line joined the name, so the
    card shows them; variant IDs, attributes, prices and stock never do."""
    product = {**JACKET, "variant_ids": ["P0016-BLK-REG-M"], "department": "Jackets"}
    [card] = searched(result([product])).sources
    assert card.text == "Brindlemoor Quarry Storm Jacket\nBrand: Brindlemoor. Department: Jackets."
    assert "BLK" not in card.text


@pytest.mark.parametrize(
    "bad",
    [
        {"product_id": "P16", "name": "Short ID"},
        {"product_id": "R00968", "name": "A review ID"},
        {"product_id": "CG-RUGS", "name": "A guide ID"},
        {"product_id": "P0016", "name": "Jacket $99"},
        {"product_id": "P0016", "name": "Jacket\nWaterproof: yes"},
        {"product_id": "P0016", "name": "<b>Jacket</b>"},
        {"product_id": "P0016", "name": "12345"},
        {"product_id": "P0016", "name": ""},
        {"product_id": "P0016", "name": "x" * 121},
        {"product_id": "P0016"},
        {"name": "No ID"},
        "P0016",
    ],
)
def test_one_malformed_entry_adds_no_card_at_all(bad: Any) -> None:
    state = searched(result([JACKET, bad]))
    assert state.sources == [] and state.seen == set()


@pytest.mark.parametrize(
    ("text", "is_error", "region"),
    [
        (result([JACKET]), True, "US"),  # an error
        (result([JACKET]), False, None),  # no region
        ("not labelled", False, "US"),
        (label({"products": "P0016", "returned": 1, "more": False}), False, "US"),
        (label([JACKET]), False, "US"),
        (catalog_tool.label("get_product", {"products": [JACKET]}), False, "US"),
    ],
)
def test_nothing_but_a_labelled_search_success_gives_cards(
    text: str, is_error: bool, region: str | None
) -> None:
    state = searched(text, is_error=is_error, region=region)
    assert state.sources == [] and state.seen == set()


def test_at_most_twenty_cards() -> None:
    products = [
        {"product_id": f"P{n:04d}", "name": f"Jacket {chr(65 + n % 26)}{chr(65 + n // 26)}"}
        for n in range(1, 31)
    ]
    text = label({"products": products, "returned": 30, "more": False})
    state = searched(text)
    assert len(state.sources) == 20 and state.seen == {f"P{n:04d}" for n in range(1, 21)}


def test_a_product_already_among_the_sources_keeps_its_source() -> None:
    state = ToolState(region="US")
    full = Source("P0016", "product", "Brindlemoor Quarry Storm Jacket\nBrand: Brindlemoor.")
    state.sources.append(full)
    state.seen.add("P0016")
    searched(result([JACKET, ALDER]), state=state)
    assert state.sources == [full, Source("P0015", "product", "Corvane Alder Rain Jacket")]


def test_a_card_citation_is_kept_by_the_check() -> None:
    state = searched(result([JACKET, ALDER]))
    text = (
        "Two rain jackets fit: the Brindlemoor Quarry Storm Jacket [P0016] and the Corvane "
        "Alder [P0015]."
    )
    assert check_text(text, state.sources, state.seen, state.live, "US") == text


def test_without_the_search_the_same_citations_are_dropped() -> None:
    text = (
        "Two rain jackets fit: the Brindlemoor Quarry Storm Jacket [P0016] and the Corvane "
        "Alder [P0015]."
    )
    assert "[P0016]" not in check_text(text)
