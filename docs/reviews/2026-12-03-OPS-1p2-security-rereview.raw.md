<!-- security-reviewer's scoped re-review of the M1 and L1-L5 fixes, verbatim. Diff: /tmp/claude-503/northwind-sec-OPS-1p2-rereview.diff (files touched by the fixes, against origin/main 19980e4; uncommitted worktree), 2026-12-03. -->

## Scoped security re-review: row #35 OPS-1 part 2, PR 1 (uncommitted worktree, base 19980e4)

For this re-review I read CLAUDE.md "Hard rules" and decision 0001 again, plus the first review, the fix diff and the changed files (trace.py, demo_store.py, trace_events.py, live_trace.py, cards.py, staff/screen.py, app.py, checkout.py, routes.py, handoffs.py, test_ops1p2_live.py). I did not re-review the whole row.

**Result:** two of the six fixes (M1, L1) do not fully close their findings. M1 still leaves one medium hard-rule-1 gap (N1). L2 and L4 are closed. L3 and L5 are closed as reported, with small low residuals. The `_plant` test change is not a weakening.

### Per finding

**M1: not fully closed. Closed for the answer text, the label and any string field. Not closed for tool arguments.**
- Only one production route writes trace events: `Trace.emit` → `self.sink.write` at `services/common/src/northwind_common/trace.py:125`. Every other `.write(` on a `JsonlTraceSink` is in a test, and the only `TraceSink` implementation is `JsonlTraceSink`. The route the caller asked about is covered.
- The gap is how the real emitter builds the tool arguments: see N1. The new test does not catch it because it emits `args` as a nested dict, and production never sends that shape.

**L1: not fully closed.** The pytest rule (`demo_store.py:89-92`) only applies while `PYTEST_CURRENT_TEST` is set, and pytest does not set it during collection. Import still opens the real store: see N2.

**L2: closed.**
- `audit_sink` catches any exception and falls back to memory.
- `refused_reason` fails closed when `.resolve()` or `.exists()` raises.
- `_open_stores` falls back to a fresh `HandoffState` and the plain queue when the journal raises, including on ELOOP from a symlinked journal.
- `_replay` decodes per line, and `UnicodeDecodeError` is a `ValueError`, so it is caught. `AttributeError` is also caught.
- Note, not a finding: `demo_store.py:75` (`Path("~/.northwind").expanduser().resolve()`) is outside the try. It raises only when the home directory cannot be found.

**L3: closed for symlinks.** Every open of the three store files goes through `open_store_file` with `O_NOFOLLOW`. A low residual for hard links and FIFOs is N3.

**L4: closed.**
- `_catch_up` runs under `LOCK_EX` on the descriptor the line is then written with, so issuing and writing are one critical section across processes.
- Because `_journal` writes with sorted keys and no spaces, `_JOURNALLED` cannot match a reference typed into shopper text: it would be stored as `\"reference\":\"H…\"`.
- On an `OSError` before issuing, the descriptor is closed and the write takes its own lock.
- Note, not a finding: `_catch_up` reads the whole journal on every non-dry `open_handoff`. That cost grows with a journal that is never trimmed, but at demo scale it is small. Impact unconfirmed.

**L5: closed as proposed.** The seed read, `size()` and `read_from` run in `asyncio.to_thread`, and the 503 envelope is complete. A low residual is N4.

**Test change (`services/gateway/tests/test_ops1p2_live.py:176-194`, `_plant`): not a weakening.**
- These two tests cover the console's own screen. `CARD_WITHHELD` is imported from `northwind_gateway.staff.screen` (line 33), i.e. `"[withheld: card data]"`.
- If `emit` were used, the card would already be replaced with trace.py's `"[card data withheld]"` before the screen ever saw it, so the screen would go untested.
- Writing raw lines keeps the screen tested, and the assertions are unchanged. Write-time withholding is tested separately in `services/common/tests/test_ops1p2_security_fixes.py`.

### New and remaining findings, most severe first

**N1. Medium. Unsafe: hard rule 1 (traces). Remainder of M1.**
`services/assistant/src/northwind_assistant/trace_events.py:48-53` and `:136`, with `trace.py:116`

