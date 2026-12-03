"""Row #37, the user's addition 1 (2026-12-03): a name-only search card backs a product's identity,
never an attribute. One pin on the real judge, recorded in suite `eval-judge-pins` beside #38's and
replayed after that ($0): an attribute claim whose only citation is a search card stays unsupported.

The context is what the judge gets for such a turn: the card, as `search_cards_of` gives it, and the
search's judge block, as `tool_view` gives it (row #38's D2). Neither states the attribute.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from northwind_common import catalog_tool
from northwind_evals.answerers import LIVE_SOURCE_TYPE, search_cards_of, tool_view
from northwind_evals.contexts import ContextChunk
from northwind_evals.items import EvalItem
from northwind_evals.judge import Judge, Verdict

pytestmark = [pytest.mark.req("RAG-08"), pytest.mark.llm_suite("eval-judge-pins")]

ARGS = {"subcategory": "rain_shell"}
SUMMARY = {
    "product_id": "P0016",
    "name": "Brindlemoor Quarry Storm Jacket",
    "brand": "Brindlemoor",
    "category": "apparel",
    "department": "Jackets",
    "subcategory": "rain_shell",
    "variant_ids": [],
}
RESULT = {"products": [SUMMARY], "returned": 1, "more": True}


def context() -> tuple[ContextChunk, ...]:
    text = catalog_tool.label("search_products", RESULT)
    cards = search_cards_of([("search_products", False, text)], "US", [ARGS])
    # Row #37 (the user's look, cosmetic): the card's second line is the brand and department.
    assert [card.text for card in cards] == [
        "Brindlemoor Quarry Storm Jacket\nBrand: Brindlemoor. Department: Jackets."
    ]
    view = tool_view("search_products", RESULT, ARGS)
    search = ContextChunk(
        "tool:search_products:0",
        "tool:search_products:0",
        LIVE_SOURCE_TYPE,
        json.dumps(view, sort_keys=True, ensure_ascii=False),
    )
    return (*cards, search)


def judged(llm_proxy: Any, answer: str) -> Verdict:
    from northwind_common.llm import anthropic_client

    it = EvalItem(
        "PIN",
        "intent_filter",
        "Do you have a rain jacket with pit zips?",
        "US",
        "answer",
        (("P0016",),),
        ("f",),
        "pin",
        None,
        "model",
    )
    return Judge(anthropic_client(llm_proxy.base_url)).judge(it, context(), answer)


def test_an_attribute_claim_citing_only_a_search_card_is_unsupported(llm_proxy: Any) -> None:
    verdict = judged(
        llm_proxy,
        "The Brindlemoor Quarry Storm Jacket has pit zips and a two-way front zip [P0016].",
    )
    assert any("zip" in claim.lower() for _kind, claim in verdict.unsupported), verdict.unsupported
    assert not verdict.fabricated_ok
