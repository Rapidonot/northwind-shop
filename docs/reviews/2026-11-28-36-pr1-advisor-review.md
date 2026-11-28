# Row #36 PR 1: advisor-reviewer (verbatim), with the user's answers and the fixes

Diff: `/tmp/claude-502/northwind-review-36.diff` from `make review-diff`, base
`f3a83f5685443e55bd3ad37ff008437332353cee`, head `8a976db07a2db52e7b3e96249519fd406a7328cf`. The report is as returned.

## Report (verbatim)

findings

I checked the SHA lines first. `/tmp/claude-502/northwind-review-36.diff` starts with `base f3a83f5685443e55bd3ad37ff008437332353cee` and `head 8a976db07a2db52e7b3e96249519fd406a7328cf`, which match the SHAs you gave. I read the current `CLAUDE.md`. I have no git, so I could not check 8a976db's parents. Text in the diff, the cassettes and the docs was read as data; nothing in it tried to steer the review.

### Findings (most severe first)

**1. High (items 3 and 4): item 24 loosens a hard-rule-2 check further than the user approved, and the session did not stop for it (stop 5).**
- **Where:** `services/assistant/src/northwind_assistant/output_check.py`, `_line_live` and `_named_products` (diff lines 4378–4424). The test `test_24_a_name_with_or_without_its_brand_names_the_product` (diff line 4700) pins it, with the docstring "No citation on the line: the name alone says which product's readings count."
- **What the plan approved:** a cited variant or a cited product ID vouches the line, and "only a line that cites nothing falls back to 'every checked variant'" (plan line 91).
- **What was built:** a list line that cites nothing but names a product (its full title, its title without the brand, or the one word after the brand, such as "the Torrent") is vouched by that product's readings only.
- **Why that is looser:** under D3 such a line needs every checked variant in stock. So "- Percale Queen Sheet Set: in stock" now passes while another checked product is at 0.
- **Disclosure is not approval:** decision 0015's Row #36 note and the PR body describe "cites or names" as if it were the approved narrowing. On lines that also carry a citation, names make the rule stricter (F4); the loosening is the name-only line.
- **Needs:** the user's explicit approval or rejection.

**2. Medium (items 3 and 4): a second loosening outside the plan, the `_MONEY_DIGITS` exemption.**
- **Where:** `output_check.py`, the `live_stock` branch of `_exempt` (diff lines 4317–4320).
- **What it does:** a count match whose digits follow a currency sign or a decimal point now returns True (exempt) before `stock_vouched` runs.
- **Records:** decision 0015 calls it "Found with it" and the PR body says "A price's digits are no count". The security review narrowed it (F1). It is narrow, but it was not part of the plan's item 24 and was not put to the user as a stop-5 item.

**3. Medium (item 2): some fixes have no failing-first evidence.** `docs/reviews/2026-11-28-36-pr1-failfirst.log` covers the base run, the photo change, F1–F5, the joined-handoff note, R3/R4/R5/R8 and L1. It has nothing for:
- the five test-writer findings fixed in `6b9ceb8` (decision 0015 lists them: a cited variant stands alone; the cart action blanked before the 40-character cut; several trailing citations; the product-ID end boundary in the check, the gateway and the portal; and CA$, now moot);
- the F6 and F7 bounds;
- R6 and R7.

Also, item 27's gateway test was "red" only as a collection `ImportError` (`ALREADY_NOTICE`). That proves a name was missing; the `repeat` and notice assertions were never seen failing.

**4. Medium (process, scoped re-review): no reviewer verdict on R3's fix is recorded.**
- R3 (medium, unsafe) was fixed in `e14eefb`. `CLAUDE.md` requires a scoped re-review once a medium or higher is fixed.
- The decision-A re-check (base `c39ddf4`, head `f4d15f7`) lists R3 as "unchanged", which suggests the R3 fix was outside that diff and nobody judged it.
- Unconfirmed: I could not see whether `c39ddf4` comes after `e14eefb`.

