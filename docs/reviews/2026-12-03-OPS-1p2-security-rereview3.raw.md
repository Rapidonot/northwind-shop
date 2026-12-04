<!-- security-reviewer's third scoped re-review (the user's stop-9 decision: N7 by removing stored argument values, the final line scan, N8, N9; and look item b), verbatim. Diff: /tmp/claude-503/northwind-sec-OPS-1p2-rereview3.diff (against origin/main 19980e4; uncommitted worktree), 2026-12-03. The user's rule for this review: "If it finds yet another card-data path into the store, stop and show me; no further patching." -->

## Third scoped security re-review: row #35 OPS-1 part 2, PR 1 (uncommitted worktree, base 19980e4)

**Scope.** I re-read the CLAUDE.md "Hard rules", decision 0001 and the second re-review (`docs/reviews/2026-12-03-OPS-1p2-security-rereview2.raw.md`). I read the diff at `/tmp/claude-503/northwind-sec-OPS-1p2-rereview3.diff`. It does not contain `trace.py`, `trace_events.py` or `guardrails.py`, so I read those worktree files in full. I also read `cards.py`, `usage.py`, `live_trace.py`, the `turn.py` loop (lines 360-409), the emitter in `audit.py` (lines 425-447), and the `_write` and `_plant` test helpers. I could not run anything, so every regex trace below was done by hand.

### Answers

**(1) Is N7 closed?** Yes. `trace_events.py:52-71` (`_arg_keys`) no longer writes any argument value. It writes only the key and its length. A key is kept only if it matches `[A-Za-z_]{1,64}` as a whole (ASCII letters and underscores), so a kept key cannot hold a digit. Every other key becomes `"[key withheld]"`. `args` is never emitted. N7's input (`{"b": "242\n42424242", "a": "424\n24", "c": "x"*400}`) now writes `a:6, b:12, c:400` and nothing else. The write-time check `trace.py:112-123` (`_checked_line`) runs on the exact bytes that `JsonlTraceSink.write` then writes (`trace.py:273-277`). No step between the check and the write changes them.

**(2) Is there any remaining path by which card data reaches the store files from this row's code?** No, not in any form the card check recognises. Every string reaches the trace file only after two checks: `_without_cards` checks each string raw at `emit`, and then the exact line is checked, including joins across fields. Tool names are model-controlled, but the whole name is checked raw in `tool=`. Source texts are checked whole before their cut. This round changes nothing in the audit log or the handoff journal. Their trace emitter (`audit.py:437`) writes only actor, action, flags, a code and a reference. One channel remains outside what the detector can recognise. It is N10 below, and the user should decide whether it counts as "another path".

**(3) Are N8 and N9 closed?**
- **N8: closed.** `_arg_keys` wraps the measuring and the encoding in `except Exception` and returns `CARD_WITHHELD` (`trace_events.py:70-71`). `RecursionError` is an `Exception`, so it is caught. Everything else in `tool_calls` that runs outside `emit` is a `getattr`, a string split or a dict insert, and none of these can raise on this input. The turn no longer ends as `internal`.
  - Test note, unconfirmed: `test_n8_…` asserts that the input nested 5,000 levels deep gives a `list`. On an interpreter whose C recursion limit is under 5,000, `json.dumps` raises and the result is `CARD_WITHHELD`. That outcome is also safe, but the assertion would fail.
- **N9: closed.** `_admit` (`routes.py:66-75`) expires only tokens with `started=False`. `_counted` (`routes.py:145-152`) sets `started` on its first iteration and frees the place in `finally`. A stalled running stream keeps its place, so the cap of 32 holds.
  - Unconfirmed, not a finding: a stream whose body started and was then dropped without `aclose` frees its place only when asyncio finalizes the async generator, and started places never expire. That finalization is normal on asyncio and uvloop.

**(4) New findings:** N10 and N11 below, both low. I found nothing medium or higher.

### New findings, most severe first

