# Row #36 PR 2: advisor-reviewer at head e60dc9a (2026-12-02), and the triage

Diff: `make review-diff REVIEW_DIFF=$TMPDIR/northwind-review-36.diff`, base `1e9b409…`, head `e60dc9a…` (the SHA
lines matched). Verdict: **findings**. The reviewer counted 1,822 cassette files, each added or deleted, none
modified, and read every non-cassette hunk of this session.

| # | Severity | Finding | Triage |
|---|---|---|---|
| 1 | High | This PR's own new items EV-309..315 fail in the promoted baseline (behaviour_ok 0 on 309, 311, 312, 314, 315; fabricated_ok 0 on 311, 314, 315); the PR body and the accepted reason did not say so; overall fabricated_ok 0.990 -> 0.914 unmentioned. | Classified ($0, `2026-12-02-36-pr2-drop-classification.md`): six (A), **EV-312 (B)**. Put to the user before `make ci` (stop 10). PR body: "The new items". |
| 2 | Medium | EV-198's fix and decisions 1 and 2 (`payload_hits` region, the judge's `_ADD_OFFER`) had no security review. | A scoped security review of the three (pending at this writing). |
| 3 | Medium | The PR body's control-surface list missed `evals/src` files, EV-029's line; "What changes" did not describe the `evals/src` changes; the a2a fixtures were tagged W8. | Fixed in the PR body. |
| 4 | Medium | Batch window 5 had no fail-first log entry; windows 6 and 7's estimates were stated only in chat. | Log section 49 (window 5: plan, the reopening, +$4.535033, counts; windows 6 and 7's stated estimates). |
| 5 | Medium | M1 (b)'s red is a replay probe, not the new pins run on the code before. | Not re-run (no snapshot of the pre-M1 code); stated in the PR body. |
| 6 | Medium | The PR body said no security finding is open; I1 of re-reviews 8 and 9 read as one. | Fixed: R9-1 named open; the two I1s told apart. |
| 7 | Low | Two spend figures off by $0.000001 against the log. | Fixed to the log's before/after figures. |
| 8 | Low | Stale PROGRESS text (a2a STALE, EV-067 pending, the borderline list, sections 1-30, window names, EV-257 "proposed"). | Fixed. |
| 9 | Low | PR body: log "sections 1-31"; PR (a) not named row #38. | Fixed. |
| 10 | Low | The partner no-disclosure note and pq-01's uncited sentence not carried forward. | Row #37 (7) and the PR body. |
| 11 | Low | Decision 0015 not updated for the 2026-12-02 rules. | A 2026-12-02 note added. |
| 12 | Low | `test_rag12_eval_300.py`: "EV-309 to EV-313"; the byte-identical test's name. | Comment fixed; a docstring explains the kept name. |

The reviewer's list for the gate report: R9-1 (row #37); the strict xfail (row #37); `gate-change` (green means this
PR's own gate passed, decision 0009); `baseline-change` and the ACCEPT_REGRESSION record; the hard-rule-5 citation gap
(row #38); finding 1; the scroll e2e test until the user's `make e2e-scripted`; the user's `make e2e-scripted` and
`make e2e` at the reviewed head; the window B question before `make ci`; eval-answers-r2, -r3 and eval-judge-repeat
stale; the control-surface list.
