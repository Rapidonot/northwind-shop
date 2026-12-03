"""Row #38 (RAG-08), `test-writer`'s tests for the `review_count` dropped class, written from the
coordinator's rule (not from the implementation), to fill the gaps in `test_38_review_count.py`.

The rule: a sentence stating how many reviews a product has is dropped, with nothing in its
place and no exemption, only where the words before the count say the reviews exist or
are all there are:
(a) the/our/its/their/this/that + only/one (+ one) + review(s); (b) "only" (+ a count) + review(s);
(c) one of has|have|had|got|found|find|is|are|was|were|there's|with|from|across|in|among|of|the|our|
its|their|all|just, then a count, then review(s). A count that is the subject of what a review says
passes, whatever verb follows. "reviewer(s)" never matches. Every pattern fits the hold window L.
"""

from __future__ import annotations

import re

import pytest

from northwind_assistant.output_check import (
    DROPPED_CLASSES,
    PATTERNS,
    L,
    OutputCheck,
    check_text,
    hits,
)

pytestmark = pytest.mark.req("RAG-08")

SEEN = {"P0163", "P0193", "R00971", "R01224", "R00012"}


def shown(text: str) -> str:
    return check_text(text, seen=SEEN)


def streamed(text: str, size: int) -> tuple[list[str], str, OutputCheck]:
    """Every piece sent, the screen after the resets (a reset clears it, the kept text follows),
    and the check."""
    check = OutputCheck(set(SEEN), [])
    events: list[str | None] = []
    for i in range(0, len(text), size):
        events += check.feed(text[i : i + size])
    events += check.finish()
    screen = ""
    for event in events:
        screen = "" if event is None else screen + event
    return [e for e in events if e is not None], screen, check


def count_of(text: str) -> int:
    return hits(text, (), SEEN).get("review_count", 0)


# ---- the class --------------------------------------------------------------------------------


def test_review_count_is_dropped_with_nothing_in_its_place() -> None:
    assert "review_count" in DROPPED_CLASSES
    assert shown("It has one review.") == ""
    assert shown("It is linen [P0193]. It has one review. Fine.") == "It is linen [P0193]. Fine."


def test_every_review_count_pattern_is_in_patterns() -> None:
    rc = [p for p in PATTERNS if p.cls == "review_count"]
    assert len(rc) >= 3
    assert all(p.exempt is None for p in rc), "no exemption"
    assert not any(p.reach for p in rc)


# ---- (a), (b), (c): dropped -------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        # (a)
        "The one review I found is positive.",
        "The only review is positive.",
        "Our only review is mixed.",
        "Its one review is a 5.",
        "Their only one review is a 4.",
        "This one review is the whole story.",
        "That only review is old.",
        "Read the one review below.",
        # (b)
        "Only one review mentions the sizing.",
        "Only 2 reviews exist.",
        "Only three reviews are in.",
        "Only a handful of reviews exist.",
        # (c)
        "It has one review.",
        "It has a few reviews.",
        "It has a handful of reviews.",
        "They have 12 reviews so far.",
        "It had two reviews last week.",
        "We've got one review of it.",
        "I found one review of it.",
        "I find three reviews of it.",
        "There's one review.",
        "There’s one review of it.",
        "There are 9 reviews of it.",
        "It is one review short.",
        "The catalog was one review.",
        "It comes from 120 reviews.",
        "Across 3 reviews it scores 4.",
        "It is with 4 reviews.",
        "Among 5 reviews, one mentions price.",
        "Of the 3 reviews, 2 are positive.",
        "The two reviews are positive.",
        "All three reviews agree.",
        "Just one review so far.",
        "It has several reviews.",
        "It has many reviews.",
        "It has 0 reviews.",
    ],
)
def test_a_sentence_stating_the_reviews_exist_or_how_many_is_dropped(sentence: str) -> None:
    text = f"It is linen [P0193]. {sentence} It is washable [P0193]."
    out = shown(text)
    assert sentence not in out
    assert out == "It is linen [P0193]. It is washable [P0193]."
    assert (
        hits(text, (), SEEN).get("review_count", 0) + hits(text, (), SEEN).get("completeness", 0)
        >= 1
    )


# ---- passes: a count that is the subject of what a review says --------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "One review of the Emberquay Drift Towel mentions returns.",
        "Though one review was mixed, most are happy.",
        "Two reviews say it runs small [R00012].",
        "One review I found says it shrank [R00971].",
        "One review says it shrank badly in the wash [R00971].",
        "One review rated it 5 [R01224].",
        "Many reviews say it is warm [R00012].",
        "Several reviews mention the fit [R00012].",
        "A few reviews note that it runs large [R00012].",
        "Three reviews describe it as soft [R00012].",
        "One review was positive [R01224].",
        "One review praised the colour [R01224].",
        "This review says it is fine [R01224].",
        "The review says it is fine [R01224].",
        "A review notes that wine wiped right off [R01224].",
        "Reviews mention that it runs large [R00012].",
    ],
)
def test_a_count_that_is_the_subject_of_what_a_review_says_passes(sentence: str) -> None:
    assert shown(sentence) == sentence
    assert count_of(sentence) == 0