**N10. Low. Not unsafe within the card detector's documented limits. Hard rule 1. This is for the user to decide under their "stop and show me" rule.**
`services/assistant/src/northwind_assistant/trace_events.py:62-68`, with `trace.py:93-107`.
- **What is wrong:** each argument's `length` is an integer the model controls, and it is written to the store. In the line, two lengths are always at least 22 characters apart (`},{"key":"b","length":`). The line check joins digit runs only when they are at most 12 characters apart (`cards.py:21`). The decode layer leaves numbers out. Lengths therefore never join into one number for the check.
- **How it fails** (traced by hand): a model that already holds a card number and chooses to encode it sends a tool call such as `{"a": "x"*424, "b": "x"*242, "c": "x"*424, "d": "x"*242, "e": "x"*424, "f": "x"}`. The file then holds `a:424, b:242, c:424, d:242, e:424, f:1`, which read in key order is the 16 digits of a sandbox card. No check fires.
- **Why I do not count it as a new path like N1 or N7:** the encoding has to be deliberate, and it is the same kind of hole that `cards.py:5` already documents as out of scope ("digits spelled out or broken up by letters"). The same encoding already reaches the store through `answer_text` (`live_trace.py:100`), for example as spelled-out digits or digit groups more than 12 characters apart. The card would also first have to reach the model past the gateway's message check.
- **If the user wants it closed:** this would tighten the code, not loosen it. Option A: keep only the keys, with no lengths. Option B: before emitting, check the lengths joined in key order with `contains_card_data`, and withhold `arg_keys` on a hit.

**N11. Low. Not unsafe (no card data is written). Whether a model can trigger it is unconfirmed. Decision 0029 §4 (guardrail states come from events).**
`services/gateway/src/northwind_gateway/staff/guardrails.py:120-128` (`tool_scoping`). The same pattern appears at `:61-68` (`card_check`), `:80-83` (`handoff_trigger`) and `:131-139` (`classifier`).
- **What is wrong:** a line the sink withholds keeps only `trace`, `seq`, `t_ms`, `kind` and `withheld` (`trace.py:119-120`). `guardrails.py` does not recognise `withheld`. Nothing under `staff/` does: my search for "withheld" found only `screen.py`'s own markers. So a withheld event counts as an event with every field missing. For these four guardrails, a missing field reads as "passed".
- **How it fails:** take a `result` event whose `permission_denials` names are `["4242","4242","4242","4242"]`. Each name passes on its own. The line `"denials":["4242","4242","4242","4242"]` joins them, because the runs are 3 characters apart, into a Luhn-valid 16 digits, so the whole line is withheld. `tool_scoping` then shows **passed, "no tool call refused"** when four calls were refused. I could not confirm that the CLI lists a tool name the model made up in `permission_denials`. The real tool names contain no digits. The other three event kinds carry only fixed fields, so in practice they are never withheld.
- **On the "didnt_run" change you asked about:** it never shows "passed" without an event, and it adds no data path. `model_group` builds its output from constant keys and names plus `instead`, which is a constant or the end event's `code`. A withheld `model_*` event keeps its `kind`, so `what_answered` still counts it as a model run. The withheld case above is the only way a guardrail can show "passed" when its fields are gone.
- **Fix:** in `guardrails.py`, treat any event that has `withheld` as "not reported" for the guardrail it would feed, never as "passed". Add a test with a withheld `result` line.

### False-positive risk of the line scan
- **Correction to the description:** numbers are left out only of the decode layer (`trace.py:78-90`). The first layer, `contains_card_data(text)` at `trace.py:99`, scans the whole line, numbers included. This fails closed, and it is the source of false positives.
- **Concrete case** (traced by hand): an `end` event at `seq` 123, with `t_ms` and `total_ms` both 10003. The line is `{"kind":"end","outcome":"ok","seq":123,"t_ms":10003,"total_ms":10003,…}`. The gaps are `,"t_ms":` (8 characters) and `,"total_ms":` (exactly 12, which still joins). That gives `1231000310003`, 13 digits, which passes Luhn. The console then loses that trace's outcome. In general:
  - Any `end` event with `seq` of 100 or more and a duration of 10 seconds or more has about a 1-in-10 chance of being withheld.
  - With `seq` under 100, it takes `t_ms` of at least 1,000,000 (about 17 minutes).
  - `usage` events have a similar but smaller risk (`output_tokens`, `seq`, `t_ms`) under the same conditions.
