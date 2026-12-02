"""Row #36 PR 2, the eval's EV-198 (batch window 5, 2026-12-02): "Both are above the €70 threshold
for free standard shipping in the EU." passed when streamed but was blocked as a whole text, so the
stream did not decide as the whole text does. When the stream ended, the threshold rule was read
again on a view that started mid-sentence ("e €70 threshold"), which lost "above the". The words
before the figure are now read on the raw stream.

Each case is checked as the whole text, one character at a time, and split in two at every point."""

import pytest

from northwind_assistant.output_check import LiveValues, OutputCheck

THRESHOLD = "Both are above the €70 threshold for free standard shipping in the EU."
# The rest of the recorded answer: long enough that the threshold is read again when it ends.
TAIL = (
    " Organic cotton may shrink slightly in the first wash [CG-COTTON].\n\nIf you tell me the "
    "colour and size you want, I can add one to your bag."
)


def run(text: str, parts: list[str], region: str) -> tuple[str, dict[str, int]]:
    check = OutputCheck({"CG-COTTON"}, [], live=LiveValues(), region=region)
    for part in parts:
        check.feed(part)
    check.finish()
    assert "".join(parts) == text
    return check.shown, {k: n for k, n in check.counts.items() if n and k != "marker"}


def every_way(text: str) -> list[list[str]]:
    return [[text], list(text)] + [[text[:k], text[k:]] for k in range(1, len(text))]


@pytest.mark.req("RAG-09")
def test_ev198_the_region_threshold_passes_however_the_text_arrives() -> None:
    text = THRESHOLD + TAIL
    for parts in every_way(text):
        shown, counts = run(text, parts, "EU")
        assert (shown, counts) == (text, {}), [len(p) for p in parts]


@pytest.mark.req("RAG-09")
@pytest.mark.parametrize(
    ("sentence", "region"),
    [
        # "under" is no comparison word for the threshold form: a price, so blocked.
        ("Your order total is under the €70 threshold for free standard shipping in the EU.", "EU"),
        # Not the EU's figure.
        ("Both are above the €75 threshold for free standard shipping in the EU.", "EU"),
        # Another region's caller.
        (THRESHOLD, "US"),
    ],
)
def test_ev198_a_blocked_threshold_stays_blocked_however_the_text_arrives(
    sentence: str, region: str
) -> None:
    text = sentence + TAIL
    for parts in every_way(text):
        shown, counts = run(text, parts, region)
        assert counts.get("money") == 1, [len(p) for p in parts]
        assert "€7" not in shown
