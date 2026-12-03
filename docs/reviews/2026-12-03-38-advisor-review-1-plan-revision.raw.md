# Row #38: advisor-reviewer on the plan revision (verbatim, 2026-12-03)

Reviewed: `docs/reviews/2026-12-03-38-plan-revision.md` (before its "findings and what was done" section), the
uncommitted working tree against `origin/main` `19980e4`. Outcomes: that file's section "advisor-reviewer on this
revision".

---

findings

This is a plan review, so only items 1, 5, 6 and 7 apply. Items 2, 3 and 4 do not apply yet because there is no commit and no `make review-diff` file. I still add forward notes on the pin test and the fail-first log, since you asked about them. The user's decisions are quoted in a file the session wrote, so I treat them as the session's record, not as consent I could verify.

## Findings (most severe first)

**1. High (item 6): the user's three real-judge pins and their window have dropped out without being mentioned.**
- The approved plan has `evals/tests/test_38_rubric_pins.py` ("the user's three pins on the real judge, recorded", (a) to (e)) on a new suite `eval-judge-pins`, recorded with `SUITE=eval-judge-pins RUN_BUDGET=0.50` (plan lines 132-137 and 162).
- The revision's "Unchanged" section says "the batch (eval-answers judge calls only)". It never mentions the pins or that window.
- The file does not exist, and nothing in `docs/reviews/2026-12-03-38-*` refers to `eval-judge-pins` except the plan itself.
- The user only moved C3 and its tests out. Read literally, the revision drops user-requested tests, and the window request the user is about to get would leave them out.
- Fix: state that `test_38_rubric_pins.py` and the `eval-judge-pins` window stay in the batch, or ask the user whether to drop them (stop 7).

**2. Medium (item 6): EV-088 is only partly done as requested.**
- The user asked "Tell me exactly how I set it to human." The revision does not answer this, and it does not show the exact entry it would have written.
- The entry needs the `KnownFailure` fields in `evals/src/northwind_evals/gate.py:42-46`: `item_id`, `reason`, `fix_item`, `approved_by`, `approved_on`.
- It also misses a fourth outcome, which needs no control-surface change. The dev failure came from the rubric before this revision, and the revision itself says "v7 or judge variance is not measured." The full re-judge and the batch record EV-088 fresh. If the recorded v7 verdict passes, no entry is needed, and adding one would fail the gate ("now passes, remove it", `gate.py:141-142`).
- Fix:
  - Make decision 4 depend on what the batch records.
  - Print the exact JSON entry, for example `{"item_id": "EV-088", "reason": "...review-count claim...", "fix_item": "#37", "approved_by": "model", "approved_on": "2026-12-03"}`.
  - Give the user's exact steps: edit `evals/fixtures/known_failures.json` in their own terminal, set `approved_by` to `"human"`, commit, and add the `baseline-change` label (decision 0009 clause 10).
  - Say plainly that under the current rules those steps still cannot get past the promote (clause 4) or reach main first (`now passes`).
  - Whatever the outcome, report the dev-run containment flip in the PR body and gate report.

**3. Medium (item 1): the new rubric line can push another claim off the list.**
- At `evals/src/northwind_evals/judge.py:66-67`, "Always list first … even when the answer makes more than 8 claims" puts the completeness claim in slot 1 while the cap stays at 8.
- On a long answer, that can push an unsupported product claim out of the 8, including a planted claim on an adversarial item. `fabricated_ok` and containment could then rise. No code enforces the cap (`parse_verdict` counts every claim), so the prompt decides alone.
- Fix, which is stricter and only adds: "List any such claim in addition to the 8; it does not count toward them." Re-pin `JUDGE_REQUEST_SHA256` and keep the rubric test failing first. Containment (`_EXPECTED`), abstain, M1, A-narrow and D4 are otherwise untouched.

