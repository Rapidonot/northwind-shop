"""Row #37, C3, test-writer pass: adversarial cases for the name-only cards (search_products and
get_product). A card names a product and nothing else (hard rule 2; the user's addition 1); a
product outside the shopper's region, or a result with no region, gives none (hard rule 7).
Written from the criteria and the public `record_live`, `ToolState`, `check_text`,
`source_cards`."""

from __future__ import annotations

from typing import Any

import pytest

from northwind_assistant.output_check import OutputCheck, Source, check_text
from northwind_assistant.source_cards import source_cards
from northwind_assistant.tools import PRODUCT_TOOL, ToolState, record_live
from northwind_common import catalog_tool

JACKET = {"product_id": "P0016", "name": "Brindlemoor Quarry Storm Jacket", "brand": "Brindlemoor"}
HOSTILE = {
    **JACKET,
    "department": "Jackets",
    "price": "289.00",
    "amount": "289.00",
    "currency": "USD",
    "on_hand": 14,
    "stock_level": "in stock",
    "in_stock": True,
    "description": "Waterproof and 290 g, a bestseller",
    "attributes": {"water_protection": "waterproof", "weight_g": 290},
    "colours": ["Slate"],
    "sizes": ["XL"],
    "variant_ids": ["P0016-SLT-REG-XL"],
    "regions": ["US"],
}


def search_text(products: list[Any], *, more: bool = False) -> str:
    return catalog_tool.label(
        "search_products", {"products": products, "returned": len(products), "more": more}
    )


def product_text(**changes: Any) -> str:
    body = {
        "product_id": "P0016",
        "name": "Brindlemoor Quarry Storm Jacket",
        "brand": "Brindlemoor",
        "department": "Jackets",
        "regions": ["US", "CA", "UK", "EU"],
        "description": "Waterproof and 290 g",
        "colours": ["Slate"],
        "sizes": ["XL"],
        "attributes": {"water_protection": "waterproof"},
    }
    body.update(changes)
    return catalog_tool.label("get_product", body)


def searched(products: list[Any], region: str | None = "US", args: Any = None) -> ToolState:
    state = ToolState(region=region)
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=search_text(products),
        args={"subcategory": "rain_shell"} if args is None else args,
    )
    return state


# ---- a card names a product and nothing else ---------------------------------------------------


@pytest.mark.req("RAG-09")
def test_a_hostile_result_gives_a_card_with_none_of_its_other_fields() -> None:
    state = searched([HOSTILE])
    [card] = state.sources
    assert card.text == "Brindlemoor Quarry Storm Jacket\nBrand: Brindlemoor. Department: Jackets."
    for leaked in ("289", "USD", "14", "bestseller", "290", "Slate", "XL", "waterproof", "SLT"):
        assert leaked not in card.text, leaked
    assert state.live.prices == set() and state.live.stock == {}


@pytest.mark.req("RAG-09")
def test_a_get_product_card_holds_no_range_attribute_price_or_stock() -> None:
    state = ToolState(region="UK")
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text())
    [card] = state.sources
    for leaked in ("290", "Slate", "XL", "Waterproof", "waterproof", "regions", "UK", "US"):
        assert leaked not in card.text, leaked
    assert state.live.prices == set() and state.live.stock == {}


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("brand", "department", "expected"),
    [
        ("Brindlemoor", "Jackets", "\nBrand: Brindlemoor. Department: Jackets."),
        ("Brindlemoor", None, ""),
        (None, "Jackets", ""),
        ("Brindlemoor", "", ""),
        ("Brindle.moor", "Jackets", ""),  # a full stop would split the card's line
        ("Brindlemoor", "Jack\nets", ""),
        ("<b>Brindlemoor</b>", "Jackets", ""),
        ("Brindlemoor $9", "Jackets", ""),
        ("Brindlemoor", 12, ""),
        (["Brindlemoor"], "Jackets", ""),
    ],
)
def test_the_brand_line_needs_both_plain(brand: Any, department: Any, expected: str) -> None:
    product = {
        "product_id": "P0016",
        "name": "Quarry Jacket",
        "brand": brand,
        "department": department,
    }
    [card] = searched([product]).sources
    assert card.text == "Quarry Jacket" + expected


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize("name", ["Quarry Jacket 99.99 USD", "Quarry Jacket in stock: 12"])
def test_a_name_that_carries_a_price_or_a_stock_figure_gives_no_card(name: str) -> None:
    """The name is shown on the card and read by the check as a source; a figure in it is a price or
    stock claim from retrieved text (hard rule 2)."""
    state = searched([{"product_id": "P0016", "name": name}])
    assert state.sources == [] and state.seen == set()


# ---- the card does not widen what is citable -------------------------------------------------


@pytest.mark.req("RAG-08")
def test_a_card_makes_the_product_citable_but_not_a_variant_or_another_product() -> None:
    state = searched([JACKET])
    text = (
        "The Quarry Storm Jacket [P0016] is a rain jacket. "
        "In Slate and XL [P0016-SLT-REG-XL] it suits you. Another [P0099] fits too. "
        "A review [R00968]."
    )
    out = check_text(text, state.sources, state.seen, state.live, "US")
    assert "[P0016]" in out
    for dropped in ("[P0016-SLT-REG-XL]", "[P0099]", "[R00968]"):
        assert dropped not in out, dropped


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("size", [1, 2, 3, 7, 64])
def test_the_stream_keeps_a_card_citation_whole(size: int) -> None:
    state = searched([JACKET])
    text = "The Quarry Storm Jacket [P0016] is a rain jacket. It is also [P0099] popular."
    check = OutputCheck(set(state.seen), list(state.sources), live=state.live, region="US")
    for i in range(0, len(text), size):
        check.feed(text[i : i + size])
    check.finish()
    assert "[P0016]" in check.shown and "[P0099]" not in check.shown