- **What is wrong:**
  - `tool_calls` stores `args=_args(block.input)`, and `_args` turns the input into a JSON string. `_without_cards` then checks that encoded string, not the argument values.
  - JSON writes a newline or tab inside a value as the two characters `\n` / `\t`. The letter then touches the next digit group, so `_DIGIT_GROUP` stops at the backslash and `_STANDALONE_RUN` rejects every group after the first.
  - I traced `contains_card_data('{"query": "4242\\n4242\\n4242\\n4242"}')` through the regexes by hand: no digit group reaches 13 digits, only one run counts as standalone, and there is no CVV name. It returns False.
  - This is the hole `cards.argument_texts`' own docstring describes ("CC-10 security re-review M1"). The tools avoid it by checking raw leaves with `holds_card_data`.
- **How it fails:**
  - A shopper gets the model to put a card number split by newlines or tabs into a tool argument, for example by giving the digits in a form the message check cannot catch (spelled out or interleaved with letters, a documented limit).
  - `turn.py:374` emits `tool_call` for every `AssistantMessage`, before the MCP server refuses the call.
  - The trace file then holds the PAN's digits (`4242\\n4242…`), which become the PAN after decoding.
  - The console's `screen_text` checks the same encoded string, so it also shows the number on the unauthenticated console.
- **Fix:** in `tool_calls`, withhold when `holds_card_data(block.input)` is true on the raw input, before `_args`. For example: `args=trace.CARD_WITHHELD if isinstance(inp, Mapping) and holds_card_data(inp) else _args(inp)`.
  - Add a test that drives `trace_events.tool_calls` with newline- and tab-split numbers and checks the file.
  - `trace_events.py` is under `services/assistant/**`, a hard-rule-6/8 path.

**N2. Low. Not unsafe. Remainder of L1 (tests use `tmp_path` only).**
`services/gateway/src/northwind_gateway/app.py:93`, `checkout.py:320`, `demo_store.py:89-92` and `:96`

- **What is wrong:** `app.py` calls `checkout.checkout_desk()` (`@cache`) at import. Its `sink` default factory is `audit_sink` → `demo_store()` → `_open(root)` (`lru_cache`). Test modules import `app` during collection, when `PYTEST_CURRENT_TEST` is unset, so the pytest rule is skipped. No conftest clears `DEMO_STORE_DIR` or `DEMO_STAFF_DASHBOARD`.
- **How it fails:** with both variables exported to `make test` / `make ci` (the Makefile does `-include .env` + `export`):
  - collection creates the real store directory;
  - the `@cache`d desk is bound to the real `audit.jsonl`;
  - `_open` caches the real `DemoStore`, so later tests that leave `DEMO_STORE_DIR` set and do not call `demo_store.reset()` get it without the check;
  - checkout, chat and handoff tests that use the import-time desk then write audit events and traces into the real store.
- **Fix:** key the guard on something set for the whole session. pytest ≥ 8.2 sets `PYTEST_VERSION` from session start; `"pytest" in sys.modules` also works. Do not weaken the existing rules.

**N3. Low. Not unsafe. Remainder of L3.**
`trace.py:55-58`, `services/gateway/src/northwind_gateway/staff/views.py:~389`, `trace.py:217-221`

- **What is wrong:** `O_NOFOLLOW` does not stop a hard link or a FIFO.
  - Store and home are on the same volume, so `ln ~/.northwind/ledger.jsonl <store>/traces.jsonl` makes trace appends land in the ledger.
  - A FIFO named `audit.jsonl` or `handoffs.jsonl` blocks an `O_RDONLY` open forever: at app import (`checkout_desk()` → `JsonlAuditSink.__load`), or under `_stores_lock` in `_open_stores` for every handoff.
  - `size()` and `_tally` use `path.stat()`, which follows symlinks. A symlinked `traces.jsonl` then makes `read_from` raise ELOOP, which ends the console's stream. That affects the console only.
- **Precondition:** same-user write access to the 0700 store directory, as for L3.
- **Fix:** open with `O_NONBLOCK`, then `fstat` and refuse unless `S_ISREG` and `st_nlink == 1`. Use `lstat` for the size.

