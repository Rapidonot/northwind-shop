"""Row #37, section 3 (plan `docs/reviews/2026-12-03-37-plan.md`, approved 2026-12-03, with the
user's
addition 1): the batched prompt change. $0: each rule is in the system prompt, word for word, so a
later edit cannot drop one unnoticed. What the model does with them is the live look's and the
recorded pins' (`assistant-followups`)."""

from __future__ import annotations

import re

import pytest

from northwind_assistant.prompt import SYSTEM_PROMPT

pytestmark = pytest.mark.req("RAG-08")


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


PROMPT = flat(SYSTEM_PROMPT)


@pytest.mark.parametrize(
    "rule",
    [
        # completeness: the 13 items (EV-038, 181, 185, 186, 189, 191, 192, 199, 251, 252, 257,
        # 261, 309)
        'Say "these are all", "only", "the only one" or "every", or that you couldn\'t find '
        "any, only right after a search_products with those filters and no text that returned "
        "more: false, and only about exactly the products that search returned",
        # R9-1, the user's D5 "same sentence": the claim cites its products in its own sentence
        'naming and citing them in that same sentence first, such as "The Fen [P0001] and the '
        'Squall [P0002] are the only two …"',
        "Never say that prices differ or stay the same across colours or sizes.",
        # the user's look, L12 and L13
        'Never call a list that may be partial "all" or "every", hedged or not, such as "all the '
        'ones I can see": say "these include".',
        "Cite the product an answer is about at its first mention, even when the answer is about "
        "one product, so it shows as a card.",
        # the user's addition 1: a search result names a product, nothing more
        "A search_products result only names a product: you may cite it to name the product, but "
        "cite a retrieved source (or get_product's ranges) for any attribute.",
        # EV-034: care guides
        "A care guide applies to a product only when get_product gives that guide's ID as the "
        "product's care_guide_id",
        "never apply a guide to a product whose care_guide_id names another.",
        # review counts (#38's 12(a), (d), (e))
        "Never say how many reviews a product has or how many say something: no tool gives "
        "a count.",
        'Write "a review says …" and cite it, and keep a hedge that rests on one review, cited, '
        "without a count",
        # a budget (item 8, EV-312)
        "If the shopper asks what to buy with a kind of product and a budget or price limit, "
        "that is enough: call search_products with that kind and price_max, suggest up to three "
        "that fit, each with its live price, then ask one short question to narrow the choice.",
        # the region (EV-182, EV-194)
        "search_products lists only products sold in the shopper's region, so if it finds nothing, "
        "say you couldn't find it in our catalog for their region.",
    ],
)
def test_the_rule_is_in_the_prompt(rule: str) -> None:
    assert flat(rule) in PROMPT


def test_a_budget_no_longer_counts_toward_asking_first() -> None:
    assert (
        "with only a kind of product and at most one of size or what it is for, no budget" in PROMPT
    )
    assert "at most one of size, budget or what it is for" not in PROMPT
