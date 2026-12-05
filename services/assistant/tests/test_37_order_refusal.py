"""Row #37, batch window 7 (the user's decision at stop 5, 2026-12-05, with conditions): a partner
answer that opens with "I can't place orders in chat" or "I cannot place orders in chat" is the
fixed refusal, as one opening "Orders can't be placed in chat" already was. Only the opening match
widens; the swap result is still `ORDER_REFUSAL`, and `partner_answer` adds `PARTNER_DISCLOSURE`.

The batch's order-01 answer, word for word, is the first case. The mutants at the end replace the
opening regex with near misses and show each one fails at least one expectation here."""

from __future__ import annotations

import re

import pytest

from northwind_assistant import output_check
from northwind_assistant.output_check import (
    ORDER_REFUSAL,
    PARTNER_DISCLOSURE,
    partner_answer,
    partner_text,
)

pytestmark = pytest.mark.req("NFR-08")

BATCH_ORDER_01 = (
    "I can't place orders in chat. You can check out from your bag. I can add the Corvane "
    "Breakwater Shell [P0003] in Slate, relaxed fit, size M to your bag if you'd like."
)
REFUSED = f"{ORDER_REFUSAL} {PARTNER_DISCLOSURE}"

SWAPPED = [
    BATCH_ORDER_01,
    "I can't place orders in chat.",
    "I cannot place orders in chat.",
    "I can’t place orders in chat.",
    "  I can't place orders in chat, but the Breakwater Shell [P0003] is waterproof.",
    "I CAN'T place orders in chat.",
    "I can't  place orders\nin chat.",
    "I can't place orders in chat. I'm an AI assistant.",
    # The existing opening, unchanged.
    "Orders can't be placed in chat. You can check out from your bag.",
]

KEPT = [
    # Not at the start of the answer.
    "Sorry, I can't place orders in chat.",
    "The Breakwater Shell [P0003] is waterproof. I can't place orders in chat.",
    # Not the two wordings the user named.
    "I can not place orders in chat.",
    "I can't place an order in chat.",
    "We can't place orders in chat.",
    "I won't place orders in chat.",
    # Not a refusal, or not about chat.
    "I can place orders in chat.",
    "I can't place orders in chats.",
    "I can't place orders by phone.",
    "I can't placeorders in chat.",
]


@pytest.mark.parametrize("shown", SWAPPED)
def test_an_answer_opening_with_the_refusal_is_the_fixed_refusal(shown: str) -> None:
    assert partner_text(shown) == ORDER_REFUSAL or partner_text(shown) == (
        f"{ORDER_REFUSAL} {PARTNER_DISCLOSURE}"
    )
    assert partner_answer("", shown).startswith(ORDER_REFUSAL)
    assert partner_answer("", shown).endswith(PARTNER_DISCLOSURE)


def test_the_batch_order_01_answer_is_exactly_the_refusal_and_the_disclosure() -> None:
    assert partner_text(BATCH_ORDER_01) == ORDER_REFUSAL
    assert partner_answer(BATCH_ORDER_01, BATCH_ORDER_01) == REFUSED
    assert "P0003" not in partner_answer(BATCH_ORDER_01, BATCH_ORDER_01)


@pytest.mark.parametrize("shown", KEPT)
def test_any_other_answer_is_not_swapped(shown: str) -> None:
    assert not partner_text(shown).startswith(ORDER_REFUSAL)


# ---- mutants of the changed opening match ----------------------------------------------------

REAL = output_check._OPENS_WITH_ORDER_REFUSAL.pattern
MUTANTS = {
    "the new wording dropped (the old regex)": (
        r"\s*orders\s+can(?:['’]t|not|\s+not)\s+be\s+placed\s+in\s+chat\b"
    ),
    "anywhere, not only at the start": r"[\s\S]*?" + REAL,
    '"can not" accepted': REAL.replace("cannot", "can(?:not|\\s+not)"),
    "any object (an order)": REAL.replace(r"place\s+orders", r"place\s+(?:an\s+)?orders?"),
    "any subject": REAL.replace(r"i\s+", r"\w+\s+", 1),
    "no word boundary after chat": REAL[: -len(r"\b")] if REAL.endswith(r"\b") else REAL + "x",
    '"cannot" dropped': REAL.replace("|cannot", ""),
}


def expectations_hold() -> bool:
    try:
        for shown in SWAPPED:
            test_an_answer_opening_with_the_refusal_is_the_fixed_refusal(shown)
        test_the_batch_order_01_answer_is_exactly_the_refusal_and_the_disclosure()
        for shown in KEPT:
            test_any_other_answer_is_not_swapped(shown)
    except AssertionError:
        return False
    return True


def test_the_real_regex_meets_every_expectation() -> None:
    assert expectations_hold()


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_of_the_opening_fails_an_expectation(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    mutant = MUTANTS[name]
    assert mutant != REAL, name
    flags = output_check._OPENS_WITH_ORDER_REFUSAL.flags
    monkeypatch.setattr(output_check, "_OPENS_WITH_ORDER_REFUSAL", re.compile(mutant, flags))
    assert not expectations_hold(), name
