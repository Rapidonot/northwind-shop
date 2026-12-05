<!-- security-reviewer's report, verbatim. Diff: the uncommitted worktree against origin/main 19980e49a0491c0ccfcf567b77280588851c3dfd, untracked files included (2026-12-03). -->

## Security review: row #35 OPS-1 part 2, PR 1 (uncommitted worktree against 19980e4)

I read CLAUDE.md "Hard rules" and decision 0001 again for this review. Diff: `/tmp/claude-503/northwind-sec-OPS-1p2.diff`. I skipped the PNGs. Where the diff did not give enough context I read the files in full: checkout.py, live_trace.py, trace.py, demo_store.py, demo_purge.py, staff/{routes,live,screen,guardrails}.py, trace_events.py, usage.py, gateway handoff.py, audit.py, fakes/handoffs.py, and the Pin 1 test.

There are no critical or high findings. There is one medium, and it is unsafe (hard rule 1). There are four lows. The hard rule 9 check you asked for found nothing.

---

### 1. Findings

**M1. Medium. Unsafe: hard rule 1 ("no PAN/CVV in … logs or traces"), and `chat.py` is a hard-rule-1 path.**
`services/gateway/src/northwind_gateway/live_trace.py:100`, `services/assistant/src/northwind_assistant/trace_events.py:136`, `services/common/src/northwind_common/trace.py:178-185`

**What is wrong:** the trace sink writes model-written text to `traces.jsonl` without any card check:
- `answered()` stores the answer as shown: `current.emit("answer_text", text=shown)`.
- `tool_calls()` stores each tool call's arguments as the model wrote them (`args=_args(block.input)`, up to 400 characters).
- `JsonlTraceSink.write` writes every event as it is.

Only the shopper's message is card-checked before it is stored (`checked_message` / `conversation_turn`). The card screen runs only at the console edge (`screen.screen`). `output_check.py` has no PAN class. `make scan-cassettes` does not cover the demo store, so no scanner ever sees this file.

**How it fails:** a shopper asks which test card works for the demo. The model writes "4242 4242 4242 4242", which is Luhn-valid, either in its answer or in a tool argument. That string is then kept on disk in `~/northwind-demo-store/traces.jsonl` for the lifetime of the store, unscreened. The console would show it as `[withheld: card data]`, but the trace file itself holds the PAN.

Today this only reaches the in-memory conversation store, which refuses the next turn (`checked_earlier`). This row makes it durable.

**Fix:** screen at write time, at the `Trace.emit` / `JsonlTraceSink.write` boundary. Replace any string field where `contains_card_data` is true (NFKC included) with a fixed marker, or drop the field, as `audit.input_refs` does. Add a test that emits an answer and tool arguments containing a Luhn-valid number and asserts that the file does not contain it.

**L1. Low. Not unsafe. Review item 5: tests use `tmp_path` only.**
`services/gateway/src/northwind_gateway/demo_store.py:57-65`

**What is wrong:** the pytest guard only takes effect when `DEMO_STORE_DIR` is unset. An explicit `DEMO_STORE_DIR` always wins.

**How it fails:** the Makefile already does `-include .env` followed by `export`. If `DEMO_STORE_DIR` is set in `.env` or the shell, it is passed to `make test` / `make ci`.
- Part-1 tests (`test_ops1_flag.py`, `test_ops1_security_fixes.py`, `test_ops1_views.py`, `test_ops1_screen.py`, `test_ops1_tw_gate.py`, `sa01_checkout/test_ops1_staff_wiring.py`, …) set `DEMO_STAFF_DASHBOARD=1` but never `delenv` `DEMO_STORE_DIR`. They then open the real store and create the directory.
- If `DEMO_STAFF_DASHBOARD=1` is also exported, every gateway chat, pay or handoff test writes traces, hash-chained audit events and handoff journal lines into the real store. The running gateway later replays those lines.

The `~/.northwind` and checkout refusals still hold, and the data is synthetic, so this is not a hard rule 3 or 4 break.

**Fix:** under pytest, refuse a store outside the session's temp directory, or require a test-only opt-in.

An autouse fixture that `delenv`s both variables would also work. It would go in a `conftest.py`, which is on the control surface, so it needs the user.

**L2. Low. Not unsafe. Decision 0029 §3: "a store that cannot be opened or written never fails a shopper's request".**
`demo_store.py:121`, `services/backend/src/northwind_backend/audit.py:350-354`, `fakes/handoffs.py:~159-166` (`_replay`), `services/backend/src/northwind_backend/handoff.py:~303` (`from_dict`), `demo_store.py:76-77`

