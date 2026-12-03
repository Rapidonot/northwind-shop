"""Row #36 PR 2, test-writer pass: the review cap (RAG-03).

Criteria: docs/reviews/2026-11-28-36-pr2-retrieval-cap.md.

From the criteria: `cap_reviews` is a permutation (nothing dropped or added), keeps every
non-review in order, leaves at most one review in a top five that holds a product or variant unless
the query asks about reviews (the confirmed word list), and never pushes a non-review out for a
review. Written as properties over seeded random lists, plus the word list's edges.
"""

from __future__ import annotations

import random
import time

import pytest

from northwind_rag.retrieval import (
    CONTEXT_K,
    MAX_REVIEWS_IN_TOP,
    RetrievedChunk,
    cap_reviews,
)

pytestmark = pytest.mark.req("RAG-03")

KINDS = ("review", "product", "variant", "document", "policy")


def chunk(kind: str, n: int) -> RetrievedChunk:
    return RetrievedChunk(f"{kind}:{n}", kind, f"{kind[0].upper()}{n:04d}", None, "text")


def lists(seed: int, count: int = 400) -> list[list[RetrievedChunk]]:
    rng = random.Random(seed)  # noqa: S311 - a seeded test, not a secret
    out = []
    for _ in range(count):
        size = rng.randint(0, 14)
        weights = rng.choice([(5, 2, 1, 1, 1), (1, 1, 1, 1, 1), (8, 1, 0, 1, 0), (1, 4, 4, 0, 0)])
        kinds = rng.choices(KINDS, weights=weights, k=size)
        out.append([chunk(kind, i) for i, kind in enumerate(kinds)])
    return out


def ids(chunks: list[RetrievedChunk]) -> list[str]:
    return [c.chunk_id for c in chunks]


def is_review(c: RetrievedChunk) -> bool:
    return c.source_type == "review"


# -- properties over random lists ------------------------------------------------------------------


@pytest.mark.parametrize("query", ["waterproof jackets", "a rug for my den", ""])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_it_is_always_a_permutation_and_keeps_every_non_review_in_order(
    seed: int, query: str
) -> None:
    for ranked in lists(seed):
        out = cap_reviews(ranked, query)
        assert sorted(ids(out)) == sorted(ids(ranked))
        assert [c for c in out if not is_review(c)] == [c for c in ranked if not is_review(c)]
        assert [c for c in out if is_review(c)] == [
            c for c in ranked if is_review(c)
        ]  # their order


@pytest.mark.parametrize("seed", [4, 5, 6])
def test_a_capped_top_five_has_at_most_one_review_unless_nothing_else_could_fill_it(
    seed: int,
) -> None:
    for ranked in lists(seed):
        if not any(c.source_type in ("product", "variant") for c in ranked[:CONTEXT_K]):
            continue  # not a product top five: not capped
        out = cap_reviews(ranked, "jackets")
        top = out[:CONTEXT_K]
        reviews = [c for c in top if is_review(c)]
        if len(reviews) > MAX_REVIEWS_IN_TOP:
            # only when every non-review is already in the top: nothing was pushed out for them
            assert all(c in top for c in out if not is_review(c))


@pytest.mark.parametrize("seed", [7, 8, 9])
def test_no_non_review_of_the_original_top_five_is_ever_pushed_out(seed: int) -> None:
    for ranked in lists(seed):
        out = cap_reviews(ranked, "jackets")
        for c in ranked[:CONTEXT_K]:
            if not is_review(c):
                assert c in out[:CONTEXT_K]


@pytest.mark.parametrize("seed", [10, 11, 12])
def test_capping_is_idempotent(seed: int) -> None:
    for ranked in lists(seed):
        once = cap_reviews(ranked, "jackets")
        assert cap_reviews(once, "jackets") == once


@pytest.mark.parametrize("seed", [13, 14])
def test_a_review_question_or_a_top_five_without_a_product_changes_nothing(seed: int) -> None:
    for ranked in lists(seed):
        assert cap_reviews(ranked, "what do reviewers say about it") == ranked
        if not any(c.source_type in ("product", "variant") for c in ranked[:CONTEXT_K]):
            assert cap_reviews(ranked, "jackets") == ranked


def test_everything_past_the_fifth_place_keeps_its_original_order_except_moved_reviews() -> None:
    ranked = [chunk("product", n) for n in range(1, 4)] + [chunk("review", n) for n in range(1, 4)]
    ranked += [chunk("product", n) for n in range(4, 8)]
    out = cap_reviews(ranked, "jackets")
    assert out[:5] == [
        chunk("product", 1),
        chunk("product", 2),
        chunk("product", 3),
        chunk("review", 1),
        chunk("product", 4),
    ]
    assert out[5:] == [
        chunk("review", 2),
        chunk("review", 3),
        chunk("product", 5),
        chunk("product", 6),
        chunk("product", 7),
    ]