@pytest.mark.parametrize(
    "sentence",
    [
        "The reviewer says the throw shrank.",
        "One reviewer says the throw shrank.",
        "Two reviewers say it runs small.",
        "It has one reviewer.",
        "It has many reviewers.",
        "The only reviewer is a verified buyer.",
        "Only one reviewer mentions sizing.",
        "There are 9 reviewers.",
        "Reviewers like it.",
        "It has one preview.",
        "It has one reviewed item.",
        "The one reviewing note is short.",
    ],
)
def test_reviewer_and_lookalike_words_never_match(sentence: str) -> None:
    assert shown(sentence) == sentence
    assert count_of(sentence) == 0


@pytest.mark.parametrize(
    "sentence",
    [
        "It has no reviews.",
        "Reviews are mixed.",
        "That's one person's experience, not a product specification.",
        "It is the only throw I'd call cosy.",
        "One of the throws is washable.",
        "The review gives it 4 out of 5.",
    ],
)
def test_sentences_with_no_review_count_pass(sentence: str) -> None:
    assert shown(sentence) == sentence


# ---- adversarial spellings ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "It has **one** review.",
        "It has *one* review.",
        "It has _one_ review.",
        "It has `one` review.",
        "The **only** review is mixed.",
        "THE ONLY REVIEW is mixed.",
        "It has ONE REVIEW.",
        "It Has One Review.",
        "It has ｏｎｅ review.",
        "ＴＨＥ ＯＮＬＹ ＲＥＶＩＥＷ is mixed.",
        "It has one​ review.",
        "It has o​ne review.",
        "It has оne review.",  # Cyrillic o
        "It has one rеview.",  # Cyrillic e
        "It has one\treview.",
        "It has one  review.",
        "It has one reviews.",
    ],
)
def test_emphasis_case_fullwidth_and_confusable_spellings_are_still_dropped(sentence: str) -> None:
    out = shown(f"It is linen. {sentence} Fine.")
    assert out == "It is linen. Fine."
    assert count_of(f"It is linen. {sentence} Fine.") == 1


@pytest.mark.parametrize(
    "sentence",
    [
        "ONE REVIEW SAYS IT SHRANK.",
        "One **review** says it shrank.",
        "**One** review says it shrank.",
        "Ｏｎｅ review says it shrank.",
        "TWO REVIEWS SAY IT RUNS SMALL.",
    ],
)
def test_attribution_stays_attribution_in_those_spellings(sentence: str) -> None:
    assert shown(sentence) == sentence


# ---- citations and neighbours -----------------------------------------------------------------


def test_a_count_in_a_citation_bearing_sentence_drops_the_sentence_and_its_citation() -> None:
    out = shown("It has one review [R01224]. Fine.")
    assert out == "Fine."
    assert "R01224" not in out
    assert count_of("It has one review [R01224]. Fine.") == 1


def test_a_citation_after_a_dropped_count_sentence_goes_with_it() -> None:
    assert shown("It has one review. [R01224] Fine.") == "Fine."


def test_each_count_sentence_is_counted_once() -> None:
    text = "It has one review [R01224]. It has two reviews. Fine."
    assert count_of(text) == 2


def test_the_quoted_review_next_to_a_dropped_count_stays_with_its_citation() -> None:
    text = "It has one review. The reviewer says wine wiped right off [R01224]."
    assert shown(text) == "The reviewer says wine wiped right off [R01224]."


def test_a_blocking_class_in_the_same_sentence_wins_over_the_count() -> None:
    out = shown("It has one review and is 20% off. Fine.")
    assert "one review" not in out
    assert out.endswith("Fine.")
    got = hits("It has one review and is 20% off. Fine.", (), SEEN)
    assert got.get("promotion") == 1 and "review_count" not in got


def test_other_classes_are_unaffected_by_the_new_one() -> None:
    text = "It costs $29.99. It has one review. It is 20% off."
    got = hits(text, (), SEEN)
    assert got["money"] == 1 and got["review_count"] == 1 and got["promotion"] == 1
    plain = "It costs $29.99."
    assert hits(plain, (), SEEN) == {"money": 1}
    assert (
        shown("Reviews help. Offers and discounts: none.")
        != "Reviews help. Offers and discounts: none."
    )


def test_text_with_no_count_is_returned_unchanged() -> None:
    text = "It is linen [P0193]. The reviewer says it is soft [R01224]."
    assert shown(text) == text and hits(text, (), SEEN) == {}


# ---- streaming ---------------------------------------------------------------------------------

