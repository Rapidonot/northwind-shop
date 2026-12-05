findings

Row #37 process review. Diff `/tmp/claude-503/northwind-review-37.diff`.

**SHA lines match.**
- Line 1 is `base f0e1290c33fe4ec71511440081a88a76d321a6ed` and line 2 is `head ced87f043273c128bab25db6cda106ea996b792b`. Both match the SHAs you gave.
- They also match `.git/refs/heads/req/37-answer-quality` and `.git/refs/remotes/origin/main`.
- The session can write those refs, so the match catches accidents only.
- Nothing in the diff, the logs or the reports tried to steer this review.

## Findings (most severe first)

**1. High (items 1 and 2): the plan's recorded behaviour pins were dropped without a word.**
- Where: `docs/reviews/2026-12-03-37-plan.md:510-512` in the diff (plan "Tests"). The plan says: "Behaviour pins, recorded in `assistant-followups`: EV-034, EV-179, EV-312 and EV-194 asked live give the right answer; a list answer cites its matches."
- The diff has no such test. The only `llm_suite` marker it adds is `eval-judge-pins` (`test_37_card_pin.py`).
- None of the records mention the drop: not the failing-first log, not the PR body, and not the batch list (`docs/reviews/2026-12-03-37-batch-list.md`), so the batch would not record them.
- `services/assistant/tests/test_37_prompt.py:3-5` says what the model does is covered by "the recorded pins' (`assistant-followups`)". Those pins do not exist.
- `test_38_b_pins.py` is no substitute: it pins the old (B) answers.
- As things stand, the row's main behaviour (care guide, name search, budget, region, list citations) has only the live look as evidence, and no automated test.
- Fix, before the batch: write the pins and add `assistant-followups` (their calls) to the batch list and the spend estimate. Or put the drop to the user as a scope question (stop 7). Either way, correct the `test_37_prompt.py` docstring.

**2. Low (records): the PR body leaves out the `turn.py` edit.**
- Where: `services/assistant/src/northwind_assistant/turn.py:223` (`PRODUCT_TOOL` in `_LIVE_TOOLS`, for L13).
- The plan says "This plan plans no `turn.py` edit", and Window B's dashboard PR edits `turn.py`.
- The failing-first log records the one-line edit. The PR body does not.
- Fix: name the edit and the possible conflict with Window B in the PR body.

**3. Low (triage under CLAUDE.md): two Open items have no named owning row.** CLAUDE.md requires a named owning row for a low logged elsewhere.
- `PROGRESS.md` Open items, N2-siblings: "owner: the next output-check row (the user names it)".
- The footnote-order item: "the next portal chat row (the user names it)".
- Also, N2-siblings sits in `output_check.py`, one of the row's own files. Logging it instead of fixing it holds only because the finding is unconfirmed. Say so.
- Fix: name existing rows, or ask the user to name them before `/req-done`.

**4. Low (records, PR body accuracy): the "Residuals in the check" list is incomplete.** Missing:
- A review count at the very end of an answer with no punctuation after it. The log records this at failing-first lines 155-156 in the diff.
- F3's narrowing of the line-start form. A line opening "120 reviews, …" or "120 reviews: …" now appears to pass, since no other pattern reads it. The plan asked for the line-start form ("120 reviews").
- Row #37 item (4), EV-202's answer opening with "It". It is neither shown as fixed nor listed as left.
- The plan says R9-1's scope residual is "logged in PROGRESS". It is not there yet (fine if `/req-done` writes it), but the PR body should say where it will go.

**5. Low (plan against the diff): parts of D1 were not updated, and the PR body does not say so.**
- The plan says the readers of the ID (integrity, the gate, `skip_if_stale`) are "updated together, each with a test".
- `integrity.py` is unchanged on purpose. The reason is sound: widening it to the tools part would loosen a check. It is recorded only in the log.
- No test pins that `_prompt_part` (`evals/src/northwind_evals/integrity.py:200`) reads the new six-part ID.
- The plan's "a caller with no region is unchanged" test was also removed. The log gives the reason, the PR body does not.
- Fix: add an integrity reader test for the new format, and add both deviations to the PR body.