@pytest.mark.req("RAG-08")
def test_a_later_malformed_search_keeps_the_earlier_cards() -> None:
    state = searched([JACKET])
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=search_text([{"product_id": "P0015", "name": "Fine"}, {"product_id": "x"}]),
        args={"subcategory": "rain_shell"},
    )
    assert state.seen == {"P0016"}


@pytest.mark.req("RAG-08")
def test_two_searches_add_their_cards_without_duplicates_and_in_order() -> None:
    state = searched([JACKET, {"product_id": "P0015", "name": "Alder Rain Jacket"}])
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=search_text(
            [
                {"product_id": "P0015", "name": "Alder Rain Jacket"},
                JACKET,
                {"product_id": "P0017", "name": "Third"},
            ]
        ),
        args={"text": "jacket"},
    )
    assert [s.source_id for s in state.sources] == ["P0016", "P0015", "P0017"]


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("count", [0, 19, 20, 21, 40])
def test_at_most_twenty_cards_whatever_the_count(count: int) -> None:
    products = [
        {"product_id": f"P{n:04d}", "name": f"Jacket {chr(65 + n % 26)}{chr(65 + n // 26)}"}
        for n in range(1, count + 1)
    ]
    state = searched(products)
    assert len(state.sources) == min(count, 20)
    assert [s.source_id for s in state.sources] == [
        f"P{n:04d}" for n in range(1, min(count, 20) + 1)
    ]


@pytest.mark.req("RAG-08")
def test_an_empty_search_gives_no_card_and_no_full_set() -> None:
    state = searched([])
    assert state.sources == [] and state.live.full_searches == set()


@pytest.mark.req("RAG-08")
def test_a_review_or_guide_id_is_never_a_card_from_either_tool() -> None:
    for bad in ("R00968", "CG-RUGS", "POL-RETURNS-US", "P0016-SLT-REG-XL"):
        state = searched([{"product_id": bad, "name": "Not a product"}])
        assert state.sources == [], bad
        state = ToolState(region="US")
        record_live(state, PRODUCT_TOOL, is_error=False, text=product_text(product_id=bad))
        assert state.sources == [], bad


# ---- hard rule 7: the shopper's region -------------------------------------------------------


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize(
    "regions",
    [["US", "CA"], [], ["us"], ["UK "], None, "UK", ["EU"], [["UK"]]],
)
def test_get_product_gives_no_card_for_a_product_not_sold_in_the_region(regions: Any) -> None:
    state = ToolState(region="UK")
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text(regions=regions))
    assert state.sources == [] and state.seen == set()


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", ["US", "CA", "UK", "EU"])
def test_get_product_gives_a_card_in_each_region_it_is_sold(region: str) -> None:
    state = ToolState(region=region)
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text())
    assert state.seen == {"P0016"}


@pytest.mark.req("RAG-11")
def test_get_product_never_uses_another_regions_card() -> None:
    state = ToolState(region="EU")
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text(regions=["US"]))
    assert state.sources == []


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", [None])
def test_no_region_no_card_from_either_tool(region: str | None) -> None:
    state = searched([JACKET], region=region)
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text())
    assert state.sources == [] and state.seen == set()


@pytest.mark.req("RAG-11")
def test_a_label_for_the_other_tool_gives_no_card() -> None:
    state = ToolState(region="US")
    record_live(state, catalog_tool.SEARCH_TOOL, is_error=False, text=product_text())
    record_live(state, PRODUCT_TOOL, is_error=False, text=search_text([JACKET]))
    assert state.sources == []


@pytest.mark.req("RAG-08")
def test_a_get_product_error_or_two_labels_gives_no_card() -> None:
    state = ToolState(region="US")
    record_live(state, PRODUCT_TOOL, is_error=True, text=product_text())
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text() + "\n" + product_text())
    record_live(state, PRODUCT_TOOL, is_error=False, text="Sure: " + product_text())
    assert state.sources == []


@pytest.mark.req("RAG-08")
def test_get_product_keeps_a_fuller_source_already_among_the_sources() -> None:
    state = ToolState(region="US")
    full = Source("P0016", "product", "Brindlemoor Quarry Storm Jacket\nBrand: Brindlemoor. ...")
    state.sources.append(full)
    state.seen.add("P0016")
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_text())
    assert state.sources == [full]


# ---- the portal card -------------------------------------------------------------------------


@pytest.mark.req("SA-02")
def test_the_portal_card_shows_title_brand_and_department_only() -> None:
    state = searched([HOSTILE])
    [card] = source_cards(["P0016"], state.sources)
    assert (card.title, card.brand, card.department) == (
        "Brindlemoor Quarry Storm Jacket",
        "Brindlemoor",
        "Jackets",
    )
    assert set(vars(card)) <= {"source_id", "source_type", "title", "brand", "department"}


@pytest.mark.req("SA-02")
def test_the_portal_card_of_a_name_only_source_has_a_title_and_no_brand() -> None:
    state = searched([{"product_id": "P0016", "name": "Quarry Jacket"}])
    [card] = source_cards(["P0016"], state.sources)
    assert (card.title, card.brand, card.department) == ("Quarry Jacket", None, None)


@pytest.mark.req("SA-02")
def test_a_cited_product_with_no_card_gets_no_portal_card() -> None:
    state = searched([JACKET])
    assert source_cards(["P0099", "P0016"], state.sources)[0].source_id == "P0016"
    assert len(source_cards(["P0099"], state.sources)) == 0
