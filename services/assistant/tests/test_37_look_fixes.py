"""Row #37, the fixes from the user's dev-scratch look (2026-12-03), fail-first:

1. L11 (EV-199's class): "<N> <products> in our catalog are/have …" is a completeness claim. D5
   holds: it passes only when its sentence cites products, all from one full search with that
   count.
2. L12 (EV-257's class): "<products> in our catalog … are all <attribute>" states no count, so no
   search backs it: dropped (the prompt also says never "all" about a partial list).
3. L13: `get_product` gives a name-only card too (for a product sold in the shopper's region), so a
   one-product answer can cite its product and the portal draws its card.
Cosmetic: a name-only card carries the result's brand and department line, so the card shows
"Brand · Department" (`source_cards`).
"""

from __future__ import annotations

from typing import Any

import pytest

from northwind_assistant import turn
from northwind_assistant.output_check import (
    FullSearch,
    LiveValues,
    OutputCheck,
    Source,
    check_text,
    hits,
)
from northwind_assistant.source_cards import source_cards
from northwind_assistant.tools import ToolState, record_live
from northwind_common import catalog_tool

FLEECES = FullSearch(3, frozenset({"P0040", "P0041", "P0042"}))
SEEN = {"P0035", "P0040", "P0041", "P0042", "P0043", "R00012"}
TAIL = " It is warm [P0035]."
PRODUCT_TOOL = f"mcp__{catalog_tool.SERVER_NAME}__get_product"


def checked(text: str, *records: FullSearch) -> str:
    return check_text(text, seen=SEEN, live=LiveValues(full_searches=set(records)))


def streamed(text: str, size: int, *records: FullSearch) -> str:
    check = OutputCheck(set(SEEN), [], live=LiveValues(full_searches=set(records)))
    for i in range(0, len(text), size):
        check.feed(text[i : i + size])
    check.finish()
    return check.shown


# ---- 1. L11: "<N> <products> in our catalog …" ------------------------------------------------

L11 = "Three fleeces in our catalog are listed as running small."


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "claim",
    [
        L11,  # the look's exact sentence (L11)
        "Exactly three fleeces in the catalog are described as running small.",  # EV-199
        "Two of the jackets in our catalog are waterproof.",
        "**Three** fleeces in our range run small.",
        "Three fleeces in our catalog [P0040][P0041][P0043] are listed as running small.",  # P0043
    ],
)
def test_a_counted_catalog_claim_with_no_matching_search_is_dropped(claim: str) -> None:
    assert hits(claim + TAIL, (), SEEN, LiveValues(full_searches={FLEECES})).get("completeness")
    assert checked(claim + TAIL, FLEECES) == TAIL.strip()


BACKED = "Three fleeces in our catalog [P0040][P0041][P0042] are listed as running small."


@pytest.mark.req("RAG-08")
def test_the_claim_citing_its_searchs_products_passes() -> None:
    assert checked(BACKED + TAIL, FLEECES) == BACKED + TAIL
    assert checked(BACKED + TAIL) == TAIL.strip()  # no search: dropped


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13, 64, 500])
@pytest.mark.parametrize("record", [(), (FLEECES,)])
def test_the_stream_decides_as_the_whole_text(size: int, record: tuple[FullSearch, ...]) -> None:
    for text in (L11 + TAIL, BACKED + TAIL):
        assert streamed(text, size, *record) == checked(text, *record)


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "text",
    [
        "Here are three fleeces in our catalog that run small:\n- the Heath [P0040]",
        "I found three fleeces in our catalog [P0040][P0041][P0042].",
        "One review says it runs small [R00012].",
        "The Heath [P0040] is one of three fleeces I found.",
        "The Heath has three zip pockets [P0040].",
    ],
)
def test_a_count_after_other_words_or_outside_the_catalog_passes(text: str) -> None:
    assert checked(text) == text


# ---- 2. L12: "… in our catalog … are all <attribute>" -----------------------------------------

L12 = "The fleeces in our catalog that I can see are all made from recycled polyester:"


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize(
    "claim",
    [
        L12 + "\n- the Heath [P0040]\n",  # the look's exact sentence (L12)
        "The jackets in our catalog are all waterproof [P0040].",
        "The fleeces in our range are all recycled.",
    ],
)
def test_are_all_over_the_catalog_is_dropped_even_after_a_full_search(claim: str) -> None:
    out = checked(claim + TAIL, FLEECES)
    assert "all" not in out.replace("Heath", ""), out


@pytest.mark.req("RAG-08")
def test_the_list_after_a_dropped_are_all_intro_stays() -> None:
    out = checked(L12 + "\n- the Heath [P0040]\n- the Spindle [P0041]")
    assert out.strip() == "- the Heath [P0040]\n- the Spindle [P0041]"


@pytest.mark.req("RAG-08")
@pytest.mark.parametrize("text", ["They are all warm [P0040].", "All three are listed below."])
def test_are_all_without_the_catalog_scope_is_not_this_form(text: str) -> None:
    assert checked(text) == text


# ---- the group stays within the hold window ------------------------------------------------------