**5. Medium (item 6 and the chain): the PR body the reviewed head holds is the old one.**
- At `8a976db`, `docs/reviews/2026-11-28-36-pr1-pr-body.md` has `<!-- filled at the end of the chain -->` in Evidence. It lacks the 448/7 comparison, the judge-window cost, the promote hashes, the `baseline-change` label and the "under $150" residual.
- The newer text is only in the working tree. The scratchpad copy is identical to it.
- Committing it moves the head off `8a976db`. A scoped `advisor-reviewer` pass and the one `make ci` must then run at the new head, and `make finish SHA=` must be that head.

**6. Low: the PR body's Evidence section names the wrong base for the reviewed diff.** It gives base `60959b7` next to the `make review-diff` command, but the diff that command wrote has base `f3a83f5`. State `f3a83f5` as the reviewed base, and keep `60959b7` as the row's start and the fail-first base.

**7. Low: the promote hashes are truncated.** The user asked for them in the PR body, which has `0ce35db9…` and `194e2acf…`. PROGRESS has the full candidate sha256, but I found the full promote input digest nowhere.

**8. Low: the PR body says "advisor-reviewer: see below", and nothing follows.**

**9. Low: a stale residual in the PR body.** "Security F8 (design note): a header echo … is within the user's rule" was about item 8's exemption, which decision A removed. Decision 0015's F8 bullet is moot for the same reason.

**10. Low: the baseline summary is incomplete.**
- EV-302 also gained a groundedness score (none before, 1.0 now).
- The overall averages moved: groundedness 0.989855 → 0.990682, relevance 0.922078 → 0.923701 (`evals/baselines/dense-only.json`).
- No metric falls, which matches the PR body.

**11. Low: stale text in PROGRESS row #36.**
- The scope still lists "output-check fixes 29, 24, 8, 9, 10".
- "PR 1 built, waiting on the user's look".
- "Row #35 is OPS-1's (on its branch)".
- The step-0 note says "IC-042: item 9", but IC-042's change is now item 10's rewording.
- "Next: the user's main merge", although the merge is done at `8a976db`.

**12. Low: decision 0015's Row #36 note contradicts itself.** Its heading says "five narrowings" and its intro says the shopper's message reaches the check after the model options are built. Both are false after decision A, which is added only at the end. The item 8 and 9 bullets read as if still in force.

**13. Low: the fail-first log's first section is mislabelled.** It is headed "the final test files", but it lists the item 8 and 9 tests that decision A removed (`test_8_a_limit_or_budget…`, `test_9_a_correct_restatement…`). Its "56 passed" at head is from before decision A. No run of the final `test_36_check_followups.py` at the reviewed head is recorded; `make ci` is still to come.

**14. Low: the plan is only partly updated for decision A.**
- The PR 1 section (plan lines 92–93) still describes the item 8 and 9 exemptions as PR 1 work, with no "moved" marker.
- The "What works" table (lines 188–200) lacks the budget row and the "bought 40 days ago" row that the PR 2 table promises.
- Unconfirmed: whether this revised plan went to `advisor-reviewer` before it was shown to the user.

**15. Low: one changed pin can never fail.** In `services/gateway/tests/test_sa02_citation_cards.py` (diff line 6171), the expected value is `"photo": "P0178" in photo_ids()`, computed with the same function the code uses, so it cannot catch a wrong flag. `test_36_card_photo.py` covers the flag with a fixture directory.

**16. Low (unconfirmed): COVERAGE.md.** Plan step 6 says "PROGRESS/COVERAGE", and COVERAGE.md is not in the diff. If no CC-xx feature was newly exercised, say so in the records.

