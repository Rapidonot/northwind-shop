"""Row #36 PR 2 (the user's decision after the advisor's RAG sweep, 2026-11-28): at most one review
in a product top five, unless the query asks about reviews.

The sweep found reviews of one product taking places a product record needed ("waterproof jackets
under $150": two reviews of the Tidewick Harbor, and neither its record nor the Squall's). The cap
moves the extra reviews below the fifth place, so a longer list keeps them; it never drops a chunk,
never adds one, and keeps every other chunk's order.
"""

from __future__ import annotations

import pytest

from northwind_rag.retrieval import (
    CONTEXT_K,
    MAX_REVIEWS_IN_TOP,
    RETRIEVER_VERSION,
    RetrievedChunk,
    cap_reviews,
)

pytestmark = pytest.mark.req("RAG-03")


def chunk(kind: str, n: int) -> RetrievedChunk:
    return RetrievedChunk(f"{kind}:{n}", kind, f"{kind[0].upper()}{n:04d}", None, "text")


R1, R2, R3 = chunk("review", 1), chunk("review", 2), chunk("review", 3)
P1, P2, P3 = chunk("product", 1), chunk("product", 2), chunk("product", 3)
V1 = chunk("variant", 1)
D1 = chunk("document", 1)


def test_the_bounds() -> None:
    assert (CONTEXT_K, MAX_REVIEWS_IN_TOP, RETRIEVER_VERSION) == (5, 1, 4)


def test_one_review_stays_and_the_rest_move_below_the_fifth_place() -> None:
    ranked = [R1, P1, R2, P2, D1, R3, P3]
    assert cap_reviews(ranked, "waterproof jackets under $150") == [R1, P1, P2, D1, P3, R2, R3]
    # Below the top, the original order: a later non-review stays ahead of a later review.
    longer = [R1, P1, R2, P2, D1, P3, chunk("product", 4), R3, chunk("product", 5)]
    assert cap_reviews(longer, "jackets")[5:] == [R2, chunk("product", 4), R3, chunk("product", 5)]


def test_a_variant_counts_as_a_product() -> None:
    ranked = [R1, R2, V1, D1, R3]
    assert cap_reviews(ranked, "a blue jacket in M") == [R1, V1, D1, R2, R3]


@pytest.mark.parametrize(
    "query",
    [
        "What do reviewers say about the Larchpell Organic Percale Sheet Set?",
        "Any reviews of the Tidewick Harbor?",
        "What ratings does it have?",
        "What do people say about the fit?",
        "customer feedback on the Squall",
        # The user's additions (2026-11-28): complaints, top/best/highest/highly rated, a number
        # with stars, recommend(ed).
        "Any complaints about the Squall?",
        "Is there a complaint about the zip?",
        "Show me top-rated rain jackets",
        "your best-rated sheets",
        "the highest-rated rug",
        "highly rated throws",
        "4 star jackets",
        "a 5-star duvet",
        "4.5 stars or more",
        "a five-star jacket",
        "What do you recommend for rain?",
        "recommended down jackets",
    ],
)
def test_a_question_about_reviews_is_not_capped(query: str) -> None:
    ranked = [R1, P1, R2, R3, D1]
    assert cap_reviews(ranked, query) == ranked


def test_a_top_five_with_no_product_is_not_capped() -> None:
    ranked = [R1, D1, R2, R3, chunk("document", 2)]
    assert cap_reviews(ranked, "returns policy") == ranked


def test_reviews_still_fill_places_nothing_else_can() -> None:
    ranked = [R1, P1, R2, R3]
    assert cap_reviews(ranked, "jackets") == [R1, P1, R2, R3]
    ranked = [P1, R1, R2, R3, R1.__class__("review:9", "review", "R0009", None, "t"), P2]
    out = cap_reviews(ranked, "jackets")
    assert out[:3] == [P1, R1, P2] and sorted(c.chunk_id for c in out) == sorted(
        c.chunk_id for c in ranked
    )


def test_it_is_a_permutation_of_its_input() -> None:
    ranked = [R1, R2, R3, P1, P2, P3, D1, V1]
    out = cap_reviews(ranked, "jackets")
    assert sorted(c.chunk_id for c in out) == sorted(c.chunk_id for c in ranked)
    assert [c for c in out if c.source_type != "review"] == [
        c for c in ranked if c.source_type != "review"
    ]


@pytest.mark.parametrize(
    "query",
    ["UPF-rated shirts", "a star print jacket", "jackets people like", "find me a rug", "jackets"],
)
def test_other_queries_are_capped(query: str) -> None:
    ranked = [R1, P1, R2, R3, D1]
    assert cap_reviews(ranked, query) == [R1, P1, D1, R2, R3]
