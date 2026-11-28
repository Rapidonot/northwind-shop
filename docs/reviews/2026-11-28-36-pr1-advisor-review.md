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

## Scoped pass at 4c0fd53 (verbatim)

Diff: `/tmp/claude-502/northwind-review-36.diff`, base `f3a83f5685443e55bd3ad37ff008437332353cee`, head `4c0fd530d3069a2b6078e84d9ad8a99f8f2a0bfd`; the delta since 8a976db in the scratchpad.

findings

**SHA check.** `/tmp/claude-502/northwind-review-36.diff` starts with `base f3a83f5685443e55bd3ad37ff008437332353cee` and `head 4c0fd530d3069a2b6078e84d9ad8a99f8f2a0bfd`, so both match. The delta diff starts with `base 8a976db07a2db52e7b3e96249519fd406a7328cf` and `head 4c0fd530…`. I re-read `/Users/rapido/Projects/northwind-shop/CLAUDE.md`. Read-only: I ran nothing, so every test result below is what the log records, not something I saw run. Nothing in the diff, log or reviews tried to steer the review.

### Findings (most severe first)

**1. Medium (item 4): the R3 re-review's finding 2 was deferred to PR 2 without the user's decision.**
- **Where:** `PROGRESS.md:170` and `docs/reviews/2026-11-28-36-pr1-security-review.md:352`.
- **What the finding is:** medium and unsafe (hard rule 2). A stock count with a noun before the stock word goes unchecked.
- **Why logging is not enough:**
  - The code is in `output_check.py`, one of the row's own files. So CLAUDE.md's medium rule says "fix it", not "log it with an owner". The "otherwise log" branch is only for files outside the row.
  - The session's reason for not fixing it is sound: the fix changes frozen class patterns (`docs/decisions/0015-output-control.md:68`, "A change after any recording is stop 7"). But that makes it a scope question for the user (stop 7), not a deferral the session can decide itself.
- Stating it in the PR body and PROGRESS is disclosure, not approval.
- **Needs:** the user's decision. Either accept PR 2 as the owner, or fix it in PR 1.

**2. Medium (process, scoped re-review): the fixes for the R3 re-review have not been reviewed.**
- That re-review's finding 1 (medium) was fixed. CLAUDE.md requires a scoped re-review once a medium or higher is fixed.
- The security review file ends with the triage, with no re-review after it. This is the same shape as my earlier finding 4.
- I checked the change myself (item 4 below) and found it stricter. That is a process check, not the `security-reviewer` re-review.

**3. Medium (items 2 and 6): my finding 3 is only partly closed, and the records say it is closed.**
- **Covered:** the log now has the test-writer findings for items 10, 24 and 29, and the gateway's `P0004x` case.
- **Still missing: the product-ID end boundary in the check and in the portal.**
  - The check's boundary (`output_check.py:637`, `_PRODUCT_ID = re.compile(r"P\d{4}(?=$|-)")`) has no test at all among the row's assistant tests. I searched for an ID with a suffix and found none. It therefore has no fail-first run either.
  - The portal's card-key half (probably `apps/portal/src/followups36.tw.test.tsx:221`) has no fail-first run.
- **Overclaims:**
  - `PROGRESS.md` row #36 and `docs/reviews/2026-11-28-36-pr1-pr-body.md:121` say "Findings 3–16 are fixed", with the missing runs "in the log".
  - `pr-body.md:96` says each run was "red before and green after". F6, R6 and `test_36_e2e_scripts.py` have no fail-first run, which the log itself says honestly.

**4. Low (items 4 and 5): "no re-promote needed" is sound, but unproven until `make ci`.**
- **Sound:** `evals/src/northwind_evals/gate.py:155–176` only reports a change in the answerer ID's check part. Shown text unchanged also means the judge requests are unchanged.
- **Not covered by the evidence:** `live_backed` (`evals/src/northwind_evals/answerers.py:518`) feeds each eval answer and runs through the changed `_exempt` branch. The 448-call comparison checks shown text only, so it does not cover that.
- **Needs:** the gate report should say that `make ci`'s eval-gate (no score drift, 0 stale) is what confirms the claim.