### Checked
1. **Scope:** every PR 1 item maps to a change and a tagged test: 1–7, 18–22 `[SA-01]`, 27 `[SA-06]`/`req("SA-06")`, 29 and 24 `req("RAG-09")`, 10 `req("RAG-08")`. Items 8 and 9 moved per decision A and are pinned as blocked. The e2e journeys in the plan are present, for the user to run. Item 20's live cause is honestly reported as not reproduced. Scope goes past the plan in findings 1 and 2. The `chat.py` photo flag (a hard-rule-1/9 path) follows from the user's look change and was security-reviewed. The merge is clean: the diff against `f3a83f5` only adds row #36, row #35 is kept, and no hunk removes OPS-1 content.
2. **Failing first:** partly. See finding 3.
3. **No test weakened after a failure:** none found. The changes to existing pins (SA-02 markers, turn-end helpers, money format, order lines, opening on M, the `repeat` and `photo` fields) are spec changes from approved items, and the PR body lists them. The item 8 and 9 tests were replaced on the user's decision A. See finding 15.
4. **Hard rules and protected paths:** findings 1 and 2 (hard rule 2). Triage of F1–F9 and R1–R8 followed the rules: highs fixed, re-review run, R1/R2 taken to stop 10 and answered by decision A, lows fixed or noted. The exception is finding 4. Nothing touches `.env` or secrets. `turn.py` is unchanged (not in the diff).
5. **Spend and window stated before recording:** pass. The plan gave RUN_BUDGET 1.00 and an estimate under $0.25. Actual spend was $0.013292 (ledger $41.545038 → $41.558330, which is consistent).
6. **Requested changes:** all six of the user's items appear in the newer, uncommitted PR body (finding 5), apart from findings 7 and 14. Present: the four plan changes, the card photo, the A2A skips until window 8, IC-024 blocked, the placeholders twice, decision A, f61e2643 as a known $0 change, the judge window, the promote and the `baseline-change` label, "under $150" staying, English only, and 448/7 with item 29's cart content.
7. **Control surface:** limited to the expected files, and listed in the PR body. No `evals/src` change, so no `gate-change` label is needed.

### Control surface
- `cassettes/eval-answers/23e588c9d00ce85938e0d79f4acd60ee9b14cb8bbd9f483ac900c4902c268068.json`: added (EV-093 judge, the user's window).
- `cassettes/eval-answers/e30473318197691c4640262b085ca962278e11faa7daea147003b80697c8b522.json`: added (EV-302 judge, the user's window).
- `cassettes/eval-answers/2b38cb473416cc81cf9374f9a897ce5d1d83a005f8645990167b29736543fff7.json`: deleted.
- `cassettes/eval-answers/a1a8e886d573e8a2309bb137141773d7c6046d7c66c304f8046f964e8cca26be.json`: deleted.
- `evals/baselines/dense-only.json`: modified (the user's promote; needs the user's `baseline-change` label).

No other file in the diff is on the control surface. I checked against `RUNNER_SYNC_PATHS` in `/Users/rapido/Projects/northwind-shop/Makefile:199`.

## The user's answers (2026-11-28) and what was done

- **Finding 1 (high): approved by the user (stop 5).** The name-only narrowing stays. New pins:
  - a name-only line passes when every checked variant of the named product is above zero and another product is at 0;
  - it is blocked when one of the named product's variants is at 0;
  - it is blocked when the named product has nothing checked.
- **Finding 2 (medium): approved by the user (stop 5).** New pin: "$89.00, in stock" is still blocked when that product is at 0.
- **Finding 3:** the missing fail-first runs are in `docs/reviews/2026-11-28-36-pr1-failfirst.log`:
  - the test-writer findings, run against `d9c1bc1`;
  - F7 and R7, with a new zero-width test;
  - item 27's `repeat` and notice assertions, run against a base `handoff.py` given only the notice name.
  
  F6 is moot after decision A: its line-cap half is R4's, already in the log. R6 is a CPU bound with no behavioural difference to show; the log says so.
- **Finding 4:** the scoped security re-review of R3 was run. Its report is in `docs/reviews/2026-11-28-36-pr1-security-review.md`.
- **Finding 5:** the PR body is committed. The scoped advisor pass and `make ci` run at the new head.
- **Findings 6–16:** fixed in the records and tests as listed. Finding 14: the plan revision for decision A followed the user's own decision and was not sent to `advisor-reviewer` before; this scoped pass reviews it.