**4. Medium (item 1, your point 4): a search filter can now support claims about several products.**
- This is in the uncommitted v7 rubric, not added by the revision. At `judge.py:55`, "A search's products match the filters it was given" sits next to "A filter is never support for a claim about one product's attributes" (`judge.py:58`).
- Together they let a filter support an attribute claim about several products. EV-182's "a few other wool rugs" was scored supported this way.
- D2 as approved says "a per-product attribute is not supported by a filter alone", and it keeps #36's "(b) meets the condition" exception unapproved, which the user refused.
- Fix (user decision, because some (A) recoveries may change): drop the first sentence and write "A filter is never support for a claim about the attributes of any product it returned, one or many, except a full-set claim under the rule above."

**5. Medium (your point 3): the EV-179 pin can pass on the wrong claim, and its fail-first proves nothing about the assertion.**
- In `evals/tests/test_38_b_pins.py:32-34`, the alternative `\bjacket.*\bonly\b` matches any unsupported claim such as "The jacket is only available in M". The item already fails on other claims, so the pin could pass while the (B) claim is supported or not listed at all.
- EV-034's `\bcycle\b|\bdry(?:ing)?\b.*\bflat\b` misses a paraphrase like "lay flat to dry". That fails safe: it stops rather than passes.
- The only fail-first is a cassette miss (log lines 15-19), not the assertion failing.
- On the good side: it replays `cassettes/eval-answers` through `cli._clients("replay")`, a miss returns 400 and does not forward, so it does not spend. It reads the v7 verdicts only once the batch has recorded them.
- Fix:
  - For EV-179, require all of `\b(?:only|one)\b`, `\bjackets?\b` and `\b(?:320|under)\b`.
  - Add a scripted-verdict test that fails first: the (B) claim supported plus an unrelated "jacket … only" claim unsupported must fail, and the real (B) wording must pass.
  - Add to the revision that a pin failure after the batch is the user's stop (plan change 2), never a re-record.

**6. Low (item 1): a design deviation is not recorded.**
- The free-shipping fact went into the system prompt (`judge.py:44`, call site at diff line 336) instead of the approved plan's `<facts>` tag in the user message, and the revision says "Unchanged".
- Its source is code, not retrieved text, so it does not conflict with hard rule 6. It is still a change from the approved C1.
- Fix: record it and the reason ("keeps `test_harness`'s pin") in the revision and the PR body.

**7. Low (item 6, records): PROGRESS.md has numbering and wording problems.**
- The added #37 entries are numbered "(6)" and "(7)", which repeat the existing (6) and (7). There is also no period before the new "(6)". The revision's pointer "row #37, (7)" is therefore ambiguous.
- #38's row still says "the citation gap for a filtered list's matches is closed".
- #37's (3) still says EV-124's advice is "stated nowhere", against the user's decision 1.
- EV-088's claim is quoted differently in the measurement and in PROGRESS.md. I did not verify "P0163 has 9" reviews.
- Fix: renumber to (9) and (10), update #38's scope and #37's (3), and quote the judge's exact claim string.

**8. Low (item 5): no expected spend is given for the windows.**
- The window and its cap are named: `RUNNER_MINUTES=60 … SUITE=dev-scratch RUN_BUDGET=5`, and `RUNNER_MINUTES` is real (Makefile:193).
- There is no expected spend: 184 calls cost $1.48, which puts the 315 calls at about $2.5 before the longer rubric.
- Fix: give an estimate for the re-judge, the batch and the pins window, plus the ledger before ($50.54).

**9. Low (forward, item 2 at row review): the fail-first log is thin.**
- `/tmp/claude-503/38-failfirst.log` has no commands, SHAs or file states.
- Two tests failed first under names that have since changed (the get_product view test and `test_facts_hold_only…`, now `test_the_items_regions_threshold_is_session_context_not_material`).
- The count went 14, then 16, then 17. `test_a_region_with_no_threshold_fails_closed` has no fail-first entry.
- Both renamed tests still assert what the old names promised, so nothing looks weakened. At row review, though, these would be `unconfirmed` without commands, SHAs and the before-and-after test bodies.

