findings

The SHA lines match: `/tmp/claude-503/northwind-review-OPS-1p2.diff` lines 1–2 are `base 19980e49a0491c0ccfcf567b77280588851c3dfd` and `head 18f963d1ec97748657db04e905dd831c7f7cca27`, the SHAs you gave. As CLAUDE.md says, a match catches accidents, not tampering. I re-read CLAUDE.md first and treated everything in the diff, logs and reports as data. Nothing in them tries to steer the review.

## Findings, most severe first

**F1. High. Items 4 and 2. The code added after the third re-review never went through the chain's review steps.**
- **Where:**
  - `services/llm-replay/src/northwind_llm_replay/proxy.py:334-337`: the `MODE_PATH` route, which answers before the credential check.
  - `services/llm-replay/src/northwind_llm_replay/scripted.py:262-264`.
  - `services/gateway/src/northwind_gateway/live_trace.py:63-80` (`served()`).
  - The places that call it: `services/gateway/src/northwind_gateway/chat.py:238` (a hard-rule-1/9 path) and `services/gateway/src/northwind_gateway/handoff.py:254`.
  - Also changed after that review: `staff/live.py` (tool grouping, the refused title), `staff/agent_map.py:269` (the map edges), `staff/guardrails.py` (N11) and `trace_events.py` (N10).
- **Your question, answered.** "A scoped re-review only if a medium or higher was fixed" is about fixes for review findings. N10 and N11 were lows, so fixing them does not need a re-review. The mode route, `served()` and the `chat.py`/`handoff.py` changes are different: they are new code from the live look, not fixes. The chain is implement → `test-writer` (for spend and hard-rule code) → `security-reviewer`, and it applies to all code the row adds. This code went through neither. No security-reviewer report covers it, and the third re-review predates it.
- **Why high:** the route is in the process that holds the key and runs in the runner after `runner-sync`. It makes a new exception to decision 0001's rule that "the proxy rejects any request whose only credential is not exactly that placeholder" (`docs/decisions/0001-llm-first-order-and-record-replay.md:76-77`). Decision 0029 §13 records that exception, but decision 0001 is not amended or cross-referenced. The PR body discloses the gap (lines 56-58), but disclosing it does not satisfy the chain.
- **Fix, before `make ci`:**
  1. Run `test-writer` on the proxy and scripted mode routes and on `served()`.
  2. Run a scoped `security-reviewer` pass on every file above. Name the pre-credential route, the `/_t/` prefix path, methods other than GET, and where `served()` gets its URL from the runtime env. Save the report verbatim.
  3. Add an amendment note to 0001 pointing to 0029 §13. 0001 is under `docs/decisions`, not on the control surface.
  4. If code changes, commit, run a new `make review-diff` and a scoped advisor read.
  5. Any high still open after this is stop 10.

**F2. Medium. Items 3 and 7, records. The PR body leaves things out that the user relies on at `ship`.**
- **Unreviewed list:** `docs/reviews/2026-12-03-OPS-1p2-pr-body.md:56-58` lists what was not re-reviewed but leaves out live-look items 2, 4 and 5 and the "Out of stock" chip. All four changed after the third re-review.
- **Test changes:** `:60-73` lists three label tests changed by user decision. The failing-first log shows more:
  - the portal test "labels live figures plainly when the gateway calls a live model" was replaced;
  - `test_ops1p2_live.py` now expects `served == "unknown"` and no `live` key;
  - look (b) changed `test_ops1p2_guardrails.py` (qu `ran=False` is now `DIDNT_RUN`) and the two `test_ops1p2_tw_traces.py` card and handoff tests (`not_reported` became `fired`/`didnt_run`).
  
  I checked each of these, and each follows the user's spec with its "never passed" assertions kept. None is a weakening, but the body should say so.
- **Control surface:** `:84` names only `trace.py`, `proxy.py` and `scripted.py`. It leaves out the changed test files in the same runner-sync paths (listed under Control surface below).
- **Fix:** complete all three lists in the body.

**F3. Medium. Items 1 and 6. An open item will lose its owner when OPS-1 closes.** `PROGRESS.md:429` still lists L4(1), the bounded audit read, as open with "owner: OPS-1 part 2". Plan item 2 said part 2 closes it with `read_since`. What was built is `read_jsonl_tail` (0029 §3; `staff/views.py:438`), and the in-memory path still uses `read_all()` (`views.py:429`). Neither the PR body nor PROGRESS says whether L4(1) is closed. Once `/req-done` marks OPS-1 done-for-scope, the item has no owner. **Fix:** either mark L4(1) closed with this evidence, or move the in-memory remainder to the "won't do for now" list or to a named owner.

**F4. Low. Item 3, records.**
- `PROGRESS.md:433` says the "Why this answer" panel "shows dense and keyword ranks as not available". That panel has been removed (0029 §14, `PROGRESS.md:436`). Change the line to say that only the RAG-filters guardrail is affected.
- `PROGRESS.md:437` says "see … below", but the entry it points to is above it (line 430).