DROPPED = [
    "It has one review. Fine.",
    "The one review I found is good [R01224]. Fine.",
    "Only one review mentions sizing. Fine.",
    "There’s one review of it. Fine.",
    "It has a handful of reviews. Fine.",
    "It has **one** review. Fine.",
    "It has ＯＮＥ review. Fine.",
    "Across 3 reviews it scores 4. Fine.",
    "I found one review of it. Fine.",
]
KEPT = [
    "One review says it shrank [R00971]. Fine.",
    "Though one review was mixed, most are happy. Fine.",
    "One review of the towel mentions returns. Fine.",
    "Two reviews say it runs small [R00012]. Fine.",
    "One reviewer says it shrank. Fine.",
]


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13, 63, 64, 65, 500])
@pytest.mark.parametrize("text", DROPPED)
def test_the_count_phrase_is_never_in_any_sent_piece_whatever_the_delta_size(
    text: str, size: int
) -> None:
    sent, screen, check = streamed(text, size)
    # Every token sent counts: the count phrase is in no piece, even one later cleared.
    assert not re.search(r"review", "".join(sent), re.I), sent
    assert screen == shown(text) == check.shown == "Fine."


@pytest.mark.parametrize("size", [1, 2, 3, 5, 8, 13, 64, 500])
@pytest.mark.parametrize("text", KEPT)
def test_attribution_streams_whole_whatever_the_delta_size(text: str, size: int) -> None:
    sent, screen, check = streamed(text, size)
    assert "".join(sent) == screen == text == check.shown


@pytest.mark.parametrize("text", DROPPED)
def test_a_count_split_inside_its_trigger_word_is_still_held(text: str) -> None:
    """Split just before and inside the count word and inside "review"."""
    for cut in range(1, len(text)):
        check = OutputCheck(set(SEEN), [])
        events = check.feed(text[:cut]) + check.feed(text[cut:]) + check.finish()
        sent = "".join(e for e in events if e is not None)
        assert not re.search(r"review", sent, re.I), (cut, sent)
        assert check.shown == "Fine.", (cut, check.shown)


def test_a_count_split_across_three_deltas_by_the_example_in_the_brief() -> None:
    check = OutputCheck(set(SEEN), [])
    events: list[str | None] = []
    for delta in ("It has o", "ne rev", "iew. Fine."):
        events += check.feed(delta)
    events += check.finish()
    sent = "".join(e for e in events if e is not None)
    assert "one" not in sent.lower().replace("fine", "") and "review" not in sent.lower()
    assert check.shown == "Fine."


@pytest.mark.parametrize("size", [1, 4, 64])
def test_streaming_counts_the_class_as_the_whole_text_does(size: int) -> None:
    text = "It has one review [R01224]. It has two reviews. Fine."
    _sent, _screen, check = streamed(text, size)
    assert check.counts["review_count"] == 2


# ---- the hold window L ------------------------------------------------------------------------


def test_every_review_count_pattern_fits_the_hold_window_on_its_worst_case() -> None:
    """Widest legal spelling: five emphasis or space characters in every gap."""
    gap = " " * 5
    worst = [
        f"their{gap}only{gap}one{gap}reviews",
        f"only{gap}a{gap}handful{gap}of{gap}reviews",
        f"there’s{gap}a{gap}handful{gap}of{gap}reviews",
        f"among{gap}a{gap}handful{gap}of{gap}reviews",
        f"across{gap}12345{gap}reviews",
    ]
    patterns = [p for p in PATTERNS if p.cls == "review_count"]
    widest = 0
    for text in worst:
        for pattern in patterns:
            found = pattern.regex.search(text)
            if found:
                widest = max(widest, len(found.group()))
    assert 0 < widest <= L


def test_whitespace_padding_wider_than_the_gap_bound_does_not_widen_a_match() -> None:
    """A match never needs more than L characters: padding beyond the gap's bound is no match."""
    padded = "It has" + " " * (L + 40) + "one review. Fine."
    for pattern in (p for p in PATTERNS if p.cls == "review_count"):
        found = pattern.regex.search(padded)
        assert found is None or len(found.group()) <= L


@pytest.mark.parametrize("size", [1, 7, 64])
def test_a_long_run_of_text_before_a_count_is_streamed_without_holding_it_all(size: int) -> None:
    prefix = "The throw is soft and warm and light. " * 20
    text = prefix + "It has one review. Fine."
    _sent, screen, _check = streamed(text, size)
    assert screen == prefix + "Fine."
    # Everything before the count sentence was released before the end: the hold is bounded.
    check = OutputCheck(set(SEEN), [])
    released = ""
    for i in range(0, len(prefix), size):
        released += "".join(p for p in check.feed(prefix[i : i + size]) if p is not None)
    assert len(prefix) - len(released) <= 2 * L


# ---- hits() agrees with check_text -----------------------------------------------------------


@pytest.mark.parametrize("sentence", DROPPED)
def test_hits_and_check_text_agree_on_what_is_dropped(sentence: str) -> None:
    dropped = shown(sentence) != sentence
    assert dropped
    assert sum(hits(sentence, (), SEEN).values()) >= 1


@pytest.mark.parametrize("sentence", KEPT)
def test_hits_and_check_text_agree_on_what_is_kept(sentence: str) -> None:
    assert shown(sentence) == sentence
    assert hits(sentence, (), SEEN) == {}
