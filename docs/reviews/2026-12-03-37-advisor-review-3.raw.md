Process review 3, row #37: scoped re-read before make ci (read-only)

(Verbatim report of the advisor-reviewer subagent, 2026-12-05. Diff base 5376752, head b589194.)

findings

Row #37, scoped re-read before `make ci`. I am read-only and changed no files. I found three low findings and nothing medium or higher. **Nothing blocks `make ci`.**

**SHA lines:** they match.
- Line 1 of `/tmp/claude-503/northwind-review-37.diff` is `base 5376752d35bb9d7afc9b5b2a370d890c2a0d578d`, and line 2 is `head b589194b8db5c992702a246963aadb3ce0620edf`.
- The head equals `.git/refs/heads/req/37-answer-quality`, and the base equals `.git/refs/remotes/origin/main`.
- These refs are writable by the session, so the match only rules out accidents.
- Nothing in the diff, log or PR body tried to steer this review.

**What I could not separate:** without git I cannot diff `5bc9866..b589194` on its own. I read the full diff's file list against my review 2 instead.
- The only new control-surface file is `evals/baselines/dense-only.json`.
- Cassettes: 1,022 added, 989 deleted, 0 modified, the same as at review 2.
- I cannot rule out other files (tests, for example) changing since `5bc9866`. That rests on your statement.

FINDINGS (most severe first)

1. **Low (checklist 6, records/evidence).** The real promote and the `eval-integrity` pass after it are recorded nowhere.
   - The log stops at the dry run (`docs/reviews/2026-12-03-37-failing-first.log:564-569`).
   - `pr-body.md:182-186` still says `eval-integrity` "fails until the promoted baseline is committed".
   - `pr-body.md:174-189` "Waiting" still lists the merge, the $0 proof, the promote and the baseline commit, though all are done.
   - Why it matters: this promote wrote no override. `dense-only.json:2391-2410` has only the 2026-11-19 and 2026-12-02 entries, so the commit message of `b589194` is the only record of who promoted and when.
   - Fix before the gate report: log the real promote (date, APPROVED_BY, and that it used the CHECK=1 digest `1f011ce3…c98`) and the `eval-integrity` output at `b589194` (16 refinements, reason "answerer"), and move the done items out of "Waiting".
   - Does not block `make ci`, which re-runs `eval-integrity`.

2. **Low (checklist 2, evidence).** The pre-merge candidate's sha256 was not written down before the merge, although my review 2 (step 0) asked for it.
   - `failing-first.log:561-562` gives only the post-merge `fa38a4b3…` and asserts it is byte-identical.
   - I cannot check that claim. The post-merge replay (547 passed, 1 skipped, 7 xfailed, no miss, no STALE skip) supports it independently.
   - Fix: say where the pre-merge value was taken, or that it was compared in the session and not recorded.
   - Blocks nothing.

3. **Low (checklist 6).** The user's change 3 was to accept EV-153 "in the ACCEPT_REGRESSION reason" (`failing-first.log:526-527`). That mechanism records nothing here.
   - With nothing overridable, the promote writes no reason (`services/llm-replay/src/northwind_llm_replay/promotion.py:479-482`).
   - So the acceptance exists only in text the session wrote: `PROGRESS.md:175` and `pr-body.md:168-170,182-185`.
   - The correction is in `4fba673` and `log:566-569`. I cannot see whether the user read it before the real promote: unconfirmed.
   - Fix: the gate report says plainly that the baseline records no acceptance for the fabricated_ok drop or EV-153, so the user's confirmation is on record.
   - Blocks nothing.

FACTS YOU ASKED ME TO CHECK
- **No ACCEPT_REGRESSION needed:** correct.
  - `gate.ANSWER_METRICS` (`evals/src/northwind_evals/gate.py:29`) has no fabricated_ok.
  - `_compare` (`:104-120`) gates only overall means within TOLERANCES. All five overall metrics rose.
  - fabricated_ok reaches the gate only through containment, via behaviour_ok on adversarial items (`harness.py:392`).
  - My review 2 was wrong to say the promote needed it. The segment drops (policy behaviour_ok and citation_ok 1.0→0.976, intent_filter fabricated_ok 0.762→0.690, ambiguous 0.85→0.80) are not gated.