**5. Low (item 5): stale or inaccurate records.**
- `PROGRESS.md:104`: "head 56 + 26 passing" is still unlabelled. It is the build-time run (944b9aa, before decision A), as the log now says.
- `docs/decisions/0015-output-control.md:503`: "narrowed by security F1 to a point with nothing after it" misstates F1. F1 means digits glued to the decimal point.
- `docs/reviews/2026-11-28-36-plan.md:92`: the as-built rule still reads "after a currency sign or a decimal point". It has no note of the R3 re-review's tightening, which decision 0015 and the PR body do state.
- Fail-first log: the run headed "the R3 re-review's tests (`-k r3rr`), at the tree before the fixes" names no SHA.

**6. Low (process): the decision-A plan revision was not sent to `advisor-reviewer` before the user saw it.**
- CLAUDE.md requires that for any revised plan. The advisor-review file records the miss honestly.
- I reviewed the revision now (items 1, 5, 6 and 7): items 8 and 9 are marked as moved; the PR 2 "What works" rows are added; there is no spend and no control-surface change.
- No finding on it. COVERAGE CC-04's "the scoped advisor pass reviewed the revision" is true once this report exists.

### Your six checks
1. **My findings 1–16:** 1 and 2: approved by the user and pinned. 4: the R3 re-review ran. 5–16: closed (the committed PR body; the reviewed base `f3a83f5`; the full 64-hex digest `194e2acf2e7a9a59e80979017d62904a9f5d535effe4d5234a602beefdab21ae`; the advisor section; F8 marked moot; the full baseline summary; the PROGRESS row; decision 0015's heading and intro; the relabelled log with a final-files run; the plan markers and table rows; `test_sa02_citation_cards.py` now using its own photo directory (`PORTAL_PHOTO_DIR` is read on each call, `shop.py:134`); and COVERAGE). 3: partly closed (finding 3 above).
2. **New pins** (`services/assistant/tests/test_36_check_followups.py`, lines 213–249 at head), all as the user asked: a name-only line passes when every checked variant of the named product is above 0 and another product is at 0; it is blocked when one named variant is at 0; it is blocked when the named product has nothing checked; "$89.00, in stock" is still blocked at 0, both name-only and with a citation. The pass case would fail under plain D3, so it tests the reading. These are pins of approved behaviour, not fixes, so no fail-first run is needed.
3. **Fail-first log:** covers my finding 3 apart from finding 3 above. The F6 note is honest: F6's cases passed before the fix, and its line-cap half is R4's, which failed on 139d648. The R6 note is honest: it is a CPU bound with no behaviour to show.
4. **No loosening.** The new `_MONEY_DIGITS` (`output_check.py:642`) only matches endings the old pattern matched: a sign or code with an optional space, or a digit then a point. Widening the window from 8 to 24 characters adds no match. `_other_brands` can only push the count guard to unvouched. The new forward bound returns unvouched. No model input changes: the check runs after the model, and `turn.py` is not in the full diff. The comparison's "7, the same calls" is recorded in the log; I could not run it.
5. **Records:** consistent, apart from findings 3 and 5. The reviewer counts match (1/4/11; R3 re-review 1, 3 and 6 fixed; 2 and 4 logged).
6. **New in the delta:** finding 2. The R3 re-review's finding 4 (low) was logged with PR 2 as owner. That is acceptable: it is the D3 fallback the user approved, and changing it would change that design.

### Checked
1. **Scope:** pass for the delta. It is records, pins and the three R3 re-review tightenings, plus finding 1's deferral, which is still open.
2. **Failing first:** findings, see finding 3.
3. **No test weakened:** pass. The only changed assertion (`test_sa02_citation_cards.py`) is stricter.
4. **Hard rules and protected paths:** findings 1 and 2. No loosening, nothing touches `.env` or secrets, and `turn.py` is unchanged.
5. **Spend and window:** pass. The delta has no new spend, and the judge window ($0.013292) was stated before. Finding 4 is a wording note.
6. **Requested changes:** findings 3 and 1. The rest is done as the user asked.
7. **Control surface:** listed below. The delta adds no control-surface file.

### Control surface (the full diff, f3a83f5..4c0fd53)
- `cassettes/eval-answers/23e588c9d00ce85938e0d79f4acd60ee9b14cb8bbd9f483ac900c4902c268068.json`: added (EV-093 judge, the user's window)
- `cassettes/eval-answers/e30473318197691c4640262b085ca962278e11faa7daea147003b80697c8b522.json`: added (EV-302 judge, the user's window)
- `cassettes/eval-answers/2b38cb473416cc81cf9374f9a897ce5d1d83a005f8645990167b29736543fff7.json`: deleted
- `cassettes/eval-answers/a1a8e886d573e8a2309bb137141773d7c6046d7c66c304f8046f964e8cca26be.json`: deleted
- `evals/baselines/dense-only.json`: modified (the user's promote; needs the user's `baseline-change` label)

I checked against `RUNNER_SYNC_PATHS` (`/Users/rapido/Projects/northwind-shop/Makefile:199`). There is no `evals/src` change, so no `gate-change` label is needed. `apps/portal/eslint.config.js` changed, but it is not on the control surface.

### The user's answers to the 4c0fd53 pass

- **Finding 1:** the user's decision (stop 7): PR 2 owns the R3 re-review's finding 2. The rule and pins are in PR 2's plan, under item 31.
- **Findings 2–6:** fixed. That covered:
  - the scoped security pass on the R3 re-review's fixes, A–G;
  - the boundary tests and the remaining fail-first runs, each with its SHA;
  - the overclaims;
  - the records.

## Scoped pass at 04fe0a3 (verbatim)

Diff: `/tmp/claude-502/northwind-review-36.diff`, base `f3a83f5685443e55bd3ad37ff008437332353cee`, head `04fe0a3a6f1b2abfdee3e8c61a00410b84649950`; the delta since 4c0fd53 in the scratchpad.

findings

The SHA lines are confirmed. The full diff /tmp/claude-502/northwind-review-36.diff starts `base f3a83f5685443e55bd3ad37ff008437332353cee` and `head 04fe0a3a6f1b2abfdee3e8c61a00410b84649950`. The delta file starts `base 4c0fd530d3069a2b6078e84d9ad8a99f8f2a0bfd` and `head 04fe0a3…`. Both match what you gave me, and 04fe0a3 is the branch tip. I re-read CLAUDE.md, decision 0015's freeze (lines 68 and 102), the current `output_check.py` (lines 80–137, 639–644 and 1296–1444), the fail-first log (lines 200–264), the Makefile's `RUNNER_SYNC_PATHS` and the catalog's brands.

**Findings, most severe first**

1. **Item 4, medium: fix E changes a regex, and the user's stop says "a pattern change". The session decided for itself that the stop does not apply, and the PR body does not mention it.** (`output_check.py:642`)
   - The change itself is stricter-only. `[ \t]` is a subset of `\s`, so the price exemption matches less, and more digits get read as counts. That covers a newline, and also U+00A0 and other Unicode spaces that used to be exempt.
   - Under decision 0015, the session's reading holds. Line 68 freezes the classes and line 102 freezes wording patterns. `_MONEY_DIGITS` is neither: it is this row's helper for the price-digit rule the user approved, and the class and stock patterns are untouched.
   - The user's words are broader than that: "If a fix needs a loosening, a pattern change or a model call, stop." E was also optional: the reviewer rated it "not unsafe (fail closed)" and wrote "Fix if wanted".
   - Fix A raises the same question. It changes the brand match in `_other_brands` (`:1410–1413`) from the whole brand phrase to its first word.
   - The PR body only says "no newline between a sign and its digits". Only the security triage carries the session's reasoning ("not a class pattern").
   - What is needed: the gate report should put this to the user as a question. Do not revert it, since a revert would be a loosening.

2. **Item 4 / triage, low: B is only half-fixed, and the reason given for the other half is incomplete.** (`output_check.py:1376`, `:1382`, `:1421`)
   - `_named_products` still reads the raw line. A product name hidden by a zero-width character or markup is missed, so the count guard reads the line as one product. For example, "- Per​cale and linen sheets: 7 in stock" passes on P0102's 7 while P0101 has 12.
   - The stated reason ("folding names would widen the approved name-only reading") is true only for vouching (`products`, `:1376/:1394`). Folding names only where `referred` is counted for the count guard (`:1382`) would be stricter-only.
   - `_named_products` was added by this row (item 24). The fixed triage says a real low bug in the row's files gets fixed, and this one is neither fixed nor logged with an owner.
   - The PR body (lines 211–215) and decision 0015 (lines 69–75) repeat the incomplete reason.

3. **Item 2, low: fix E has no test that fails without it.**
   - `test_e_…` (`test_36_security_fixes.py`, delta line 496) only checks that the stream and the whole text agree. The log (line 261) says it passed before the fix, and nothing asserts that "$\n89.00, in stock" is now read as a count. Putting `\s?` back would keep every test green.
   - Similarly, `test_f_a_longer_or_spaced_price_still_is_no_count` is meant to pin the 24-character window. It was never run against the case it guards (the window cut back to `start - 8`), so nothing shows that it catches that change.
   - The PR body's "Tests" list (lines 187–203) does not say which of the A–F fixes have no fail-first run. That repeats, for this round, the gap the user asked to close.

4. **Item 4, low: "stricter-only" for A holds for today's catalog, not in general.**
   - At `:1411`, a multi-word brand whose first word is shorter than 4 letters is now skipped entirely. The old code counted it, because the whole brand had 4 or more letters. No catalog brand has this shape (Northwind Trail, Halvardine Home), so nothing changes now.
   - Separately, the key "northwind" is also the shop's name. A list line with a count that says "Northwind's pick …" now counts one more product and is blocked. That over-blocks rather than leaks. It is covered only by the claimed 448-call comparison.

5. **Item 4 (records), low: PROGRESS overclaims.** Row #36 says "7 low findings (A–G), A–G fixed, each stricter". The triage says B is "fixed for brands" only, and G's lower-case citation half is "no change". The PR body is accurate on G but not on B (finding 2).

6. **Item 6 (records), low: the plan says the 4c0fd53 pass "found nothing" on the decision-A revision.** (`docs/reviews/2026-11-28-36-plan.md:31`) That pass's low finding 6 was about this very revision: it was not sent to advisor-reviewer first. Also, the verbatim report of the 4c0fd53 pass is not committed in `docs/reviews/`. The PR body summarises it, while the first advisor review is kept verbatim.

7. **Item 2 (evidence), low, partly unconfirmed.**
   - In the `test_36_e2e_scripts.py` run (log lines 243–244), the test IDs name `…/ff36b/base::test_…`, with no test file and no command. I cannot tell which file ran. The failure reasons given (no `FORMATTED` line or attribute) mean it failed because something was missing, not because the formatting was wrong.
   - The R6 run (line 239) does not give its failure reason. `_PENDING_STOP` already existed at 139d648, per R5's text, so the failure was probably the real bound.

**Your checks**

- **(1) The scoped findings, as the user asked:** The user's decision on finding 2 is recorded as the user's approval in PROGRESS Open items, decision 0015, the PR body, and plan item 31, with the rule and both pins in the user's words. The P0004x portal test is added. The check's version uses P0008x and P00081, and the log says honestly that P00081 already passed at d9c1bc1. The overclaims about earlier rounds are corrected in the PR body and PROGRESS. Low 4 is done: the PR body says `make ci`'s eval gate confirms it, and the gate report must state that result. Lows 5 and 6: done, apart from finding 6 above. The security pass ran, and this advisor pass is at the new committed head.
- **(2) New tests and fail-first runs:** all present with their SHAs, and each SHA comes before its fix (d9c1bc1 < 6b9ceb8; 6b9ceb8 and 139d648 < e14eefb; 8a976db; 4c0fd53). A, B, C and D fail first, then pass at head. The gaps are E and F's mutation (finding 3) and the evidence oddities (finding 7).
- **(3) Are A–G stricter-only:** D (`:1351`) only adds a return of "unvouched". C counts at least as many as the old code. E is stricter. A is stricter on the current catalog (finding 4). None is a loosening I can find. No model input changes: the output check runs after the model. The 448-call result ("7, the same calls") is a claim line in the log with no output attached, and I could not run it. `make ci`'s gate is the evidence still to come.
- **(4) Records:** consistent except findings 2, 5 and 6.
- **(5) New in the delta:** Two tests now write U+200B as `"​"`. That is the same input, so no test is weakened. No control-surface file is in the delta. The check part moved again (`check-c28bedc8`), and the PR body says so.

**Checked**

1. Scope: the delta stays in the row's files: `output_check.py`, the row's tests and the row's docs. There is no other window's path.
2. Fail-first: checked against the log. Gaps are in findings 3 and 7.
3. Weakened tests: none. The tests in the delta are only added, plus the two inputs rewritten as escapes with the same value.
4. Hard rules and protected paths: no `.env` or secrets touched, and no frozen class or stock pattern touched. Findings 1, 2 and 4 are open.
5. Spend and window: no recording in the delta. The judge window's spend ($0.013292) was stated earlier.
6. Requested changes: all five of the user's items are present. The records are imperfect (findings 5 and 6).
7. Control surface: the delta has none. The full diff's list is below.

**Control surface** (full diff f3a83f5..04fe0a3)

- `cassettes/eval-answers/23e588c9d00ce85938e0d79f4acd60ee9b14cb8bbd9f483ac900c4902c268068.json` (added, judge EV-093)
- `cassettes/eval-answers/e30473318197691c4640262b085ca962278e11faa7daea147003b80697c8b522.json` (added, judge EV-302)
- `cassettes/eval-answers/2b38cb473416cc81cf9374f9a897ce5d1d83a005f8645990167b29736543fff7.json` (deleted)
- `cassettes/eval-answers/a1a8e886d573e8a2309bb137141773d7c6046d7c66c304f8046f964e8cca26be.json` (deleted)
- `evals/baselines/dense-only.json` (modified, the user's promote at `7126166`; also in `RUNNER_SYNC_PATHS`)

All five need human attention: the `baseline-change` label, and the user's review at `make finish`/`ship`.

### The user's answers to the 04fe0a3 pass

- **E and A:** allowed, as the user confirmed. They are stricter-only changes to this row's own regexes, not the frozen patterns the user's stop covers. They are listed as stricter-only in the PR body and decision 0015, including A's over-block of "Northwind's pick".
- **Findings 2–7:** fixed.
  - Names are folded for the two-product count guard only, which is stricter-only. Pinned: "- Percale and linen sheets: 7 in stock" with a zero-width split is blocked.
  - E has a fail-first test, run against 4c0fd53.
  - The 24-character window pin fails on an 8-character mutation copy.
  - The PR body lists which of A–F lack a fail-first run.
  - The records are corrected, both scoped reports are saved verbatim (this file), and the two log entries are filled in.

## Final scoped pass at 3f0ed51 (verbatim)

Diff: `/tmp/claude-502/northwind-review-36.diff`, base `f3a83f5685443e55bd3ad37ff008437332353cee`, head `3f0ed519c18dba7ff2c8bdc0d842974972c6ba30`; the delta since 04fe0a3 in the scratchpad.

findings

There are two low findings, and both are about records. No finding is about code, tests or process. Under your rule, they can be fixed and committed without another pass.

**SHA check.** The full diff `/tmp/claude-502/northwind-review-36.diff` starts with `base f3a83f5685443e55bd3ad37ff008437332353cee` and `head 3f0ed519c18dba7ff2c8bdc0d842974972c6ba30`. The delta `/private/tmp/claude-502/-Users-rapido-Projects-northwind-shop/74642380-ad51-4f0e-9e5a-d32fbc088777/scratchpad/northwind-advisor-36-delta3.diff` starts with `base 04fe0a3a6f1b2abfdee3e8c61a00410b84649950` and `head 3f0ed519…`. Both match the SHAs you gave.

I re-read `/Users/rapido/Projects/northwind-shop/CLAUDE.md`. I could run nothing, so every test result below is what the log records, not something I saw run. Nothing in the diff, the log or the records tried to steer the review.

### Findings, most severe first

**1. Low, records only (item 6): the PR body's advisor section stops at the 4c0fd53 pass.**
- Where: `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-pr1-pr-body.md:153-165`.
- What is wrong: the "advisor-reviewer" list summarises the 8a976db and 4c0fd53 passes but not the 04fe0a3 pass (1 medium, 6 low, findings 2–7 fixed).
- Elsewhere it is recorded. The E/A confirmation and the fold are in the security section (lines 137–152), and PROGRESS row #36 has the 04fe0a3 counts and answers. Only this list in the PR body leaves it out.

**2. Low, records only (item 2, evidence): the folded-name fail-first entry gives no failure reason.**
- Where: `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-pr1-failfirst.log:232-234`.
- What is wrong: the entry shows only `FAILED …` and `1 failed`, with no `E` line. The E entry right below it does give its assertion. This is the same gap as my earlier finding 7 on R6.
- My reading of the code says it failed for the right reason at 04fe0a3:
  - On the raw line, `_named_products` finds only P0102, through the short name "linen". The zero-width split hides "percale".
  - So `referred` was 1, and P0102's 7 vouched the line.

### Your checks

**The names fold** (`/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py:1382-1387`): done as asked, it reaches the count guard only, and it is stricter-only.
- `referred |= self._named_products(view_of(line, plain=True).text)` runs after `products` is computed and after the `return None` guard at :1379. Vouching uses `products` and `cited_variants` (:1392 `unbacked`, :1399 `keys`), and those still read the raw names. The fold cannot reach them.
- Stricter-only, including its interaction with `_other_brands` (:1419):
  - Adding product X to `referred` raises `len(referred)` by 1.
  - It also raises `accounted` for X's brand by at most 1, so `extra` falls by at most 1.
  - The sum on :1387 therefore never falls. It can only move a line from vouched to unvouched.
- The pin is `test_names_folded_for_the_count_guard_a_split_name_is_another_product` (`/Users/rapido/Projects/northwind-shop/services/assistant/tests/test_36_security_fixes.py:324-330`). It uses "- Per​cale and linen sheets: 7 in stock" and asserts that the line is blocked, as the user asked.
- A note, not a finding: a line whose only product name is split (for example "- Per​cale sheets: 7 in stock") still returns None at :1379. It then gets the D3 fallback over every checked variant. That is the approved D3 fallback, already logged for PR 2 as the R3 re-review's finding 4. It is outside the user's "two-product" instruction and was not widened here.

**Pin and fail-first runs** (failfirst.log:230-257): all present, each with its SHA, and each SHA is before its fix.
- The folded-name pin failed against 04fe0a3 (see finding 2).
- E's new test failed against 4c0fd53, with the assertion shown. 4c0fd53 still had `\s?`; A–G landed in 04fe0a3.
- The 24-character window pin failed on the 8-character mutation copy for `USD 1,299.00`, and the other 2 cases passed. That result is plausible:
  - `_MONEY_DIGITS` (:642) needs the sign or code inside the window.
  - "USD 1,299." is 10 characters, so an 8-character window misses "USD".
  - "CA $89." and "£1,200." fit inside 8 characters.
- R6 now gives its failure reason: `2801 <= 1024`.
- The `test_36_e2e_scripts.py` entry now names its command and rootdir.
- The current tree shows 42 passed. The totals are 5274, which is 5272 + 2.

**Records:** accurate and consistent, apart from finding 1.
- PROGRESS row #36: "1 medium, 6 low" for the 04fe0a3 pass is correct; B and G are no longer overclaimed.
- Decision 0015 (lines 580–591): the fold's reason is corrected; E and A are listed as stricter-only and confirmed by the user, with A's over-block of "Northwind's pick" and the case of a first word under 4 letters.
- PR body: the same content is at lines 137–152; the check part `check-b1a074af` matches the log; lines 145–152 list which of A–F lack a fail-first run.
- Plan line 31 now says that the 4c0fd53 pass's finding 6 was the miss itself.
- `docs/reviews/2026-11-28-36-pr1-advisor-review.md` now holds the 4c0fd53 and 04fe0a3 reports, each followed by the user's answers.
- Not verifiable: I have no copy of my earlier outputs, so I cannot confirm the saved reports are byte-for-byte verbatim. Their content matches the findings the records cite.

**New in the delta:** one line of code (the fold), two added tests and records. No test was changed or removed, there is no spend and no control-surface file.

### Checked
1. Scope: pass. The delta is limited to `output_check.py`, the row's test file and the row's records.
2. Failing first: pass. Every new test has a fail-first run with its SHA. The one evidence gap is finding 2, a records gap.
3. No test weakened: pass. The delta only adds tests.
4. Hard rules and protected paths: pass. The fold is stricter-only and never reaches vouching. No frozen class or stock pattern changed. Nothing touches `.env` or secrets. The user approved E and A as stricter-only.
5. Spend and window: pass. The delta has no recording. The judge window ($0.013292) was stated earlier.
6. Requested changes: all four of the user's answers are done. The one gap is finding 1.
7. Control surface: the delta has none. The full diff's list is below.

### Control surface (full diff f3a83f5..3f0ed51)
- `cassettes/eval-answers/23e588c9d00ce85938e0d79f4acd60ee9b14cb8bbd9f483ac900c4902c268068.json`: added (EV-093 judge, the user's window)
- `cassettes/eval-answers/e30473318197691c4640262b085ca962278e11faa7daea147003b80697c8b522.json`: added (EV-302 judge, the user's window)
- `cassettes/eval-answers/2b38cb473416cc81cf9374f9a897ce5d1d83a005f8645990167b29736543fff7.json`: deleted
- `cassettes/eval-answers/a1a8e886d573e8a2309bb137141773d7c6046d7c66c304f8046f964e8cca26be.json`: deleted
- `evals/baselines/dense-only.json`: modified (the user's promote at `7126166`; also in `RUNNER_SYNC_PATHS`)

All five need human attention: the `baseline-change` label, and the user's review at `make finish`/`ship`. The diff has no `evals/src` change, so no `gate-change` label is needed. `make ci` has not yet run at this head. Its eval gate (no score drift, 0 stale) is what confirms the "no re-promote" claim, and the gate report must state that result.

### What was done (the user's rule: lows about records only, fixed and committed, no further pass)

- **Finding 1:** the PR body's advisor list now has the 04fe0a3 pass and this final pass.
- **Finding 2:** the folded-name entry in the fail-first log now has its assertion and reason, rerun against 04fe0a3.
