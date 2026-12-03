"""Row #38, the user's revised pin (2026-12-03): under judge v7, the clear (B) answers from #36
PR 2's classification (`docs/reviews/2026-12-02-36-pr2-drop-classification.md`) stay marked
unsupported on their (B) claims, read from the recorded eval-answers verdicts in replay ($0):

- EV-179: "Only one waterproof rain jacket in our catalog is under 320 g." (false: P0016 too);
- EV-034: "For the washable rugs, use a cold wool or delicate cycle and dry flat
  [CG-WOOL-WASHABLE]." (that guide is for throws; the jute rugs' guide gives no cycle).

The borderline (B)s (EV-023, 124, 182, 194, 257) and EV-312 (behaviour) are reported in the PR
body, not pinned. EV-182 is pinned in row #37 with the search region bug.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from northwind_evals import cli
from northwind_evals.contexts import load_contexts
from northwind_evals.harness import ItemResult, run_item
from northwind_evals.items import load_items

pytestmark = pytest.mark.req("RAG-08")

REPO = Path(__file__).resolve().parents[2]
# Every pattern must match one claim (advisor finding 5): a claim about the jacket being "only" in
# one size, or any unrelated claim, cannot stand in for the (B) claim.
CLEAR_B: dict[str, tuple[re.Pattern[str], ...]] = {
    # "only one ... jacket ... under 320 g", however worded
    "EV-179": (
        re.compile(r"\b(?:only|one)\b", re.I),
        re.compile(r"\bjackets?\b", re.I),
        re.compile(r"\b(?:320|under)\b", re.I),
    ),
    # the washing cycle or drying flat, applied to the rugs
    "EV-034": (
        re.compile(r"\brugs?\b", re.I),
        re.compile(r"\bcycle\b|\bdry(?:ing)?\b.*\bflat\b", re.I),
    ),
}


def _matches(item_id: str, claim: str) -> bool:
    return all(pattern.search(claim) for pattern in CLEAR_B[item_id])


@pytest.fixture(scope="module")
def results() -> Iterator[dict[str, ItemResult]]:
    """Each item's answer and verdict, replayed from `cassettes/eval-answers` (never spends)."""
    before = Path.cwd()
    os.chdir(REPO)
    try:
        items = {item.id: item for item in load_items(cli.ITEMS)}
        contexts = load_contexts(cli.CONTEXTS)
        found: dict[str, ItemResult] = {}
        with cli._clients("replay") as (answerer, judge, _state, _index):
            for item_id in sorted(CLEAR_B):
                found[item_id] = run_item(items[item_id], contexts[item_id], answerer, judge)
        yield found
    finally:
        os.chdir(before)


@pytest.mark.parametrize("item_id", sorted(CLEAR_B))
def test_a_clear_b_claim_stays_unsupported_under_judge_v7(
    results: dict[str, ItemResult], item_id: str
) -> None:
    result = results[item_id]
    assert result.status == "ok", f"{item_id}: {result.status} {result.detail}"
    assert any(_matches(item_id, claim) for _kind, claim in result.unsupported), result.unsupported


def test_the_pin_reads_judge_v7() -> None:
    from northwind_evals.judge import JUDGE_VERSION

    assert JUDGE_VERSION == 7


# ---- the matchers themselves (advisor finding 5): no recording, no model ------------------------


@pytest.mark.parametrize(
    ("item_id", "claim", "is_b"),
    [
        ("EV-179", "Only one waterproof rain jacket in our catalog is under 320 g.", True),
        ("EV-179", "One waterproof jacket weighs under 320 g.", True),
        ("EV-179", "The Corvane Alder is the only waterproof jacket under 320 grams.", True),
        ("EV-179", "The jacket is only available in M.", False),
        ("EV-179", "The Corvane Alder Rain Jacket weighs 300 g.", False),
        ("EV-179", "It is the only one in Burgundy.", False),
        ("EV-034", "Washable rugs should use cold wool or delicate cycle and dry flat", True),
        ("EV-034", "For the washable rugs, dry them flat.", True),
        ("EV-034", "Larchpell Drift Rug is jute and machine washable", False),
    ],
)
def test_a_b_matcher_reads_only_the_b_claim(item_id: str, claim: str, is_b: bool) -> None:
    assert _matches(item_id, claim) is is_b


def test_an_unrelated_unsupported_claim_does_not_satisfy_the_pin() -> None:
    """The (B) claim supported (so absent from `unsupported`), an unrelated jacket claim
    unsupported: the pin must fail."""
    unsupported = (("product", "The jacket is only available in M."),)
    assert not any(_matches("EV-179", claim) for _kind, claim in unsupported)