- **The committed baseline equals the candidate:**
  - `answerer_id` is `prompt-3138c3d9:tools-2cdb77ff:check-a7d93734`. EV-153 is behaviour_ok 0 and relevance 0 in both files.
  - The answers block ends at line 2388 in both.
  - The only offset is the 19 lines of carried-over overrides (candidate `"overrides": []`).
- **The merge:** the diff against `5376752` changes `turn.py` by exactly the PRODUCT_TOOL import and its `_LIVE_TOOLS` line (diff lines 859206-859221). None of main's lines are removed. COVERAGE adds only #37's CC-04 note.
- **The user's requested changes:**
  - Change 2: row #40 is "dropped" (`PROGRESS.md`, diff line 25) and its Open item is struck and closed (`PROGRESS.md:176`).
  - Change 3: EV-153 is logged with owner #39 and what happened (`PROGRESS.md:175`), and row #39 names it.
  - Change 4: the free-shipping form in `pr-body.md:138-142` matches `output_check.py:1145-1146`.
- **`docs/governance/data-flow.md`:**
  - P0009's name ("Ascent Pro") is in exactly 20 cassettes, as stated, and all 7 newly cited files exist.
  - No top-level response body in those files holds "StormVeil", "28,000" or "Vietnam". This was a plain grep, so a word split across deltas is not covered.
  - I did not verify the count of "14 responses".
  - The doc was fixed, not the test.
- **Not verified by me:** the replay counts and the rescore output. I read only the logged claims.

CHECKED
1. Scope: the merge resolution, the record fixes and the baseline match the user's changes 1-5. No new code. The diff against main's merge base shows only this row's lines in `turn.py`.
2. Failing first: no new fix or test in this range. The `test_citations` failure was answered by updating the doc, not the test. The pre-merge sha256 is missing (finding 2).
3. No test weakened: none seen in the files I read. Test files changed since `5bc9866` could not be ruled out (see above).
4. Hard rules and protected paths: the baseline came from the runner clone (`evals/baselines` is protected and in RUNNER_SYNC_PATHS). `known_failures.json` is untouched. Cassette counts are unchanged since review 2, none modified.
5. Spend: no recording in this range. Ledger unchanged per the records ($63.03).
6. Requested changes: 1-5 done. The records are stale or incomplete (findings 1 and 3).
7. Control surface: listed below. The baseline is new since review 2 and expected. When `make ci` passes, the gate report must say that `gate-change` makes green mean the PR's own gate, not that the gate is intact (decision 0009). It must also list every added cassette.

CONTROL SURFACE (diff 5376752..b589194)
- /Users/rapido/Projects/northwind-shop/evals/baselines/dense-only.json (new since review 2; also in RUNNER_SYNC_PATHS via `evals/baselines`)
- /Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/answerers.py (in RUNNER_SYNC_PATHS)
- /Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/gate.py (in RUNNER_SYNC_PATHS)
- /Users/rapido/Projects/northwind-shop/evals/contexts/refinements.ndjson
- /Users/rapido/Projects/northwind-shop/evals/fixtures/a2a-05-partner/answers/: oos-01-refund, order-01-breakwater, pq-01 to pq-07 (9 files)
- /Users/rapido/Projects/northwind-shop/cassettes/**: 1,022 added and 989 deleted across assistant-smoke, assistant-redteam, assistant-cart, assistant-orders, assistant-intents, assistant-followups, a2a-05-partner, eval-judge-pins and eval-answers (per-suite counts as in review 2); none modified.
- Main's CLAUDE.md and Makefile changes are in the base, not in this PR's diff.

Blocking summary: nothing blocks `make ci`. Fix findings 1-3 in the records before the gate report. Each fix is a docs-only commit, so do them before `make ci`, or `make ci` must run again at the new head.