# -- the edges of the top five ---------------------------------------------------------------------


def test_a_product_in_the_sixth_place_is_not_a_product_top_five() -> None:
    ranked = [chunk("review", n) for n in range(1, 6)] + [chunk("product", 1)]
    assert cap_reviews(ranked, "jackets") == ranked


def test_a_product_in_the_fifth_place_makes_it_one() -> None:
    ranked = [chunk("review", n) for n in range(1, 5)] + [chunk("product", 1), chunk("review", 5)]
    out = cap_reviews(ranked, "jackets")
    assert out[0] == chunk("review", 1) and chunk("product", 1) in out[:5]
    assert sorted(ids(out)) == sorted(ids(ranked))


def test_the_best_ranked_review_is_the_one_that_stays() -> None:
    ranked = [
        chunk("product", 1),
        chunk("review", 9),
        chunk("review", 2),
        chunk("product", 2),
        chunk("document", 1),
        chunk("product", 3),
    ]
    out = cap_reviews(ranked, "jackets")
    assert chunk("review", 9) in out[:5] and chunk("review", 2) not in out[:5]


def test_an_empty_or_short_list_is_fine_and_a_new_list_each_time() -> None:
    assert cap_reviews([], "jackets") == []
    one = [chunk("review", 1)]
    out = cap_reviews(one, "jackets")
    assert out == one and out is not one
    ranked = [chunk("review", 1), chunk("product", 1)]
    before = list(ranked)
    cap_reviews(ranked, "jackets")
    assert ranked == before  # the input is never changed


def test_a_list_of_only_reviews_is_never_reordered_or_shortened() -> None:
    ranked = [chunk("review", n) for n in range(8)]
    assert cap_reviews(ranked, "jackets") == ranked


def test_a_duplicate_chunk_is_neither_dropped_nor_added() -> None:
    twice = chunk("review", 1)
    ranked = [twice, chunk("product", 1), twice, twice, chunk("product", 2), twice, twice]
    out = cap_reviews(ranked, "jackets")
    assert len(out) == len(ranked) and ids(out).count("review:1") == 5


# -- the review-question words ---------------------------------------------------------------------

REVIEW_ROW = [
    chunk("review", 1),
    chunk("product", 1),
    chunk("review", 2),
    chunk("review", 3),
    chunk("document", 1),
]


@pytest.mark.parametrize(
    "query",
    [
        "REVIEWS of the Squall",
        "Reviewed by whom?",
        "what do customers think about the zip",
        "what shoppers say",
        "what buyers said",
        "what owners thought",
        "What do people think?",
        "Is it highly   rated?",
        "best rated sheets",
        "top rated rugs",
        "highest rated throw",
        "3 stars",
        "5 star jackets",
        "one star",
        "four-star rating",
        "4.5-star",
        "recommended for rain",
        "I need a recommend",
        "ratings please",
        "testimonial",
        "opinions on the Squall",
        "any feedback?",
        "a reviewer's view",
        "complaints?",
    ],
)
def test_each_review_word_lifts_the_cap(query: str) -> None:
    assert cap_reviews(REVIEW_ROW, query) == REVIEW_ROW


@pytest.mark.parametrize(
    "query",
    [
        "a preview of the jackets",
        "interviews",
        "overrated",
        "stars",
        "a rated jacket",
        "UPF rated shirt",
        "starry night rug",
        "people like waterproof jackets",
        "customers find it warm",
        "what people wear",
        "a five jacket",
        "top of the line jackets",
        "best jackets",
        "highest quality",
        "",
        "   ",
    ],
)
def test_words_that_only_look_like_review_words_do_not_lift_the_cap(query: str) -> None:
    capped = [
        chunk("review", 1),
        chunk("product", 1),
        chunk("document", 1),
        chunk("review", 2),
        chunk("review", 3),
    ]
    assert cap_reviews(REVIEW_ROW, query) == capped


def test_a_review_word_inside_a_longer_query_still_counts() -> None:
    query = "lightweight waterproof jackets under 320 grams, and what the reviews say"
    assert cap_reviews(REVIEW_ROW, query) == REVIEW_ROW


def test_a_long_query_is_matched_quickly() -> None:
    query = "5" + " " * 40000 + "x" + "-" * 20000 + "top " * 5000
    start = time.perf_counter()
    cap_reviews(REVIEW_ROW, query)
    assert time.perf_counter() - start < 2.0
