"""Row #37, section 3, test-writer pass ($0): the prompt's examples and its new rules in every
form the prompt takes. Written from the criteria and the public `system_prompt`, `SYSTEM_PROMPT`.

A prompt example the model copies becomes a claim in an answer, so no example may state a price,
a stock count, a review count or an order number (hard rule 2; RAG-09)."""

from __future__ import annotations

import re

import pytest

from northwind_assistant.prompt import ORDERS_RULES, SYSTEM_PROMPT, system_prompt

pytestmark = pytest.mark.req("RAG-08")

REGIONS = ("US", "CA", "UK", "EU")
NUMBER_WORDS = (
    r"(?:\d[\d,.]*k?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozen|"
    r"hundred|thousand)"
)


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def quoted_examples(text: str) -> list[str]:
    """What the prompt puts inside double quotes or angle-free example brackets."""
    return re.findall(r'"([^"]{3,200})"', flat(text))


@pytest.mark.req("RAG-09")
def test_no_prompt_example_states_a_price() -> None:
    for text in (SYSTEM_PROMPT, ORDERS_RULES):
        assert not re.search(r"[$£€¥]\s?\d|\b\d+(?:\.\d{2})\b|\b(?:USD|CAD|GBP|EUR)\s?\d", text)


@pytest.mark.req("RAG-09")
def test_no_prompt_example_states_a_stock_count() -> None:
    for text in (SYSTEM_PROMPT, ORDERS_RULES):
        flat_text = flat(text)
        assert not re.search(rf"\b{NUMBER_WORDS}\s+(?:left|remaining|units?|in stock)\b", flat_text)
        assert not re.search(r"\bonly\s+\d+\b", flat_text)
        assert not re.search(r"\b(?:just|only)\s+\d+\s+left\b", flat_text)


@pytest.mark.req("RAG-08")
def test_no_prompt_example_states_a_review_count() -> None:
    """The quoted examples are what a model copies; the prose around them may say "one review"."""
    examples = quoted_examples(SYSTEM_PROMPT) + quoted_examples(ORDERS_RULES)
    assert any("review" in example for example in examples)
    for example in examples:
        assert not re.search(rf"\b{NUMBER_WORDS}\s+(?:\w+\s+)?reviews?\b", example, re.I), example
        assert not re.search(r"\breviews?\s*[:=]\s*\d", example, re.I), example


@pytest.mark.req("RAG-09")
def test_no_prompt_example_is_an_order_number() -> None:
    for text in (SYSTEM_PROMPT, ORDERS_RULES):
        assert not re.search(r"\b(?:NW|ORD|ORDER)[-#]?\d{3,}\b|#\d{3,}", text)
        assert not re.search(r"\border (?:number )?(?:is )?#?\d{3,}", flat(text), re.I)


@pytest.mark.req("RAG-08")
def test_example_citations_are_not_review_ids_a_model_could_copy_as_a_claim() -> None:
    """An example citation is a product ID; a review example would teach a count or a quote."""
    ids = re.findall(r"\[([A-Z]+\d+)\]", SYSTEM_PROMPT)
    assert ids and all(i.startswith("P") for i in ids), ids


@pytest.mark.req("NFR-08")
@pytest.mark.parametrize("region", REGIONS)
@pytest.mark.parametrize("signed_in", [False, True])
def test_every_prompt_form_says_it_is_an_ai(region: str, signed_in: bool) -> None:
    text = flat(system_prompt(region, signed_in=signed_in))  # type: ignore[arg-type]
    assert "You are an AI" in text and "never claim to be a person" in text


NEW_RULES = [
    "no text that returned more: false",
    "Never say that prices differ or stay the same across colours or sizes.",
    "Never say how many reviews a product has",
    "care_guide_id",
    "price_max",
    "A search_products result only names a product",
    "couldn't find it in our catalog for their region",
]


@pytest.mark.parametrize("region", REGIONS)
@pytest.mark.parametrize("signed_in", [False, True])
@pytest.mark.parametrize("rule", NEW_RULES)
def test_the_new_rules_survive_every_prompt_form(rule: str, region: str, signed_in: bool) -> None:
    assert rule in flat(system_prompt(region, signed_in=signed_in))  # type: ignore[arg-type]


@pytest.mark.req("RAG-09")
def test_no_new_rule_asks_the_model_to_state_a_figure_from_a_search_or_a_card() -> None:
    text = flat(SYSTEM_PROMPT)
    assert "never state another attribute from a catalog tool result" in text
    assert "A search_products result only names a product" in text


@pytest.mark.req("RAG-08")
def test_the_all_rule_names_every_word_the_check_reads_as_a_completeness_claim() -> None:
    """The prompt's "only right after a full filtered search" rule must cover the words the check
    drops, so the two do not teach different things."""
    text = flat(SYSTEM_PROMPT)
    for word in ('"these are all"', '"only"', '"the only one"', '"every"'):
        assert word in text, word