**What is wrong:** several store-opening errors are not caught.
- `audit_sink()` catches only `AuditWriteError`, `OSError` and `ValueError`. A line in `audit.jsonl` that is valid JSON but not an audit event raises `KeyError` or `TypeError` from `AuditEvent.from_dict` inside `JsonlAuditSink.__init__`.
- In `JournalledHandoffQueue._replay`, the `open` call and the `for raw in handle` loop are outside its `try`, so `OSError` and `UnicodeDecodeError` escape. `amounts.get` on a non-dict raises `AttributeError`, which the `except (KeyError, TypeError, ValueError)` does not catch.
- `refused_reason`'s `Path.exists()` can raise `PermissionError`.

**How it fails:** `CheckoutDesk`'s `sink` default factory (`checkout.py:320`, built by the `@cache`d `checkout_desk()` at `:555`) or `_open_stores()` (gateway `handoff.py:145`) raises. Every Pay, or every Talk to a person, then returns a bare 500 instead of the fixed envelope, and keeps doing so until someone fixes the file. The caches do not keep exceptions.

The failure happens before any confirmation or capture, so it fails closed and no money moves.

**Fix:** catch broadly at these open points and fall back to the in-memory store, logging only the exception class name.

**L3. Low. Not unsafe. Review item 5: the store never lands under `~/.northwind` or a checkout.**
`trace.py:180`, `fakes/handoffs.py:~210` (`_journal`), `audit.py:372`

**What is wrong:** `refused_reason` checks only the directory. The three files inside it are opened with `O_RDWR|O_APPEND|O_CREAT` and no `O_NOFOLLOW`.

**How it fails:** if `traces.jsonl` in the store is a symlink to `~/.northwind/ledger.jsonl` or to a file in a checkout, the gateway appends chat text to that target. This needs write access to the store directory.

`demo-purge` is safe here: `unlink` removes the link, not its target, and `_lines` prints only a count.

**Fix:** open with `O_NOFOLLOW` and refuse anything that is not a regular file, or run `refused_reason` on each file's resolved path.

