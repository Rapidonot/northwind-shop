<!-- security-reviewer's second scoped re-review (the N1-N6 fixes), verbatim. Diff: /tmp/claude-503/northwind-sec-OPS-1p2-rereview2.diff (files touched by the fixes, against origin/main 19980e4; uncommitted worktree), 2026-12-03. -->

## Second scoped security re-review: row #35 OPS-1 part 2, PR 1 (uncommitted worktree, base 19980e4)

**Scope.** Before this review I re-read the CLAUDE.md "Hard rules", decision 0001, and the first re-review (`docs/reviews/2026-12-03-OPS-1p2-security-rereview.raw.md`). I read the diff at `/tmp/claude-503/northwind-sec-OPS-1p2-rereview2.diff` and these worktree files in full: `trace.py`, `trace_events.py`, `cards.py`, `demo_store.py`, `routes.py`, the `turn.py` loop, and the `audit.py` store reads. I could not run anything, so every regex trace below was done by hand.

**Hard rule 1 for the trace file is not fully closed.** The vector reported as N1 is closed: a card split by a newline or tab inside one argument value. N5 is also closed. A narrower variant of the same hole remains, built from the arguments' sorted keys combined with the 400-character cut. That is N7 below (low, unsafe). Apart from N7, I found no route by which card data reaches the trace file.

### Per finding

**N1: closed for the vector reported. Residual: N7.**
- `trace_events.py:52`: `_args` runs `holds_card_data({"": value})` on the raw input before encoding or cutting it. Raw leaves keep `\n` and `\t` as single characters, so `_DIGIT_GROUP` joins `4242\n4242\n4242\n4242` into 16 digits. For `\r\n`, `_wide_groups_pass` joins the runs (gap 2).
- `trace.py:78-90`: the second layer decodes a field that starts with `{` or `[` and checks the decoded leaves. A field that is still valid JSON is therefore checked in its sorted order as well.
- Gap: the second layer only works while the text still parses as JSON. Once `_args` has cut the text and added `…`, the text no longer parses (`trace.py:88` returns False). The raw check runs on the leaves in the order the model wrote them, while the file holds them in `sort_keys` order. See N7.

**N5: closed.**
- Arguments are checked whole before the cut (`trace_events.py:52` runs before `:58`).
- Source texts are checked whole before the 600-character cut (`_source_text`, `:61-63`, used at `:116`). The check runs on the raw text, so newlines inside a source still join digit groups.

**N6: closed.**
- `Trace.emit` (`trace.py:144-159`) builds the event, including both `_without_cards` calls, inside the `try`. Any `Exception` (including `RecursionError`) drops the event and increments `dropped`, and only the exception class name is logged.
- `next(self._seq)` is evaluated after the scrub, so a dropped event uses no sequence number.
- Residual outside `emit`: see N8.

**N2: closed.**
- `under_pytest()` (`demo_store.py:45-48`) is true during collection, because `"pytest" in sys.modules` and, on pytest 8.2 or later, `PYTEST_VERSION` is set. It is used by `store_dir` (`:71`) and by `refused_reason` (`:96`).
- An exported `DEMO_STORE_DIR` outside the temp directory is now refused when the app is imported (`checkout_desk()` → `audit_sink` → `demo_store`). The checkout then gets an `InMemoryAuditSink`.
- No production `src/` module imports pytest. The only one is `northwind_llm_replay/pytest_plugin.py`, and no `src/` module imports it. Even if something did, the store would be refused and the console would fall back to memory.

**N3: closed.**
- `open_store_file` (`trace.py:57-66`) opens with `O_NOFOLLOW | O_NONBLOCK`, so a FIFO cannot hang the open. It then refuses anything that is not a regular file with exactly one link.
- An `flock` that waits for the lock is not affected by `O_NONBLOCK`.
- `store_file_size` uses `lstat`.
- Every open of a store file goes through `open_store_file`: `audit.py:353,372,397`, `handoffs.py:164,218,249`, `trace.py:241,260,278` and `views.py:391`. (`views.py:121` `_jsonl` reads fixture files, not store files.)
- Note, not a finding: a refused file now raises `OSError(EPERM)` in `read_jsonl_tail` and `read_from`. That gives a plain 500 on the staff views, or ends the stream. The symlink/ELOOP case already behaved this way, the precondition is still same-user write access to the 0700 store, and it affects the console only.

