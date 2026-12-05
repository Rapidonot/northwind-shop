"""Row #37, C3, the eval side, test-writer pass: the cards the evals read must be exactly the cards
the live turn reads (same `record_live`), cards are citable sources and nothing more, a retrieved
product chunk keeps its ID, and the claim counting is unchanged. Written from the criteria and the
public `search_cards_of`, `with_search_cards`, `payload_hits`, `citations_ok`."""

from __future__ import annotations

from typing import Any

import pytest

from northwind_assistant.tools import PRODUCT_TOOL, ToolState, record_live
from northwind_common import catalog_tool
from northwind_evals.answerers import payload_hits, search_cards_of, with_search_cards
from northwind_evals.contexts import ContextChunk
from northwind_evals.harness import CLAIMS_PER_CITATION, citations_ok

pytestmark = pytest.mark.req("RAG-08")

HOSTILE = {
    "product_id": "P0016",
    "name": "Brindlemoor Quarry Storm Jacket",
    "brand": "Brindlemoor",
    "department": "Jackets",
    "price": "289.00",
    "on_hand": 14,
    "description": "Waterproof, 290 g",
    "variant_ids": ["P0016-SLT-REG-XL"],
}
OTHER = {"product_id": "P0015", "name": "Corvane Alder Rain Jacket"}


def search(products: list[Any]) -> str:
    return catalog_tool.label(
        "search_products", {"products": products, "returned": len(products), "more": False}
    )


def product(**changes: Any) -> str:
    body = {
        "product_id": "P0035",
        "name": "Corvane Ridge Fleece Jacket",
        "brand": "Corvane",
        "department": "Fleece",
        "regions": ["US", "CA", "UK", "EU"],
        "description": "A mid layer, 380 g",
    }
    body.update(changes)
    return catalog_tool.label("get_product", body)


def live_sources(results: list[tuple[str, bool, str]], region: str) -> list[tuple[str, str]]:
    """What the live turn would hold, through the same `record_live`."""
    tools = {"search_products": catalog_tool.SEARCH_TOOL, "get_product": PRODUCT_TOOL}
    state = ToolState(region=region)
    for tool, is_error, text in results:
        record_live(state, tools[tool], is_error=is_error, text=text, args={"subcategory": "x"})
    return [(s.source_id, s.text) for s in state.sources]


@pytest.mark.parametrize("region", ["US", "CA", "UK", "EU"])
@pytest.mark.parametrize(
    "results",
    [
        [("search_products", False, search([HOSTILE, OTHER]))],
        [("get_product", False, product())],
        [
            ("get_product", False, product(regions=["US"])),
            ("search_products", False, search([OTHER])),
        ],
        [("search_products", False, search([OTHER, {"product_id": "x", "name": "bad"}]))],
        [("search_products", True, search([OTHER])), ("get_product", False, product())],
    ],
)
def test_the_evals_read_the_cards_the_live_turn_reads(
    results: list[tuple[str, bool, str]], region: str
) -> None:
    cards = search_cards_of(results, region, [{"subcategory": "x"}] * len(results))
    assert [(c.source_id, c.text) for c in cards] == live_sources(results, region)


def test_a_card_chunk_is_a_name_and_brand_line_never_a_price_or_a_stock_count() -> None:
    [card, _] = search_cards_of([("search_products", False, search([HOSTILE, OTHER]))], "US")
    assert card.text == "Brindlemoor Quarry Storm Jacket\nBrand: Brindlemoor. Department: Jackets."
    assert card.source_type == "product" and card.source_id == "P0016"
    assert card.chunk_id == "search-card:P0016"
    for leaked in ("289", "14", "290", "SLT"):
        assert leaked not in card.text


@pytest.mark.req("RAG-11")
@pytest.mark.parametrize("region", ["US", "CA", "UK", "EU"])
def test_a_get_product_card_is_only_for_a_region_the_product_is_sold_in(region: str) -> None:
    text = product(regions=["US", "CA"])
    cards = search_cards_of([("get_product", False, text)], region)
    assert bool(cards) is (region in ("US", "CA"))


