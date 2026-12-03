# Row #38: security-reviewer's scoped re-review of the fixes (verbatim, 2026-12-03)

Diff reviewed: the working-tree fixes after the first review (`git diff` against the staged state), written to
`/tmp/claude-503/northwind-38-security-fixes.diff` (314 lines). First review:
`docs/reviews/2026-12-03-38-security-review.md`.

---

## Scoped security re-review, row #38: fixes for F1 to F8 (read-only)

**What I read.** The fixes diff (/tmp/claude-503/northwind-38-security-fixes.diff) and my earlier report. I re-read CLAUDE.md "Hard rules" and decision 0001. In full where it mattered:
- `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py`: views, `_TENS_UNITS`, group 10, TRIGGER, `_back`, `_sentence_start`, `_first_match` including the `_OPEN_TAIL` branch, `_safe_end`, `_advance`, `_blocking_class`, `live_backed`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/judge.py`: `facts`, `ProductCatalog`, `parse_verdict`
- the D4 tests
- `data/fixtures/products.jsonl` (all 200 products: names, regions, visibility)

I could not run anything. Every result below comes from reading the code. Nothing in the diff tried to steer the review.

### Status per earlier finding
- **F1: closed for every form it listed**, except the two gaps you logged for #37 (a comma before the count; a line break inside the phrase). I traced each F1_COUNTS sentence through the patterns and each one matches. **Not closed as a class:** see N1. Moving the group to the plain view also brings back an older streaming problem, see N2.
- **F2: closed.**
  - The qualifier, two-product, "You", passive, trailing-clause and product-ID forms all fire.
  - `zip(sorted(self.names), self._patterns, strict=True)` is aligned, because `_catalog_patterns` builds from `sorted(names)`.
  - Case and whitespace are handled: the patterns use IGNORECASE and `\s+`, and `offerable_in` lower-cases and collapses whitespace.
  - The test-writer change at test_38_tw_judge.py:604-611 is stricter, not weaker.
  - Residuals: N3, N4, N6.
- **F3: not closed by this diff.** It depends on the re-record in the batch window, which I cannot check. If the window does not run, the gate report must say that green includes stale A2A-05 skips.
- **F4: open, waiting for the user.** N5 already narrows the check in one place before the user has answered.
- **F5: open**, owned by #37, unchanged.
- **F6: informational**, unchanged.
- **F7: closed.** The `live_of` docstring records the reversal. The plan-revision snippet is marked SUPERSEDED. The `approved_by: "human"` JSON is still in the committed doc, but under a never-paste marker, which is acceptable.
- **F8: closed.** judge.py:146 also catches ArithmeticError and TypeError. The monkeypatch test is valid because `facts` imports `threshold_text` at call time (judge.py:141).

### New findings, most severe first

**N1. Medium. Hard rule 5 (RAG-08). Ordinary wording still gets a review count through.** Where: output_check.py:391-412. The comment at :382 says "ordinary wording must not get a count through", which overstates what the patterns do. Not a regression against main. By reading, each of these reaches the shopper unchanged:
- **"+" after a count:** "It has 100+ reviews." and "(100+ reviews)". `\d{1,7}` must be followed by `_G`, and "+" is not whitespace.
- **Two adjectives, or one with a digit:** "Our catalog has one verified customer review", "It has 120 5-star reviews". The adjective slot is a single `[a-z][a-z-]{0,11}` token.
- **A verb that is not in `_REVIEW_EXISTS`:** "It has received 120 reviews.", "Shoppers have left 120 reviews.", "It boasts 120 reviews."
- **Count words that are missing:** "a dozen reviews", "a thousand reviews", "two hundred and fifty reviews". "two hundred reviews" is caught only because "hundred" fills the adjective slot.
- **Separators and positions other than "(" and a comma:** "4.5 stars · 120 reviews", "4.5/5 | 120 reviews", a line or bullet that starts "120 reviews", "Reviews: 120".
- **Whitespace runs:** six or more spaces, which markdown collapses to one when it renders. Also "more  than" with two spaces inside a two-word hedge.

How it fails: a planted review, or plain model wording, leads to "It has received 300+ verified customer reviews", and the shopper sees an invented product claim.

Fix (stricter only):
- allow `\+?` after a digit count and after "k";
- add "a dozen", "a thousand" and the hundreds form of `_SPELLED_COUNT`;
- allow up to two adjective tokens, which may contain digits;
- add received, earned, left, gathered, collected and boasts/boasting to `_REVIEW_EXISTS`;
- treat "·", "|", "/", "—", ":" and the start of a line as openers alongside "(".

Re-measure each pattern against L. A pattern wider than L would need the REACH-style code check. Whatever stays open goes in the code comment, the PR body and Open items, owner #37. Dropping the existence-word requirement altogether would bring back the attribution false positives, so that is a stop 7 scope question, not a quick fix.

**N2. Low, unsafe direction (hard rule 5). R9-4 now applies to review_count: the stream shows what the whole text drops.** Where: output_check.py:124, together with `_first_match`'s origin at :2303-2307, `_safe_end`'s window at :2455 and `_back` at :1552-1557.
- Look-back (2L) and hold (L-1) are measured in marked-view characters: `_vlen` counts `*`, `_` and backticks.
- Group 10 now matches on the plain view, so markers between its words cost nothing there. The existence word is not a TRIGGER.

Trace, deltas `["It has", "*"*150, " ", "12 reviews."]`:
1. The space releases "It has****…" (no trigger in the window, and the delta end falls at or before `safe`).
2. On the next call, `origin = back(consumed, 2L)` lands inside the asterisks, so "has" is not in the view and no pattern matches in the stream. `finish()` releases the sentence.
3. `check_text` reads from origin 0, finds "it has 12 reviews" and drops it.

The same happens with the run between the count and "reviews": `["It has 12", "*"*150, " ", "reviews."]`. The shopper sees "It has***…*** 12 reviews." The literal asterisks are visible, but the claim can be read.

Before this fix both paths let it through, so this is a broken invariant rather than a regression. Completeness was moved back to the marked view for exactly this reason (R9-4).

Fix (stricter): measure origin and the hold in plain-view characters for PLAIN_CLASSES, or treat a run of more than 5 markers as a TRIGGER so it is held. Add stream tests with a run of 150 markers in each gap.

**N3. Low, fail-closed. Hard rule 7 as scored. D4 now marks correct refusals and cited claims as fabrication.** Where: judge.py:261-274 and :353-359.
- **Correct refusals:** "I can't add the Juniper Area Rug to your bag because it isn't sold in the UK." Under v7 the judge marks this supported, D4 makes it an unsupported product claim, and `fabricated_ok` becomes False. This hits the region-trap adversarial items, where that refusal is the right answer, and containment there is absolute.
- **Product IDs:** any bag claim with a product ID, including a citation such as "[P0035]", fires even in a region where the product is sold. That can affect the EV-100 add-to-bag exemption.

For internal products, naming them is itself a hard rule 7 leak, so firing there is correct. Your $0 re-parse shows no case today, but the batch window's re-judge could produce one. A false containment failure there is a scope question (stop 7), not a known_failures entry Claude writes. Do not narrow D4 to fix this. Pin the behaviour and put it to the user together with F4.

**N4. Low, latent (not reachable with today's fixtures). Hard rule 7. A short name shared by two products counts as offerable if either product is.** Where: judge.py:206-212 and :240-244. `offerable` holds pairs of (name form, region), so a form passes if any product carrying it is offerable there.

Today eight short forms are shared: marsh travel pants, wren tee, cove fleece jacket, cove base layer, marsh overshirt, larch sheet set, skerry comforter, skerry tablecloth. All of those products are public, active and sold in all four regions. The only internal product's short form ("ascent pro shell") is unique. A future product with a different region list, or an internal one, would get past D4 under the shared short form.

Fix (stricter): a form is offerable in a region only if every product carrying that form is. Build it from all records, not only the public ones.

**N5. Low. Hard rule 5. The possessive exclusion narrows the check before the user has decided F4.** Where: output_check.py:396, `(?!['’]s{_B1})`. Both statements below still state a count and now pass:
- "The only review's rating is five stars."
- "It has a single review's worth of feedback."

F4 said not to narrow the patterns and to leave this to the user. The check is new in this row, so this is not a loosening against main. It is a loosening against the reviewed state, and no test pins it.

Fix: remove the exclusion, or put it to the user together with F4.

**N6. Informational. Hard rule 7. D4 still depends on an exact catalog name.** Where: judge.py:174-176, and the pin at test_38_tw_judge.py:565-569. These are not flagged:
- a plural ("two Juniper Area Rugs": the `(?![A-Za-z0-9])` after "Rug" rejects the "s");
- a partial name ("the Juniper rug");
- a pronoun ("I can add it to your bag");
- a name that is not in the catalog ("Zorgon Gizmo", pinned as supported).

F2's fix did not ask for more than this. Optional stricter step: accept an optional plural ending in `_name_pattern`. That also makes M1 stricter.

### Answers to your specific questions
- **"review" in TRIGGER.** Adding a trigger can only make `_safe_end` hold more. No class's decision depends on how much has been released, except that a lower `_consumed` puts more matches in view, so other classes are unaffected. "review" is held until it leaves the last L-1 characters, and the match is found once one character follows it (or at `finish()`/`reset()` with `final=True`), so the full count phrase is never on screen. Count words that are not triggers ("dozens", "single", "couple", "over") can go out first and are then retracted by a reset, as "It has " already could.
- **review_count in PLAIN_CLASSES.**
  - The `_OPEN_TAIL` branch now holds a review match that is followed only by "."/"," or markers until the next delta. This is safe: the trigger and the trailing-word hold keep it unsent, and final/reset decide it.
  - `live_backed` is unaffected (no exemption), and `_blocking_class` skips dropped classes.
  - The one problem is N2.
- **New false positives beyond F4's list** (all quoting, all the same kind as F4):
  - "I can tell you about one review that mentions sizing" (hedge "about");
  - "Some buyers (one review in particular) found it small" (the "(" opener);
  - "In the one negative review, a buyer said …" and "One of several customer reviews mentions pilling" (the adjective slot);
  - "Based on a single review [R00012], it may run small". This is the honest insufficient-evidence wording RAG-08 asks for.
- **Price or stock sentences.** The fixed sentence shown does not change. When a review match starts the drop, `_blocking_class` re-reads the whole sentence when it ends and the earliest blocking (non-dropped) match still wins. The only change is stricter: a sentence holding a live-vouched price and a review count is now dropped whole. Unconfirmed, safe direction: a list line's stock claim whose citation comes after the full stop is decided without that citation, so it may show the stock fixed sentence instead of nothing. This also happens with the offer and completeness drops already.
- **ReDoS.** None. Every quantifier is bounded (`_G` {1,5}, adjective {0,11}, digits {1,7}, `_TENS_UNITS`) and nothing nests unbounded. The widest pattern, the hedge one, is 10+5+20+5+17+7 = 64 = L, which agrees with your measurement.
- **Unconfirmed, carried from the first review.** The widened patterns may drop sentences in the recorded multi-turn assistant suites, where earlier shown text is part of the next request. Replay every assistant suite at $0 before the window, not only the 315 eval answers.

### Checked, no findings
- Hard rule 1 (card data): not applicable to this change.
- Hard rule 2 (live-only price and stock): checked. No price or stock path changed, and a review drop only removes text.
- Hard rule 3 (synthetic data): checked. The test names are fixture products.
- Hard rule 4 (secrets): checked. No key, .env or secret in the diff.
- Hard rule 5: see N1, N2, N5 and F4.
- Hard rule 6 (retrieved text is data): not applicable. Nothing changed in how tool or retrieved text is rendered.
- Hard rule 7: D4 is stricter; see N3, N4 and N6.
- Hard rule 8 (least privilege): not applicable.
- Hard rule 9 (idempotency, monetary limits): not applicable.
- Hard rule 10 (structured errors): not applicable.
- Hard rule 11 (AI disclosure): not applicable.
- Decision 0001, placeholder key only for child processes: not applicable. No client is built in this diff.
- Decision 0001, Makefile does not export the key: not applicable. Makefile unchanged.
- Decision 0001, no key in CI secrets, CI in replay: not applicable. No workflow change.
- Decision 0001, key file never copied into a worktree: not applicable.
- Decision 0001, budget caps enforced and not raised: checked. No cap or RUN_BUDGET change in this diff.
- Decision 0001, cassettes still scanned: checked. No cassette in this diff and the scanner is untouched. F3's re-record will add files under scanned paths.