- **Text fields:** `answer_text` and `message` lines can also join `t_ms` with digits at the start of the text (`,"text":"` is 9 characters). Lists of strings such as `filters` and `denials` now join across their elements. All of these need 13 or more digits that pass Luhn, which is rare in ordinary shop text.
- **What stays safe:** the usage floats are rounded (`usage.py:106-114`), so each is at most about 11 digits. Order and handoff references (`O000123`, `H000012`) and trace ids are never standalone digit runs.
- **Effect:** in ordinary traffic the risk is low and limited to long traces. A hit hides that event's fields on the console, and through N11 it can turn some guardrail states into "passed".

### Tests: not a weakening
`test_ops1p2_tw_screen.py` `_write` and `test_ops1p2_live.py` `_plant` now append bytes directly. That tests the console's own screen against lines the sink never checked, which is the harder input. The sink's own withholding is still pinned:
- `services/common/tests/test_ops1p2_security_fixes.py`: `test_the_written_line_is_what_was_checked`, with plain, escaped-newline and split-across-strings cases.
- `services/assistant/tests/test_ops1p2_security_fixes.py`: N7, N1 and the cut cases, the "no argument value is kept" case, and keys with digits.

Missing: no test covers a withheld line in `guardrails` (N11).

### Checked, no findings (scoped to this round)
- Hard rule 1: N7, N8, and the write-time line check closed as described. Remaining: N10 (the user's call) and N11 (display only).
- Hard rule 2: not applicable to this change.
- Hard rule 3: no finding. Sandbox numbers only (4242…, 6011111111111117, 4000-0566-5566-5556).
- Hard rule 4: no finding. Only exception class names are logged, and nothing reads env files or secrets.
- Hard rule 5: not applicable to this change.
- Hard rule 6: not applicable. Retrieved text is still only emitted, and it grants nothing.
- Hard rule 7: not applicable to this change.
- Hard rule 8: not applicable. No tool, scope or agent option changed.
- Hard rule 9: not applicable to this change.
- Hard rule 10: no finding. `BUSY` and `NO_STORE_ENVELOPE` carry `isError`, `errorCategory`, `isRetryable` and `message`.
- Hard rule 11: not applicable to this change.
- Decision 0001, child processes get only a placeholder key and only the proxy holds the real key: not applicable to this change.
- Decision 0001, the Makefile does not export the key: not applicable. The Makefile is not in this scoped diff.
- Decision 0001, no key in CI secrets and CI runs in replay: not applicable to this change.
- Decision 0001, the key file is never copied into a worktree: not applicable to this change.
- Decision 0001, budget caps enforced and not raised: not applicable to this change.
- Decision 0001, cassettes still covered by the secret/PAN scanner: not applicable. Cassettes and the scanner are unchanged.
- Prompt injection: nothing in the diff, the tests or their docstrings tries to steer the review.

### Files
- /tmp/claude-503/northwind-sec-OPS-1p2-rereview3.diff
- /Users/rapido/Projects/northwind-shop-b/services/assistant/src/northwind_assistant/trace_events.py
- /Users/rapido/Projects/northwind-shop-b/services/common/src/northwind_common/trace.py
- /Users/rapido/Projects/northwind-shop-b/services/common/src/northwind_common/cards.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/routes.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/guardrails.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/live_trace.py
- /Users/rapido/Projects/northwind-shop-b/services/assistant/src/northwind_assistant/usage.py
- /Users/rapido/Projects/northwind-shop-b/services/assistant/src/northwind_assistant/turn.py
- /Users/rapido/Projects/northwind-shop-b/services/backend/src/northwind_backend/audit.py
- /Users/rapido/Projects/northwind-shop-b/services/assistant/tests/test_ops1p2_security_fixes.py
- /Users/rapido/Projects/northwind-shop-b/services/common/tests/test_ops1p2_security_fixes.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/tests/test_ops1p2_security_fixes.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/tests/test_ops1p2_tw_screen.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/tests/test_ops1p2_tw_screen.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/tests/test_ops1p2_live.py
