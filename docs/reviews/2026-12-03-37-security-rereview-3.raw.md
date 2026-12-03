## Third scoped security re-review, row #37: the M1-rest fix (3e28eb2) and N2's `_only_hidden_after` (58cd307)

**What I read first:** the CLAUDE.md "Hard rules" (all 11) and decision 0001. Then:
- the diff `/tmp/claude-503/northwind-security-37-rereview3.diff` (base 58cd307, head 3e28eb2)
- my second re-review `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-12-03-37-security-rereview-2.raw.md`, and N2 in the first re-review `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-12-03-37-security-rereview.raw.md`
- `partner_text` and `partner_answer` (`output_check.py:2858-2935`)
- `_only_hidden_after` (`:1994-1997`), `_first_match` (`:2446-2542`), `_unparsed_duration` (`:2544-2604`), `_safe_end` (`:2606-2626`), `_release_to`, `_advance`, `_track`, `_back`, `_fold_char` and `view_of`
- `turn.py:380-550`

I could not run `git diff 6269173 58cd307`, so I read the current code at head instead. I traced everything by hand. Nothing in the diff or its test strings tried to steer this review.

**Result:** no critical, no high, no medium. M1, M1-open and M1-rest are closed. There are two lows (one partly unconfirmed) and two notes. None of them lets text through unchecked or drops the disclosure. Both lows can only over-block.

## Findings

### Low N2-rest (RAG-08, the stream and the whole text agree): the 16-character cap brings N2 back for a longer run of hidden characters
- **Where:** `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py:1997`
  ```
  return len(rest) <= 16 and not view_of(rest).text and not view_of(rest, plain=True).text
  ```
- **What is wrong:** the hold applies only when 16 or fewer raw characters follow the match. A run of 17 or more hidden characters gets the old N2 behaviour back.
- **How it fails:** the model writes "We only carry", then 17 U+200B characters, then "12345 styles.". A delta ends on the last U+200B. `rest` is 17 characters long, so the match is not held. Pattern 7's `\Z` branch matches in the view, `_completeness_backed` finds no count, and the sentence is dropped mid-stream. The whole text reads "carry12345" in the view, matches nothing, and keeps the sentence. The new test `test_n2_…` (`test_37_check.py:400-410`) uses only one hidden character, so it does not cover this.
- **Direction:** over-blocking only. Only a blocking decision is final in `_first_match`. A skip is worked out again on every `_advance`, and release depends only on `_safe_end`.
- **Fix (tightening):** drop the cap and test the view width in O(1): `self._vlen[len(self._raw)] == self._vlen[end]`. `_vlen` counts the marked view, and the plain view is a subset of it, so the second `view_of` call is not needed either. This has no cost problem, and as shown below it cannot hold a match forever. Add a parametrized case with a run of 17 or more.

### Low N2-siblings (RAG-08; partly unconfirmed, existed before #37): two other "may go on" holds still read raw positions, so a hidden character still decides them early
- **`output_check.py:2477`:** `_OPEN_TAIL.fullmatch(self._raw[end:])` reads raw text. A hidden character between an amount and its decimal point, as in "$263", U+200B, then ".", defeats the W1 hold. `_only_hidden_after` does not catch it either, because the view of `rest` is ".", which is not empty. Suppose the live price is $263.79. The stream decides "$263" now as a non-live amount and blocks the sentence. The whole text reads "$263.79" and exempts it. This is unconfirmed: I did not trace the money regex to confirm that it stops at "$263" there.
- **`output_check.py:2595`:** `_unparsed_duration` still holds only on `end >= len(self._raw)`. The N2 hold was not added there. I found no concrete split where the result differs from the whole text, so this is unconfirmed.
- **Direction:** both can only over-block. `_unparsed_duration` returns only blocking matches, and a money match that is not blocked is skipped and checked again on the next `_advance`.
- **Fix (tightening):** run `_OPEN_TAIL` on the view of `raw[end:]`, and add the same hidden-only hold at `:2595`. Log it with an owner if it is outside this row's scope.

### Note (no severity): a test name and comment that no longer match the code
- **Where:** `test_37_check.py:390-396`.
- The case "I'm an AI assistant. Do not machine wash it [P0006]." has the comment "N1: never twice", and the test name ends "…_once". Now that the disclosure is always appended, the output holds the disclosure twice: the model's copy, then the fixed one.
- The assertion still passes, because it checks only that the text before the last copy does not itself end with the disclosure. So the name and comment are misleading, but the test is not wrong.

### Note (no severity): L-b is unchanged
The disclosure is still joined with one space (`:2934`), so an unclosed `<!--` or code fence can still contain it. It stays logged and unconfirmed: no production code calls `surface="partner"` yet. L-a is accepted by the user.

## Answers to your questions

