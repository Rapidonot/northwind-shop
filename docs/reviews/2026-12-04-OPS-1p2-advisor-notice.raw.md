# advisor-reviewer, raw report: scoped pass on aa46ca2..48750f0 (the demo-notice fix, PR #69)

Base `f0e1290c33fe4ec71511440081a88a76d321a6ed`, head `48750f02cb0be79805797a60cca8af35465608b0`, 2026-12-04.
Verdict: **findings**, all low. Verbatim findings and answers below; the session's fixes are in the failing-first log.

## Findings (most severe first)

1. **Low, item 6 / records (c):** the plan's item 8 still describes the old design. docs/reviews/2026-12-03-OPS-1p2-plan.md:142-144 says the gateway tells the portal through something "present only when the flag is on, so nothing hints at the console when it is off". That is no longer true: the route now always answers 200. Decision 0029 §8 and the PR body were updated, but the plan was not, and nothing in it points to the change. A dated note in the plan that points to 0029 §8 would settle it.

2. **Low, records (c), partly unconfirmed:** the record says all three pins moved with the user's approval. The failing-first log and the PR body both say "three gateway pins moved … (the user's approval)". By the session's own account the user said "the gateway test", singular. On substance the three moves are required and correct: all three asserted the 404 that the user's fix removes, and none weakens anything else. The open question is only the wording: if the user approved the behaviour and one pin, the record should say that three tests carried that pin, not that the user approved three.

3. **Low, hygiene:** a constant is now dead. `UNKNOWN = "/api/no-such-path-anywhere"` at services/gateway/tests/test_ops1p2_live.py:41 is no longer used in that file: its only use was the removed comparison of the notice with the unknown path. Ruff does not flag unused module constants.

4. **Informational, item 2 / evidence (c):** the e2e evidence is described accurately, with two limits. The log does not say which state of the tree the user's run used (if before the I1 asserts, it differs from 48750f0 only in gateway pytest asserts and docs, so Playwright is not affected). GitHub's e2e job also runs `make e2e` in replay (.github/workflows/ci.yml:182); neither the session nor the user ran that, so GitHub CI after the push is the only evidence for it, and the gate report should say so.

## Scoped answers

(a) **Scope.** The increment does what the user asked and nothing more. The off answer is 200 `{"notice": null}` with `Cache-Control: no-store`, the same in every off state. No file under `apps/portal/e2e/` appears in either diff, so shop.e2e.ts and its console check are untouched. `loadDemoNotice()` already maps a null or non-string notice to no notice.

(b) **The moved pins** pin the new behaviour, and nothing else the old tests proved was dropped: status 200, the exact body and `no-store`; nothing kept on a chat turn; a refused store directory not created, stream 409, traces unavailable; with all 7 off flag values the staff routes still 404 and nothing reaches the store. The only assertion removed is the notice route's 404-equals-unknown-path, the behaviour the user changed on purpose. The staff routes are still pinned as identical to an unknown path in test_ops1_flag.py, test_ops1_tw_gate.py, test_ops1p2_tw_stream.py and test_ops1_security_fixes.py. No other test pinned a 404 on `/api/demo-notice`. The failing-first count (10 failed, 2 passed, then 12 passed) fits the parametrization.

(c) **Records** accurate apart from findings 1 and 2.

(d) **Control surface:** the increment touches none. The full diff's control-surface files (all from earlier, reviewed commits): CLAUDE.md, Makefile, services/common (trace.py and two tests), services/llm-replay (proxy.py, scripted.py and two tests).

Checked: scope, failing first, no weakened test, hard rules and protected paths for the increment, spend (n/a), requested changes, control surface. No text in the diff or log tried to steer the review.