**6. Low (records): two docstrings are out of date.**
- `answerers.search_cards_of` says the card's "text is the product's name alone".
- `tools._search_cards` says "product ID and name only".
- Both are wrong since the brand and department line (L2, the user's decision).

**7. Low (item 5): the batch's spend statement is out of date.**
- The plan's batch estimate ($10–12, `RUN_BUDGET=18`) uses the ledger before the dev-scratch window ($55.77), and its suite list leaves out `eval-judge-pins`.
- The dev-scratch window's actual spend is not in any record.
- Fix: before asking for the batch window, restate the estimate with the current `make llm-spend` total and every suite. That includes `eval-judge-pins`, and `assistant-followups` if finding 1 adds pins.

**8. Low (item 2): weak failing-first evidence for the eval side of C3.**
- `test_37_cards_eval.py` was written after the code. Its "before" was a collection error (the functions did not exist), not a behaviour failure.

**9. Low (records): L-a is recorded as "accepted by the user".**
- The user's recorded words accept always-append and a duplicate disclosure. They do not mention L-a (an earlier denial left beside the disclosure).
- Fix: confirm with the user, or reword it as following from the stop-9 decision.

## Checked

1. **Scope.** Every requested change has code:
   - the four priorities;
   - approval additions 1 and 2;
   - D5 "same sentence";
   - L11, L12 and L13 (L11's exact sentence is pinned), and the brand line;
   - the stop-9 decisions: always append, L2 kept, footnotes logged.

   The only silent drop is finding 1. L13 brings in the `turn.py` edit and the `get_product` cards, both inside the user's ask. Nothing touches the other window's paths except that one line (finding 2).
2. **Failing first.** Logged for:
   - search (14 failed), cards (11), D1 (6) and the F6 gate change;
   - pattern 7 (the strict xfail flipped);
   - item 7 (6), the review forms (200), the prompt (10, then 2), R9-1 (KEPT before) and the look fixes (14);
   - every security fix: L1, L3, M1, M1-open, M1-rest, N2 and N2-rest.

   Exceptions: finding 8, and the recorded pins, which do not exist (finding 1).
3. **No test weakened after a failure.** Each existing test that changed has a reason in the log and in the diff:
   - re-pins with revert proof: `test_18_step0_stock`, `test_sa01_portal_tools`, `test_tool_surface`;
   - the ID format: `test_rag08b_adapter`;
   - `FullSearch` records and same-sentence citations, with wrong-count, no-search and `text`-filter drops kept (`test_m1_a_search_with_a_text_filter_backs_no_claim` still asserts `full_searches == set()`);
   - the disclosure pins reversed by the user's addition 2 and stop 9;
   - the strict xfail marker removed only after it XPASSed;
   - F5's test data (letters for digits), with the cap still tested.
4. **Hard rules and protected paths.** Nothing touches cassettes, baselines, `known_failures.json`, `.env*` or caps. Security triage:
   - M1 went to stop 9 and the user decided.
   - L1, L3, N1, N2 and N2-rest are fixed.
   - L2 went to the user.
   - L4 is logged to #29, and L-b to the A2A-05 row.
   - Owner gaps are in finding 3.
5. **Spend and window.** Stated for dev-scratch ($1–3, `RUN_BUDGET=5`) and the batch. Finding 7 covers what is out of date. No recording is in the diff.
6. **Requested changes.** Every one is in the plan, its addenda or the log, apart from finding 1's dropped pins. The prompt line for addition 1 matches the user's wording in substance.
7. **Control surface.** Changed: `evals/src` (below). Waiting: the batch cassettes and the promote's baseline. The PR body names the `gate-change` and `baseline-change` labels. The gate report must still say that a green result then means the PR's own gate passed, not that the gate is intact (decision 0009).

## Control surface

Changed in this diff (both also fall under `RUNNER_SYNC_PATHS` through `evals/src`):
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/answerers.py`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/gate.py`

Expected later in this row, not in the diff yet:
- `cassettes/**` added by the batch: every assistant suite, `a2a-05-partner`, `eval-answers`, `eval-judge-pins`, and `assistant-followups` if finding 1 is fixed.
- `evals/baselines/**`, at the user's re-promote.

Nothing else on the control surface changed: no `.github/workflows`, `.claude`, `CLAUDE.md`, `Makefile`, `tools/*`, `conftest.py`, `.gitignore`, `pyproject.toml`, `package.json`, `evals/fixtures`, `data/enrichment`, `data/embeddings`, `evals/adversarial` or `evals/contexts`.