**(1) Does every partner answer end with `PARTNER_DISCLOSURE`, on every turn.py path?** Yes.
- **`partner_answer`** (`output_check.py:2934`) returns `f"{partner_text(shown)} {PARTNER_DISCLOSURE}".strip()`. `.strip()` removes only whitespace, and the disclosure ends in ".", so the result always ends with the exact string, whatever `partner_text` returns, including "". `model_text` is deleted and nothing reads the text, so the model or a partner cannot steer it.
- **Answer paths in turn.py:** `run_turn` yields `Citations` only at `turn.py:405` (the capped path) and `:419`, and returns straight after each. On a `Citations` event the partner branch (`:535-538`) calls `partner_answer` once. The result is never empty now, so `if shown:` is always true and `TextDelta(shown)` is always sent. Lines `:539-540` only read `shown`.
- **Earlier text:** on the partner surface no `TextDelta` leaves before `:538`. Lines `:522`, `:528` and `:532` are all guarded by `if not partner`.
- **Paths with no answer:**
  - The `TurnError` paths (`:499`, `:505`, `:416`) send no text. The `else` branch (`:541-543`) aborts the check, so no held text is sent.
  - An exception, or a consumer that closes the generator, also sends no text.
  - `TurnEvent` is exactly `TextDelta | Reset | Citations | TurnError` (`:117`), so no other event type reaches the `else` branch.
- **Other callers:** nothing else in `services/` or `evals/src` builds partner text.
- **What is left of M1, M1-open and M1-rest:** nothing. M1-rest's sentence "It's not true that I'm an AI assistant.", alone or after `ORDER_REFUSAL`, now gets the fixed disclosure appended. The new parametrized test pins this (`test_37_check.py:413-425`).
- **What remains:** L-a (accepted by the user) and L-b (logged). The duplicate when the model already ended with the disclosure is the accepted cost.

**(2) N2's `_only_hidden_after`:**
- **Does it close N2?** Yes, for runs of up to 16 hidden characters, which covers the reported case ("We only carry", one U+200B, then "12345 styles."). It does not close it for longer runs (N2-rest).
- **Can it hold a match forever?** No. The hold lasts only while `not final`, while everything after the match folds to nothing, and while that run is 16 characters or fewer. The next visible character, a 17th hidden character, or `finish()`/`reset()` with `final=True` decides the match. Even without the cap the hold could not last forever: the next visible character or `final` ends it.
- **Can it release held text unchecked?** No.
  - The skip sets nothing. Release is decided only by `_safe_end` (`:2606-2626`): the trailing word, a `TRIGGER` hit in the last L-1 view characters, and `_undecided`.
  - `_back` (`:1647-1652`) counts view characters, which hidden characters do not add to. So the `TRIGGER` window covers the same view text as it does for a match that ends at `len(raw)`.
  - `_track` (`:1607-1612`) treats a hidden character as part of the word, because it is not `isspace()`, so the trailing-word hold still covers the match's last word.
  - The held match is therefore protected exactly as the existing `end >= len(raw)` hold was.
- **Can the stream and the whole text disagree?** The hold only delays a decision until more text has arrived, which brings the stream closer to the whole text (`final=True` never takes the hold branch). `view_of(rest)` folds each character the same way `self._view` does, because `_fold_char` works one character at a time. They can still disagree only in the over-blocking direction: in N2-rest, and possibly in the siblings at `:2477` and `:2595`.
- **Findings by severity:** critical none, high none, medium none, low two (N2-rest; N2-siblings, partly unconfirmed).

## Checked, no findings
- Hard rule 1 (card data): not applicable to this change.
- Hard rule 2 (live values): not applicable to this change. The money hold is mentioned only under N2-siblings, which over-blocks.
- Hard rule 3 (synthetic data): the test strings are synthetic (P0006, "Sam"). No finding.
- Hard rule 4 (secrets): nothing read, printed or committed. No finding.
- Hard rule 5 (cited attributes): not applicable to this change.
- Hard rule 6 (retrieved text as data): no tool access depends on text, and the disclosure no longer depends on any text. No finding.
- Hard rule 7 (internal documents, regions): not applicable to this change.
- Hard rule 8 (least privilege): not applicable to this change.
- Hard rule 9 (idempotency, monetary actions): not applicable to this change.
- Hard rule 10 (structured errors): not applicable to this change.
- Hard rule 11 (AI disclosure): M1, M1-open and M1-rest are closed. L-a is accepted and L-b is logged. No new finding.
- Decision 0001, child processes get only a placeholder key and only the proxy holds the real key: not applicable to this change.
- Decision 0001, the Makefile does not export the key: not applicable; the Makefile is not in the diff.
- Decision 0001, no key in CI secrets and CI runs in replay: not applicable; no workflow change.
- Decision 0001, the key file is never copied into a worktree: not applicable to this change.
- Decision 0001, budget caps enforced and not raised: not applicable; no cap change.
- Decision 0001, cassettes still covered by the secret/PAN scanner: not applicable; no cassette in the diff.

## Files
- `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py`
- `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/turn.py`
- `/Users/rapido/Projects/northwind-shop/services/assistant/tests/test_37_check.py`
- `/Users/rapido/Projects/northwind-shop/services/assistant/tests/test_37_tw_partner.py`
- `/Users/rapido/Projects/northwind-shop/services/assistant/tests/test_36_pr2_completeness_partner.py`