@pytest.mark.req("RAG-08")
def test_every_completeness_pattern_fits_the_hold_window() -> None:
    from northwind_assistant.output_check import PATTERNS, L

    gap = " " * 5
    worst = [
        f"exactly twelve{'x' * 24}in{gap}the{gap}catalogue ",
        f"twelve {'x' * 24}in{gap}the{gap}collection ",
        f"in{gap}our{gap}collection{'x' * 28}are{gap}all ",
        f"only{'x' * 32}in{gap}our{gap}collection ",
        f"we{gap}only{gap}list{gap}abcdefghijklmno.",
    ]
    widest = 0
    for text in worst:
        for pattern in (p for p in PATTERNS if p.cls == "completeness"):
            for found in pattern.regex.finditer(text):
                widest = max(widest, len(found.group()))
    assert 0 < widest <= L, widest


# ---- 3. L13: get_product gives a name-only card ------------------------------------------------


def product_result(**changes: Any) -> str:
    body: dict[str, Any] = {
        "product_id": "P0035",
        "name": "Corvane Ridge Fleece Jacket",
        "brand": "Corvane",
        "department": "Fleece",
        "regions": ["US", "CA", "UK", "EU"],
        "colours": ["Navy"],
        "description": "A mid layer.",
        "attributes": {"material": "polyester"},
    }
    body.update(changes)
    return catalog_tool.label("get_product", body)


@pytest.mark.req("RAG-08")
def test_get_product_gives_a_card_with_its_brand_line() -> None:
    state = ToolState(region="US")
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_result())
    assert state.seen == {"P0035"}
    [card] = state.sources
    assert card == Source(
        "P0035", "product", "Corvane Ridge Fleece Jacket\nBrand: Corvane. Department: Fleece."
    )
    assert "polyester" not in card.text and "Navy" not in card.text and "mid layer" not in card.text


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize(
    ("changes", "region", "is_error"),
    [
        ({"regions": ["US", "CA"]}, "UK", False),  # not sold in the shopper's region
        ({"regions": "US"}, "US", False),
        ({"product_id": "X1"}, "US", False),
        ({"name": "Jacket $99"}, "US", False),
        ({}, "US", True),
        ({}, None, False),
    ],
)
def test_no_card_otherwise(changes: dict[str, Any], region: str | None, is_error: bool) -> None:
    state = ToolState(region=region)
    record_live(state, PRODUCT_TOOL, is_error=is_error, text=product_result(**changes))
    assert state.sources == [] and state.seen == set()


@pytest.mark.req("RAG-08")
def test_the_turn_reads_get_product_results() -> None:
    assert PRODUCT_TOOL in turn._LIVE_TOOLS


@pytest.mark.req("RAG-08")
def test_a_one_product_answer_citing_it_keeps_the_citation() -> None:
    state = ToolState(region="US")
    record_live(state, PRODUCT_TOOL, is_error=False, text=product_result())
    text = "The Corvane Ridge Fleece Jacket [P0035] comes in Navy."
    assert check_text(text, state.sources, state.seen, state.live, "US") == text


# ---- cosmetic: the card's brand and department line ------------------------------------------


@pytest.mark.req("SA-02")
def test_a_search_card_shows_brand_and_department() -> None:
    state = ToolState(region="US")
    product = {
        "product_id": "P0133",
        "name": "Halvardine Home Orchard Sheet Set",
        "brand": "Halvardine Home",
        "department": "Bedding",
    }
    body = {"products": [product], "returned": 1, "more": True}
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=catalog_tool.label("search_products", body),
        args={"subcategory": "sheets"},
    )
    [card] = source_cards(["P0133"], state.sources)
    assert (card.title, card.brand, card.department) == (
        "Halvardine Home Orchard Sheet Set",
        "Halvardine Home",
        "Bedding",
    )


@pytest.mark.req("SA-02")
def test_a_bad_brand_or_department_leaves_the_name_alone() -> None:
    state = ToolState(region="US")
    product = {
        "product_id": "P0133",
        "name": "Orchard Sheet Set",
        "brand": "<b>",
        "department": "Bedding",
    }
    body = {"products": [product], "returned": 1, "more": True}
    record_live(
        state,
        catalog_tool.SEARCH_TOOL,
        is_error=False,
        text=catalog_tool.label("search_products", body),
        args={"subcategory": "sheets"},
    )
    assert state.sources == [Source("P0133", "product", "Orchard Sheet Set")]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("brand", "department"),
    [
        ("Corvane 120 USD", "Fleece"),
        ("Corvane", "Jackets 3 left"),
        ("Corvane", "Fleece 4111111111111111"),
    ],
)
def test_l1_a_brand_or_department_with_a_digit_leaves_the_name_alone(
    brand: str, department: str
) -> None:
    """Security review L1: the second line follows the name's no-digit rule."""
    state = ToolState(region="US")
    record_live(
        state,
        PRODUCT_TOOL,
        is_error=False,
        text=product_result(brand=brand, department=department),
    )
    assert state.sources == [Source("P0035", "product", "Corvane Ridge Fleece Jacket")]