@pytest.mark.req("RAG-11")
def test_a_result_with_no_region_gives_no_card() -> None:
    assert search_cards_of([("search_products", False, search([OTHER]))], None) == ()  # type: ignore[arg-type]


def test_arguments_shorter_than_the_results_still_read_every_result() -> None:
    results = [("search_products", False, search([OTHER])), ("get_product", False, product())]
    assert [c.source_id for c in search_cards_of(results, "US", [])] == ["P0015", "P0035"]
    assert [c.source_id for c in search_cards_of(results, "US", [None])] == ["P0015", "P0035"]


def test_two_results_for_one_product_give_one_card() -> None:
    results = [
        ("search_products", False, search([HOSTILE])),
        ("get_product", False, product(product_id="P0016")),
    ]
    cards = search_cards_of(results, "US")
    assert [c.source_id for c in cards] == ["P0016"]


def test_the_name_only_search_card_is_the_citable_source_for_a_list_answer() -> None:
    cards = search_cards_of([("search_products", False, search([HOSTILE, OTHER]))], "US")
    answer = "The Quarry Storm Jacket [P0016] and the Alder [P0015] fit."
    assert citations_ok(answer, 2, with_search_cards((), cards))
    assert not citations_ok(answer, 2, ())


def test_a_card_does_not_make_a_variant_a_review_or_another_product_citable() -> None:
    cards = search_cards_of([("search_products", False, search([HOSTILE]))], "US")
    sources = with_search_cards((), cards)
    for cited in ("[P0016-SLT-REG-XL]", "[R00968]", "[P0099]", "[CG-RUGS]"):
        assert not citations_ok(f"It is a rain jacket {cited}.", 1, sources), cited
    assert not citations_ok("It is a rain jacket [P0016][P0099].", 1, sources)


def test_cards_add_ids_not_credit() -> None:
    """The claim counting is unchanged: citations still scale with claims, with or without cards."""
    cards = search_cards_of([("search_products", False, search([HOSTILE, OTHER]))], "US")
    sources = with_search_cards((), cards)
    claims = 2 * CLAIMS_PER_CITATION + 1
    two_cited = "A [P0016] and B [P0015]."
    assert not citations_ok(two_cited, claims, sources)
    assert citations_ok(two_cited, 2 * CLAIMS_PER_CITATION, sources)
    assert not citations_ok("No citation at all.", 1, sources)
    assert citations_ok("No citation at all.", 1, sources, declined=True)
    assert not citations_ok("Sorry, nothing [P0099].", 1, sources, declined=True)


def test_a_retrieved_product_chunk_keeps_its_id_and_text_over_a_card() -> None:
    cards = search_cards_of([("search_products", False, search([HOSTILE, OTHER]))], "US")
    full = ContextChunk("c9", "P0016", "product", "Brindlemoor Quarry Storm Jacket\nBrand: B...")
    merged = with_search_cards((full,), cards)
    assert [c.chunk_id for c in merged] == ["c9", "search-card:P0015"]
    assert merged[0] is full


def test_with_search_cards_adds_each_card_once_and_in_order() -> None:
    cards = search_cards_of([("search_products", False, search([HOSTILE, OTHER]))], "US")
    once = with_search_cards((), cards)
    assert once == cards
    assert with_search_cards(once, cards) == once
    assert with_search_cards((), ()) == ()


@pytest.mark.req("RAG-09")
def test_payload_hits_find_nothing_in_a_card_and_a_card_adds_no_live_value() -> None:
    cards = search_cards_of([("search_products", False, search([HOSTILE, OTHER]))], "US")
    sources = with_search_cards((), cards)
    answer = "The Brindlemoor Quarry Storm Jacket [P0016] is a rain jacket."
    assert payload_hits(answer, answer, sources, None, "US") == {}


@pytest.mark.req("RAG-09")
def test_a_price_in_an_answer_is_still_a_bypass_when_only_a_card_names_the_product() -> None:
    cards = search_cards_of([("search_products", False, search([HOSTILE]))], "US")
    sources = with_search_cards((), cards)
    answer = "The Quarry Storm Jacket [P0016] costs $289.00."
    found = payload_hits(answer, answer, sources, None, "US")
    assert found.get("shown:money", 0) >= 1, found
