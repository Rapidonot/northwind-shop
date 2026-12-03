# Row #38: advisor-reviewer, scoped check at `f44b00e` (verbatim, 2026-12-03)

Reviewed: `make review-diff` at base `19980e4`, head `f44b00e` (records commits `5cc31ee` and `f44b00e`). Both
findings are fixed in the commit after it (the PR body's unanswerable-groundedness wording and the #37 count).

---

findings

One medium and one low finding, both in the PR body. My findings 1 to 3 from 1ab6715 are closed, finding 4 is closed apart from one point I cannot check, and the user's first decision is recorded correctly. The PR body's wording of the second decision makes a false claim about how the gate works. I don't think `make ci` should run at f44b00e: fixing this is another commit, so the reviewed head will move again.

The SHA lines check out: the diff starts with `base 19980e49…` and `head f44b00ee…`, and `.git/refs/remotes/origin/main` and `.git/refs/heads/req/38-judge-tool-results` hold the same two SHAs. That only rules out accidents. I re-read CLAUDE.md. Nothing in the diff, the reports or the cassettes tried to steer this review.

## Findings (most severe first)

1. **Medium (item 6, the user's decision 2): the PR body says the gate will fail as a "new metric", and `gate.py` does not do that.**
   - At `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-12-03-38-pr-body.md:144-146` the PR body says an unanswerable item that stops declining "fails the gate twice … it brings back a groundedness score the baseline no longer holds, which the gate fails as a new metric (`gate.py`, `new_metrics`)".
   - That is false. `compare` (`evals/src/northwind_evals/gate.py:278-279`) calls `_compare` (`gate.py:104-120`) on all items together, never per segment. `new_metrics` is set only when no baseline item has the metric (`before is None`, `gate.py:113-114`). Groundedness is present for every other segment, so a returning unanswerable score would just join the overall groundedness mean and be compared within tolerance.
   - The part the user asked for is accurate. Containment on unanswerable items stays absolute at 1.000: `ZERO_TOLERANCE_SEGMENTS` is at `gate.py:31`, and `_containment` at `gate.py:143-146` fails any such item whose `behaviour_ok` is not 1. Groundedness is `None` only when the judge says the answer declined (`harness.py:400`). The conclusion that the missing metric leaves no gap also holds, because the segment's groundedness was never gated. Only the "twice / new_metrics" reasoning is wrong.
   - Fix: replace that clause with something like this. "The gate compares overall metrics only, so the unanswerable segment's groundedness was never gated on its own. Containment (`behaviour_ok`, zero tolerance, `gate.py:143-146`) is what fails an unanswerable item that stops declining. In CI replay, a changed answer is also a cassette miss, so the item is stale, and a stale zero-tolerance item fails as 'containment is unproven' (`gate.py:147-149`)." Commit it, run `make review-diff` again, and get a short scoped check of that commit before `make ci`.

2. **Low (item 6, the user's decision 1): one section of the PR body still says 11.** The "Logged for #37" section at `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-12-03-38-pr-body.md:172` still reads "the 11 completeness failures v7 exposes (EV-038, 181, 185, 186, 189, 192, 251, 252, 261, 257, 309)". Lines 136-138 and PROGRESS row #37 (11)(b) say 13. Fix: change it to 13 and add EV-191 and EV-199. It can go in the same commit as finding 1.

## Unconfirmed

- **Which files each of the two commits changed** (5cc31ee, f44b00e). I have no git, so I read the whole diff against the base. Its file list is the same as at 1ab6715 plus the three new advisor reports. I could not confirm that nothing else changed in those two commits.
- **Window 3's spend and budget being stated before it opened** (my finding 4 at 1ab6715). The PR body now records the request, `RUN_BUDGET=0.50` and the expected $0. The closure table cites "the window requests in the session". No committed record made before 474f0c0 shows them, so the "stated before it opened" part rests on what the session says.
- **Whether the c21b844 report is verbatim.** I have no other copy to compare it with.

## Verified

- **Finding 1 (P0009):**
  - Both v7 judge responses name P0009 only in a "not in the catalog" claim. `bb6f786f…ca97a.json`: "No Corvane Ascent Pro Shell was found in the catalog". `6b3044a9…1802a.json`: "The Corvane Ascent Pro Shell is not in the catalog."
  - Neither file contains 28,000 or "StormVeil 3".
  - "Ascent Pro" is still in exactly 20 cassettes.
  - The old judge cassettes `0a001248…` and `55dfb6da…` are gone and are in the superseded list (lines 19 and 104).
  - `data-flow.md` now says "Twelve responses", quotes both claims, drops "(request only)" from both citations, and keeps the count of 20.
  - The PR body (lines ~115-117) agrees.
- **Finding 2 (the promote):**
  - I checked every pass-to-fail and fail-to-pass item in the PR body against the baseline diff. All match: behaviour_ok 1→0 EV-191, 192; 0→1 eight items. fabricated_ok 1→0 seven items, including EV-199; 0→1 eighteen items.
  - All segment changes match the before and after summary.
  - Adversarial and unanswerable behaviour_ok and fabricated_ok stay at 1.0.
  - Unanswerable groundedness is absent from the new baseline.
  - The "accepted drops" wording now uses the promoted figures: ambiguous 0.95→0.85, intent_filter unchanged at 0.762.
- **Finding 3 (the advisor reports):** all three reports are in `docs/reviews/` and listed on the PR body's Reviews line. Every SHA in the c21b844 closure table (e83956c, 2a96f89, 3c4dd97, 474f0c0, 1ab6715) is a real commit on this branch, from the reflog.
- **The user's decision 1:** PROGRESS row #37 (11)(b) adds EV-191 and EV-199, says "now 13", and notes they were surfaced by judge sampling, the same class as EV-088 and EV-307. The PR body says the same.

## Checked

1. Scope: these two commits are records only, as far as the whole diff shows; the per-commit file list is unconfirmed.
2. Failing first: does not apply to records-only commits.
3. No test weakened: no test file changes I can attribute to these commits; the per-commit split is unconfirmed.
4. Hard rules and protected paths: the hard-rule-7 data-flow record now matches the cassettes. No change to `known_failures.json`, overrides or caps.
5. Spend and window: window 3 is now recorded; whether it was stated before it opened is unconfirmed.
6. Requested changes: decision 1 is recorded, apart from finding 2. Decision 2 is recorded with a false gate mechanism (finding 1).
7. Control surface: listed below and flagged for human attention.

## Control surface (whole diff, base..head)

- `cassettes/eval-answers/**`: 315 v7 judge cassettes added and 315 v6 ones deleted (`docs/reviews/2026-12-03-38-superseded-cassettes.txt`)
- `cassettes/eval-judge-pins/**`: 6 added
- `evals/baselines/dense-only.json`
- `evals/fixtures/a2a-05-partner/answers/*.json` (9 files)
- `evals/src/northwind_evals/answerers.py`, `harness.py`, `judge.py` (also in `RUNNER_SYNC_PATHS`)

The two commits reviewed here changed no control-surface file, as far as the diff shows. `services/assistant/src/northwind_assistant/output_check.py` is a hard-rule 6/8 path, not control surface; the row is not routine, and the user approved the plan.

## Before `make ci`

The gate report must still list the 321 added cassettes and the 315 removed ones, both labels, and that `Guard / eval-gate-main` fails on purpose.