**L4. Low. Not unsafe. Integrity of the handoff journal (hard rule 9's idempotency records).**
`fakes/handoffs.py:107-109`, `_restore_number` (~190)

**What is wrong:** two gateways on one store each give out references from their own in-memory `issued` counter. For example, `make dev` in two worktrees both use the default `~/northwind-demo-store`.

**How it fails:** both processes journal `H000005` for different shoppers. On replay, the second line is renumbered `H000006`. Its `file_case` is then refused because the identity no longer matches, and it is counted as skipped. That case is lost, and the reference staff see differs from the one the shopper was told.

The audit chain is fine, because it re-reads its last event under `flock`. The identity check prevents one shopper's case attaching to another's reference.

**Fix:** re-read the journal's last reference under the lock before giving out a new one, or hold an exclusive lock on the store for each process.

**L5. Low. Not unsafe. Review item 6: no hang (unconfirmed impact).**
`services/gateway/src/northwind_gateway/staff/routes.py:96-105`

**What is wrong:** `_events` calls `demo_store()` and `sink.read_tail(2000)` synchronously on the event loop. `read_tail` keeps quadrupling its chunk until it has more than 2,000 events. Streams are unauthenticated by design (decision 0028) and there is no limit on how many can be open. `traces.jsonl` is never trimmed, and each chat can append up to about 64 KB.

**How it fails:** I could not measure it, so this is unconfirmed. A large trace file plus repeated stream connects could stall shopper requests for as long as each read takes. Unbounded growth could also fill the disk, after which the durable audit fails and Pay escalates.

**Fix:** move the seed read into `asyncio.to_thread` and cap the number of concurrent streams.

---

### 2. Checked, no findings

**Your item 1, hard rule 9 (`pay` → `pay_route`): checked, no finding.**
- **Idempotency:** the `desk.paid[(shopper, idempotency_key)]` lookup, the 409 on a reused key and the stored response (`checkout.py:557-561, 623`) are byte-identical in the body of `pay`.
- **Deterministic limit:** `over_order_limit`, `can_order` and the issue bound to the order's exact total and currency are unchanged.
- **Portal control:** `from_portal(request)` is still the first line of `pay`. `confirmations.issue` is still only inside `pay` (`:603`), so BE-05's `ALLOWED_ISSUE = (checkout.py, "pay")` still matches.
- **Registration:** `@router.post(PAY_PATH)` now sits on `pay_route`, with the same `PayBody`, `Shopper`, `Reader` and `Writer` dependencies. `test_chk01_gateway_criteria.py` is unchanged and still pins `/api/checkout/pay: {post}`. The new test pins that the endpoint is `pay_route` and the method is POST only.
- **Can the trace path fail, alter or replay a payment?**
  - Failures in `tracing()`'s sink are swallowed in `Trace.emit`. The only exception that can escape happens before `pay` runs (L2).
  - `paid()` runs after `desk.paid` is stored, its JSON parse is inside a `try`, and `end()` → `emit()` swallows errors. Even if it did raise, a retry with the same key returns the stored response and does not pay again.
  - `audit._trace_outcome` (`audit.py:537-538`) runs outside the `AuditWriteError` wrapper, but it can only raise on a non-Mapping outcome. Anything raised inside `place()` is caught by `pay`'s existing `except` (`:609`), which holds the bag, escalates and stores the fixed 503 envelope.
  - The durable audit can now fail mid-placement. The existing BE-08 `AuditWriteError` handling covers that, and the order escalates.
  - Side effect, harmless: a card-refused Pay writes an "aborted" pay trace and a separate "refused" trace. Neither holds any text.

**Your item 2, hard rule 1:** `live_trace.refused` writes only entry, `card_check` and `refused`, with no text. `card_refused` passes only the path. The message is stored only after `checked_message` and `conversation_turn`. The handoff trace holds only the Literal `trigger`. The journal's cases go through `_holds_card_data` again on replay. The stream and views pass `screen()` (NFKC). The gap is model-written text: see M1.

**Your item 3, model input:** `output_check.py`, `prompt.py`, `llm.py`, tool definitions and options do not appear in the diff. The `turn.py` hooks only emit, and the arguments they evaluate are pure reads. Pin 1 (`test_ops1p2_model_input.py`) compares the replay key and the raw requests with tracing off and on, and checks that the trace ID is in no request or tool result.

Note: Pin 2 (`test_ops1p2_smoke_traced.py`) is marked `e2e`. It does not run in `make ci`, so its evidence is the manual run in `docs/reviews/2026-12-03-OPS-1p2-pin-evidence.md`.

**Your item 4, hard rules 6 and 7:** "Why this answer" is built only from `search` events. Those come from the shopper's own first search and their own `retrieve_context` results, both under the shopper's own RAG-11-filtered token. The text is cut to 240 characters and passes `screen()`, whose canary check fails closed. No content grants tool access.

**Your item 5, hard rules 3 and 4:**
- The store directory is resolved, compared case-folded against `~/.northwind`, and walked for `.git`.
- `demo-purge` refuses the same directories, refuses without a terminal, and deletes only the three named files.
- The store is created with mode 0o700 and its files with 0o600. Logs record only exception class names.
- Gaps: see L1 (tests) and L3 (files).

**Your item 6, stream route:**
- With the flag off, or any method but GET, the request gets StaffGate's 404 and then `guard`. Responses are screened and `no-store`.
- Offsets: a non-integer gets FastAPI's 422. A negative one is treated as "now". One past the end is clamped.
- `read_from` keeps only whole lines. Torn lines are isolated by `after_torn_line`, under `flock` and `O_APPEND`, in both the trace sink and the journal.
- The stream has a 300 s deadline and checks for disconnects.
- Gap: see L5.

**Your item 7, hard rule 8:** no tool, scope or option changes. The `agent_map` edits only move edges on the display map.

**The 11 hard rules:**
- Rule 1: see M1. Otherwise as under item 2.
- Rule 2: no finding. Price and stock still come from live tools. The console only displays retrieved text.
- Rule 3: no finding. Synthetic data, sandbox fakes. The public-demo notice is shown exactly when chat text is kept.
- Rule 4: no finding. No env, key or token is stored, logged or shown.
- Rule 5: no finding. Answer generation is unchanged.
- Rule 6: no finding.
- Rule 7: no finding.
- Rule 8: no finding.
- Rule 9: no finding for checkout. The handoff journal keeps idempotency keys on replay; see L4 for two processes sharing it.
- Rule 10: no finding. The new routes return the full envelope (`isError`, `errorCategory`, `isRetryable`, `message`). Not applicable to any tool, since no tool changed.
- Rule 11: no finding. `AiDisclosure` is kept in `Chat.tsx`. The notice is added next to it.

**Decision 0001:**
- Placeholder key for child processes, real key only in the proxy: not applicable to this change (`llm.py` and llm-replay are untouched).
- Makefile does not export the key: no finding. The only change is the `demo-purge` target, and the key file is not exported.
- No key in CI secrets, and CI runs in replay: not applicable to this change (`.github/` is untouched).
- Key file never copied into a worktree: not applicable to this change.
- Budget caps enforced and not raised: not applicable to this change.
- Cassettes still covered by the scanner: no finding. Cassettes and the scanner are unchanged. The new demo store is not scanned (see M1).

**Prompt injection:** I found no text in the diff that tries to steer this review. The "For security-reviewer" paragraph in `docs/reviews/2026-12-03-OPS-1p2-pin-evidence.md` only asks for the same hard rule 9 check you asked for.