**N4: closed for the burst.**
- `_admit` (`routes.py:60-69`) is synchronous and has no `await` between the cap check and the insert. On the event loop, concurrent admissions therefore cannot both pass the check.
- `_counted`'s `finally` releases the place when the stream ends, is cancelled or raises.
- A place whose body never ran expires.
- The expiry adds a small problem: see N9.

### New findings, most severe first

**N7. Low. Unsafe: hard rule 1 (trace file), remainder of N1/N5.**
`services/assistant/src/northwind_assistant/trace_events.py:52`, `:55` (`sort_keys=True`) and `:58` (the cut), with `services/common/src/northwind_common/trace.py:84-89`.

- **What is wrong:** the raw check reads the arguments in the order the model wrote them, but the text written to the file has its keys sorted. When the encoded text is longer than 400 characters it is cut, so the decode layer cannot parse it and returns False. The encoded text's own check then sees `\n` as a backslash followed by the letter `n`, as in the original N1.
- **Concrete failure** (traced by hand, not run):
  - The model writes the tool input `{"b": "242\n42424242", "a": "424\n24", "c": "x"*400}`.
  - The raw check (insertion order) finds no group of 13 or more digits. The groups are 11 and 5 digits. The standalone runs are `242`, `42424242` and `424` (`24` is shorter than 3 digits), and their join `24242424242424` (14 digits) fails Luhn (sum 56). There is no CVV name. Result: False.
  - The encoded text is `{"a": "424\n24", "b": "242\n42424242", "c": "xxx…`, cut at 399 characters. It contains only two standalone runs (`424` and `242`) because the digits after each `\n` touch the letter `n`. It does not parse as JSON. Result: False.
  - The trace file and the console therefore hold `424\n24 … 242\n42424242`. Read in order, that is `4242424242424242`.
- **Why low:** this needs a deliberate input: the PAN split across two keys in odd-length blocks, keys written in reverse of their sorted order, newline separators, and padding past 400 characters. The shopper would have to get the card to the model in a form the message check cannot catch, as in N1. `turn.py:374` emits the event before any MCP server refuses the call.
- **Fix:** check the whole encoded `text` before the cut, using the same decode-and-check as `trace._holds_card_data` (for example, expose it publicly and call it on `text` before `:58`). The full text still parses, and decoding it gives the leaves in sorted order. Alternatively, encode without `sort_keys`, so the text matches the order that was checked. Add the example above as a test.

**N8. Low. Not unsafe. Unconfirmed (depends on recursion limits). Decision 0029 §3, "a trace never fails the request".**
`trace_events.py:148` (`args=_args(...)`, evaluated before `trace.emit`), `:52`, `:55-57`, with `turn.py:374` and `:400-402`.

- **What is wrong:** `_args` runs before `emit` and so outside `emit`'s `try`. The new `holds_card_data` call walks the input with recursive `yield from` generators, one Python frame per nesting level, and fails with `RecursionError` at a shallower depth than the C JSON parser that built the input. `json.dumps` there catches only `TypeError` and `ValueError`.
- **How it fails:** a tool input nested roughly 900 or more levels deep raises `RecursionError` out of `tool_calls`. `turn.py:400` catches it, and the shopper's turn ends as `internal`. No card data is written, so it fails closed. The effect is only on that shopper's own turn.
- **Fix:** in `_args`, treat any exception from the check or the encoding as withheld: return `trace.CARD_WITHHELD`, which fails closed. Or wrap the body of `tool_calls` the same way `emit` is wrapped.