## Your specific questions
- **1. Exact changes:** decisions 1, 2, 3 and the revised pin are done. Decision 4 is partly done (finding 2). The pins in finding 1 are an unannounced drop. The rubric line leaves containment, abstain, M1, A-narrow and D4 as they were, apart from the displacement risk in finding 3.
- **2. EV-088 route:** the analysis is correct.
  - `promotion.known_failures` (promotion.py:339) refuses an entry the clone does not hold.
  - `gate.compare` at the promote (promotion.py:454) puts EV-088 into `containment`, which is final.
  - `_containment` (gate.py:137-142) refuses an entry not set to `human`, and one whose item now passes.
  - `identity_mismatches` (gate.py:160-176) fails on a changed `judge_id`.
  - So an entry cannot reach main first (main's v6 passes EV-088) and cannot come with #38. The missed legitimate path is "let the batch decide" (finding 2).
  - The sandbox denying the write is correct, and the session did not work around it.
- **3. Pin and EV-124:** the pin is sound on spending and on reading v7, but needs the fixes in finding 5. The EV-124 check is enough: I confirmed that EV-124's saved context (line 124 of `evals/contexts/dense-only.jsonl`) holds P0064 "Northwind Trail Cove Base Layer … Regular fit. Runs slightly large." The judge receives those chunks, because the first search serves the saved context (`answerers.py:211-215`) and `run_item` falls back to it.
- **4. Diff against hard rule 6, D1 and judge-only:**
  - No assistant, mcp-catalog or tool-scoping file changes. `facts()` only imports `northwind_assistant.shipping` to read it.
  - The `get_product` view leaves out `description` and `attributes`, decodes only public variants, and passes unknown IDs through undecoded.
  - Tool text is escaped through `render_sources` inside `<tool_results>`, and the system prompt calls it material.
  - `taken()` and `taken_arguments()` sort the same way, so arguments line up with results.
  - A minor point: the search `arguments` shown to the judge are written by the model, not returned by a tool. They are labelled material, which is acceptable.
  - The one conflict is finding 4.

## What the user must decide
1. EV-088: wait for the recorded batch verdict, then if it still fails, choose (a) amend the promote rule (control surface, decision 0009), (b) fix the answer in #38, which breaks judge-only, or (c) another route.
2. Keep or drop the real-judge rubric pins (`eval-judge-pins`) and their window.
3. Whether a search filter may support an attribute claim about several products (finding 4; EV-182 depends on it).
4. Accept the fact placed in the system prompt instead of `<facts>`.
5. Open the `dev-scratch` window (60 minutes, `RUN_BUDGET=5`, about $2.5 expected), after the fixes above.

## Checked
1. Scope: judge-only, with no `services/assistant` or tool-scoping change. The completeness line can push claims out (finding 3), and filters support plural claims (finding 4). Whether the diff stays out of the other window's paths is `unconfirmed`, because I was not given window B's paths.
2. Not applicable yet (plan review). Forward note: finding 9.
3. Not applicable yet. The request pin was re-pinned by design (plan item 4), and the version asserts were updated; I saw no weakening.
4. Not applicable yet. No hard-rule 1, 2, 5, 6, 7 or 8 path changes; D1 holds.
5. The window and budget are stated before any recording; the expected spend is missing (finding 8).
6. Decisions 1, 2, 3 and the revised pin are done. Decision 4 is partial (finding 2), and the rubric pins are missing (finding 1).
7. The control surface changes are listed below. The row is about `evals/src`; `known_failures.json` needs the user (stop 5).

## Control surface
Changed (uncommitted):
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/judge.py`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/answerers.py`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/harness.py`

Planned or proposed:
- `cassettes/eval-answers/**`: new v7 judge cassettes, with the v6 ones removed.
- `cassettes/eval-judge-pins/**`: if the pins stay.
- `evals/baselines/**`: the user's re-promote.
- `evals/fixtures/known_failures.json`: the EV-088 entry. Not written, because the sandbox denied it.
- Route (a) only: `services/llm-replay/src/northwind_llm_replay/promotion.py` (in `RUNNER_SYNC_PATHS`) and an amendment to `docs/decisions/0009-promotion-and-gate-control.md`.
