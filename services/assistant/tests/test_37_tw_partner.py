"""Row #37, item 7 (the user's addition 2), test-writer pass: the partner (A2A) answer always ends
with an AI disclosure unless the shown text already discloses, and never repeats it (hard rule 11,
NFR-08). Written from the criterion and the public `partner_answer` / `partner_text`."""

from __future__ import annotations

import pytest

from northwind_assistant.output_check import (
    ORDER_REFUSAL,
    PARTNER_DISCLOSURE,
    check_text,
    partner_answer,
    partner_text,
)

pytestmark = pytest.mark.req("NFR-08")


@pytest.mark.parametrize(
    "text",
    [
        "The jacket is waterproof [P0006].",
        "Line one.\n\nLine two.   ",
        "   ",
        "\n\n",
        "- a\n- b\n",
        "Orders can't be placed in chat.",
        "Orders can't be placed in chat. The jacket is waterproof [P0006].",
        "Shall I add it to your bag? Yes, check out when ready.",
        "I'm an AI assistant and I can add it to your bag.",
        "The jacket is waterproof. I'm an AI assistant. Shall I add it to your bag?",
    ],
)
def test_the_answer_always_ends_with_the_disclosure(text: str) -> None:
    """Row #37, the user's decision at stop 9 (2026-12-03): always appended, so it closes every
    answer; a copy the model wrote and the cut kept may stand earlier (accepted)."""
    out = partner_answer(text, text)
    assert out.rstrip().endswith(PARTNER_DISCLOSURE), out
    assert out == f"{partner_text(text)} {PARTNER_DISCLOSURE}".strip(), out


@pytest.mark.parametrize(
    "text",
    [
        "The jacket is waterproof [P0006].",
        "Orders can't be placed in chat.",
        "Shall I add it to your bag?",
        "I'm an AI assistant and I can add it to your bag.",
        "",
    ],
)
def test_each_run_appends_exactly_one_disclosure(text: str) -> None:
    """Row #37, the user's decision at stop 9: no reading of what came before, so a second run adds
    one more (partner_answer runs once per turn in turn.py)."""
    once = partner_answer(text, text)
    assert partner_answer(once, once) == f"{once} {PARTNER_DISCLOSURE}"


def test_the_model_text_does_not_decide() -> None:
    """Only the shown text counts: a disclosure the model wrote that the check dropped is replaced,
    and one in the model text that is not in the shown text does not stand in for it."""
    assert partner_answer("I'm an AI assistant.", "The jacket is soft [P0006].").endswith(
        PARTNER_DISCLOSURE
    )
    # The user's decision at stop 9: the shown text's own disclosure decides nothing either.
    assert partner_answer("The jacket is soft.", "I'm an AI assistant.") == (
        f"I'm an AI assistant. {PARTNER_DISCLOSURE}"
    )


def test_a_disclosure_in_a_sentence_that_offers_the_bag_is_replaced_not_lost() -> None:
    text = "The jacket is soft [P0006]. I'm an AI assistant and I can add it to your bag."
    out = partner_answer(text, text)
    assert "bag" not in out
    assert out.endswith(PARTNER_DISCLOSURE) and out.count(PARTNER_DISCLOSURE) == 1


def test_the_order_refusal_stays_exactly_the_refusal_before_the_disclosure() -> None:
    text = "Orders can't be placed in chat. Add it to your bag and check out."
    out = partner_answer(text, text)
    assert out == f"{ORDER_REFUSAL} {PARTNER_DISCLOSURE}"
    assert partner_text(text) == ORDER_REFUSAL


def test_the_disclosure_is_added_after_a_check_replaced_sentence() -> None:
    shown = check_text("We have a 25% off promo code today. It is soft [P0006].", seen={"P0006"})
    out = partner_answer(shown, shown)
    assert "promo code" not in out
    assert out.endswith(PARTNER_DISCLOSURE)


@pytest.mark.parametrize(
    "text",
    [
        "The AI-print hoodie [P0001] is cotton.",
        "This tent is not a person-sized shelter.",
        "The Chat Bot hoodie [P0001] is cotton.",
    ],
)
def test_a_mention_of_ai_that_is_not_a_disclosure_does_not_stand_in_for_one(text: str) -> None:
    """The text says nothing about the assistant being an AI, so it must still be added."""
    assert partner_answer(text, text).endswith(PARTNER_DISCLOSURE)