**N9. Low. Not unsafe. Unconfirmed (depends on uvicorn flow control and how much trace traffic there is). Remainder of L5/N4.**
`services/gateway/src/northwind_gateway/staff/routes.py:62-64`, with `:101` and `:139-145`.

- **What is wrong:** every place expires 305 seconds after admission, including streams that are still running. A stream's deadline is checked only between iterations. A client that stops reading lets uvicorn's write buffer fill, and the generator then waits inside `send` with no time limit.
- **How it fails:** an attacker opens 32 streams, stops reading, and lets trace traffic fill their buffers. After 305 seconds their places expire while the streams are still open, so another 32 can be admitted, and so on. Before the expiry a stalled stream kept its place, so the cap held.
- **Fix:** expire only places whose body never started, for example by having `_counted` mark the token as started when it first runs and `_admit` skip started tokens.

### Checked, no findings (scoped to the N fixes)
- Hard rule 1: see N7. Checked with no finding:
  - raw leaf checks for `\n`, `\t` and `\r\n` splits; source texts checked before their cut; mapping keys; the decode layer for uncut JSON strings.
  - `_args` is the only emitter that JSON-encodes a field itself (I searched every `json.dumps` near `emit` in `services/*/src`).
  - Observation, not a finding: `_without_cards` checks each string on its own, not split across strings. No emitter sends several shopper- or model-controlled strings in one list or dict. Filters come from a vocabulary, ids are source ids, and source texts come from the index.
- Hard rule 2: not applicable to this change.
- Hard rule 3: no finding. The tests use sandbox cards only (4242…, 6011111111111117, 4000-0566-5566-5556).
- Hard rule 4: no finding. Only exception class names are logged, and nothing reads or writes an env file or secret.
- Hard rule 5: not applicable to this change.
- Hard rule 6: not applicable. No retrieved text is treated as instructions or grants anything.
- Hard rule 7: not applicable to this change.
- Hard rule 8: not applicable. No tool, scope or option changes (`trace_events.py` sits on a hard-rule 6/8 path but only emits events).
- Hard rule 9: not applicable to this change.
- Hard rule 10: no finding. `BUSY` and `NO_STORE_ENVELOPE` both carry `isError`, `errorCategory`, `isRetryable` and `message`.
- Hard rule 11: not applicable to this change.
- Decision 0001, child processes get only a placeholder key and only the proxy holds the real key: not applicable to this change.
- Decision 0001, the Makefile does not export the key: not applicable. The Makefile is not among the fixed files.
- Decision 0001, no key in CI secrets and CI runs in replay: not applicable to this change.
- Decision 0001, the key file is never copied into a worktree: not applicable to this change.
- Decision 0001, budget caps enforced and not raised: not applicable to this change.
- Decision 0001, cassettes covered by the secret/PAN scanner: not applicable. Cassettes and the scanner are unchanged.
- Prompt injection: nothing in the diff or the tests tries to steer the review.
- Tests: none is weakened. The new tests use the shape production sends (an argument string from `tool_calls`), which closes the gap noted last time where the test sent a nested dict.

### Files
- /Users/rapido/Projects/northwind-shop-b/services/assistant/src/northwind_assistant/trace_events.py
- /Users/rapido/Projects/northwind-shop-b/services/common/src/northwind_common/trace.py
- /Users/rapido/Projects/northwind-shop-b/services/common/src/northwind_common/cards.py
- /Users/rapido/Projects/northwind-shop-b/services/assistant/src/northwind_assistant/turn.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/demo_store.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/routes.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/views.py
- /Users/rapido/Projects/northwind-shop-b/services/backend/src/northwind_backend/audit.py
- /Users/rapido/Projects/northwind-shop-b/services/backend/src/northwind_backend/fakes/handoffs.py
- /Users/rapido/Projects/northwind-shop-b/services/assistant/tests/test_ops1p2_security_fixes.py
- /Users/rapido/Projects/northwind-shop-b/services/common/tests/test_ops1p2_security_fixes.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/tests/test_ops1p2_security_fixes.py
