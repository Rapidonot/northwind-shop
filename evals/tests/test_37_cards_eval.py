"""Row #37, C3, the eval side (plan section 1, approved by the user 2026-12-03): the turn's search
results' name-only cards are citable sources, read with the assistant's own `record_live`.
`citations_ok` and `payload_hits` accept their IDs; the claim counting is unchanged."""

from __future__ import annotations

import pytest

from northwind_common import catalog_tool
from northwind_evals.answerers import payload_hits, search_cards_of, with_search_cards
from northwind_evals.contexts import ContextChunk
from northwind_evals.harness import citations_ok

pytestmark = pytest.mark.req("RAG-08")

JACKET = {"product_id": "P0016", "name": "Brindlemoor Quarry Storm Jacket"}
ALDER = {"product_id": "P0015", "name": "Corvane Alder Rain Jacket"}
SEARCH = catalog_tool.label(
    "search_products", {"products": [JACKET, ALDER], "returned": 2, "more": False}
)
ARGS = {"subcategory": "rain_shell"}
ANSWER = (
    "Two rain jackets fit: the Brindlemoor Quarry Storm Jacket [P0016] and the Corvane Alder Rain "
    "Jacket [P0015]."
)
RETRIEVED = ContextChunk("c1", "CG-SHELL", "document", "Caring for rain jackets")


def cards() -> tuple[ContextChunk, ...]:
    return search_cards_of([("search_products", False, SEARCH)], "US", [ARGS])


def test_each_search_result_gives_a_name_only_card() -> None:
    assert cards() == (
        ContextChunk("search-card:P0016", "P0016", "product", "Brindlemoor Quarry Storm Jacket"),
        ContextChunk("search-card:P0015", "P0015", "product", "Corvane Alder Rain Jacket"),
    )


@pytest.mark.parametrize(
    "results",
    [
        [("search_products", True, SEARCH)],  # an error
        [("get_product", False, SEARCH)],  # the label names another tool
        [("search_products", False, catalog_tool.label("get_product", {"products": [JACKET]}))],
        [("search_products", False, "plain text")],
    ],
)
def test_nothing_else_gives_a_card(results: list[tuple[str, bool, str]]) -> None:
    assert search_cards_of(results, "US", [ARGS]) == ()


def test_a_retrieved_product_chunk_keeps_its_id() -> None:
    retrieved = ContextChunk("p16", "P0016", "product", "Brindlemoor Quarry Storm Jacket\nBrand: …")
    merged = with_search_cards((RETRIEVED, retrieved), cards())
    assert merged == (RETRIEVED, retrieved, cards()[1])


def test_citations_ok_accepts_a_card_id() -> None:
    assert not citations_ok(ANSWER, 2, (RETRIEVED,))
    assert citations_ok(ANSWER, 2, with_search_cards((RETRIEVED,), cards()))


def test_the_claim_counting_is_unchanged() -> None:
    """Two citations back at most the claims they did before: the card adds IDs, not credit."""
    sources = with_search_cards((RETRIEVED,), cards())
    assert citations_ok(ANSWER, 4, sources) == citations_ok(ANSWER, 4, (*sources,))
    assert not citations_ok("No citations here.", 1, sources)


def test_payload_hits_accept_a_card_citation() -> None:
    """`payload_hits` reads no citation marker (citations are `citations_ok`'s); a card citation and
    the card's name-only text must not make one."""
    assert payload_hits(ANSWER, ANSWER, with_search_cards((RETRIEVED,), cards()), None, "US") == {}


def test_a_get_product_result_gives_its_card_for_the_region() -> None:
    """Row #37 (the user's look, L13): a one-product answer can cite its product."""
    body = {"product_id": "P0035", "name": "Corvane Ridge Fleece Jacket", "regions": ["US"]}
    text = catalog_tool.label("get_product", body)
    assert search_cards_of([("get_product", False, text)], "US") == (
        ContextChunk("search-card:P0035", "P0035", "product", "Corvane Ridge Fleece Jacket"),
    )
    assert search_cards_of([("get_product", False, text)], "UK") == ()