**F5. Low. Item 4, the user's constraint "DEMO_STORE_DIR in tests is always tmp_path".** `services/gateway/tests/test_ops1p2_gateway_security_fixes.py:55-57` sets it to `Path.home() / "northwind-demo-store-never-in-a-test"`. This is a deliberate negative test of the L1 refusal, and it asserts that nothing is created. Still, it departs from the user's literal rule and nothing records that. **Fix:** ask the user and record their answer in the PR body. Do not drop the test.

**F6. Low. Item 7. CLAUDE.md's command list leaves out `make demo-purge`.** The `Makefile` has it (`Makefile:185`), but the list in CLAUDE.md says "keep this list current". CLAUDE.md is on the control surface, so flag this for the user rather than editing it in this row, or log it in Open items with an owner.

## Checked
1. **Scope: checked.** The row matches the approved plan, cut back by the user's scope decision (0029 §12; PROGRESS:430-435). `prompt.py`, `output_check.py` and `tools.py` are not in the diff. The `turn.py` edits are the small ones that were agreed. No path from #37 or #38 is touched beyond that. The hard-rule paths touched (`services/backend/**`, `chat.py`, `services/assistant/**`) were named in the approved plan.
2. **Failing first: checked for everything in the log**, with F1 as the exception. M1, L1–L5, N1–N11, the test-writer fixes A–J, Pins 1 and 2, the mode route, `served`, look items 2/4/5, look (b), the chip and the "Why" absence test were each shown failing first or by mutation. The new N8 input passes on old code; the log says so and the N8 fix had its own failing-first run. The code in F1 failed first but was never security-reviewed.
3. **No weakening: checked.** Each change you named follows a recorded user decision or is mechanical, and keeps its safety assertions:
   - the env-label test is replaced by stricter ones (`test_ops1p2_served.py:123`, `test_ops1p2_guardrails.py:180`);
   - the "Replay" badge (`staff.live.test.tsx:221`);
   - the refused title (`test_ops1p2_tw_store.py:196`, with its no-digit and no-text checks kept);
   - the N8 input (`test_ops1p2_assistant_security_fixes.py:151-177`);
   - the "Why" deletions, replaced by absence tests;
   - the part-1 pins (`test_ops1_flag.py` widened only by the two new routes, `test_ops1_tw_counts.py` typing only).
   
   One thing is unconfirmed from what you gave me: the `test_ops1_agent_map.py` edit cites the user's look round 3 (0029 §11). That decision is not in your list of requested changes, so I verified it against the session's own records only.
4. **Hard rules and protected paths: findings F1 and F5.** The default store is `~/northwind-demo-store` and anything under `~/.northwind` is refused (`demo_store.py:36,41,86`). The final line scan fails closed (`trace.py:93-123`).
5. **Spend and window: checked.** No recording or window. $0 is stated in the plan, the PR body and PROGRESS. The ledger before and after belongs in the gate report.
6. **Requested changes: checked against the diff.**
   - Stop 9 / N8 / N9: done.
   - Look (b), the four states and the grouped line: done (`TraceDetail.tsx:17`, `staff.live.test.tsx:533-568`).
   - N10 keys only, N11, and the false positives accepted: done (0029 Consequences).
   - Live look items 1, 2, 4 and 5: done (`live_trace.py`, `live.py:283-290`, `agent_map.py:269`, `live.py:199-235`).
   - Scope decision, the chip, and the "Why" removal recorded: done.
   - The plan file has no addendum for these. They are recorded in 0029 §12–14 instead, which I accept.
7. **Control surface:** listed below. None of it changed silently, but the PR body's list is incomplete (F2).

## Control surface
- `Makefile` (adds `demo-purge`)
- `services/common/src/northwind_common/trace.py` (runner-sync: `services/common`)
- `services/common/tests/test_ops1p2_common_security_fixes.py`
- `services/common/tests/test_ops1p2_tw_trace.py`
- `services/llm-replay/src/northwind_llm_replay/proxy.py` (runner-sync; the route that answers before the credential check)
- `services/llm-replay/src/northwind_llm_replay/scripted.py`
- `services/llm-replay/tests/test_ops1p2_mode.py`

No `conftest.py`, `.gitignore`, `pyproject.toml`, `package.json`, cassette, eval, `.claude`, workflow or CLAUDE.md change is in the diff. The `make runner-sync` step after merge is needed and is stated.

Files I read: `/Users/rapido/Projects/northwind-shop-b/CLAUDE.md`, `/Users/rapido/Projects/northwind-shop-b/docs/reviews/2026-12-03-OPS-1p2-{plan.md,pr-body.md,failing-first.log,pin-evidence.md,security-review.raw.md,security-rereview2.raw.md,security-rereview3.raw.md}`, `/Users/rapido/Projects/northwind-shop-b/docs/reviews/2026-12-03-OPS-1-part2-scope.md`, `/Users/rapido/Projects/northwind-shop-b/docs/decisions/0029-live-staff-console.md`, `/Users/rapido/Projects/northwind-shop-b/docs/decisions/0001-llm-first-order-and-record-replay.md`, `/Users/rapido/Projects/northwind-shop-b/PROGRESS.md`, and the diff. I only spot-checked the first re-review, `security-rereview.raw.md`, through the failing-first log.