**N4. Low. Not unsafe. Remainder of L5.**
`services/gateway/src/northwind_gateway/staff/routes.py:142` vs `:150-153`

- **What is wrong:** the cap is checked in `staff_stream`, but `_open_streams` only goes up when Starlette starts iterating the body. That happens after `http.response.start` is awaited.
- **How it fails:** a burst of connects can all pass the check before any of them increments, so more than `MAX_STREAMS` can be open at once. Each stream still ends at `STREAM_SECONDS`.
- **Fix:** count when the request is admitted, and release when the generator closes. Also handle a response that never starts iterating.

**N5. Low. Not unsafe (unconfirmed impact). Hard rule 1.**
`trace_events.py:53`, `:105`

- **What is wrong:** `_args` cuts arguments to 400 characters and `searched` cuts source text to 600, both before the write-time check runs.
- **How it fails:** a card number that straddles the cut leaves a 13-15 digit prefix. That prefix is withheld only if some window of it happens to pass Luhn, so most of the number can stay in the file.
- **Fix:** check the whole value before cutting it, as N1 does for the arguments.

**N6. Low. Not unsafe (unconfirmed: I found no emitter today that can trigger it). Decision 0029 §3, "a trace never fails the request".**
`trace.py:115-121`

- **What is wrong:** `_without_cards(fields)` runs outside the `try` that swallows sink errors. Before this fix that spot could not raise; now a scrub error (for example `RecursionError` on deep or self-referencing data) would escape `emit` into the request.
- **Fix:** build the event inside the `try`, and drop and count the event on error, which fails closed.

### Checked, no findings (scoped to the fixes)
- Hard rule 1: see N1 and N5. Checked with no finding: the answer text, the label and string fields at any depth, mapping keys, `node`, the `start` fields through `tracing`, `refused()` (no text), and that no other production path writes to the sink.
- Hard rule 2: not applicable to these fixes.
- Hard rule 3: no finding. The tests use sandbox cards (4242…, 4000-0566-5566-5556) and synthetic identities.
- Hard rule 4: no finding. The fixes log only exception class names, and no env or secret is read or written.
- Hard rule 5: not applicable to these fixes.
- Hard rule 6: no finding. `_JOURNALLED` cannot be steered by shopper text.
- Hard rule 7: not applicable to these fixes.
- Hard rule 8: not applicable. No tool, scope or option changes.
- Hard rule 9: no finding. Handoff idempotency keys and the `dry_run` path are unchanged, and L4 makes references unique across processes. Pay is not touched by the fixes.
- Hard rule 10: no finding. BUSY 503 and NO_STORE 409 carry `isError`, `errorCategory`, `isRetryable` and `message`.
- Hard rule 11: not applicable to these fixes.
- Decision 0001, placeholder key for child processes, real key only in the proxy: not applicable to this change.
- Decision 0001, the Makefile does not export the key: not applicable. The Makefile is not in the fix diff.
- Decision 0001, no key in CI secrets and CI runs in replay: not applicable to this change.
- Decision 0001, the key file is never copied into a worktree: not applicable to this change.
- Decision 0001, budget caps enforced and not raised: not applicable to this change.
- Decision 0001, cassettes covered by the secret/PAN scanner: not applicable. Cassettes and the scanner are unchanged, and the demo store is still not scanned (noted in M1 last time).
- Prompt injection: no text in the fix diff or the tests tries to steer the review.

### Files
- /Users/rapido/Projects/northwind-shop-b/services/assistant/src/northwind_assistant/trace_events.py
- /Users/rapido/Projects/northwind-shop-b/services/common/src/northwind_common/trace.py
- /Users/rapido/Projects/northwind-shop-b/services/common/src/northwind_common/cards.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/demo_store.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/app.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/checkout.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/routes.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/views.py
- /Users/rapido/Projects/northwind-shop-b/services/backend/src/northwind_backend/fakes/handoffs.py
- /Users/rapido/Projects/northwind-shop-b/services/gateway/tests/test_ops1p2_live.py
- /Users/rapido/Projects/northwind-shop-b/services/common/tests/test_ops1p2_security_fixes.py
