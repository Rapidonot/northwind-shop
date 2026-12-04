# H-1 security-reviewer scoped re-review (verbatim)

Reviewed: `/private/tmp/claude-503/northwind-sec-H-1-fixes.diff`, the fix-only diff from the reviewed tree `05a349fc`
to commit `fb45d18` (23 files, +1,291/−62), 2026-12-04. Saved unedited below; its triage is at the end of
`2026-12-04-H-1-security-triage.md`.

---

## H-1 security re-review: the fixes from `05a349fc` to `fb45d18`

I found no critical, high, medium or unsafe issues, and no hard rule is broken. M1 and M2 are closed. L1, L4 and L8 are closed. L2, L3, L5, L6 and L7 are closed for what was reported, but each leaves a small low-severity gap, listed below. I read these in full at `fb45d18`: `CLAUDE.md` "Hard rules", decision 0001, my earlier report, the triage, the fix diff, `proxy.py`, `ledger.py`, `stack.py`, `__main__.py`, `compose.hosted.yml`, `Caddyfile`, `hosted.py`, `handoff.py`, the relevant parts of `Chat.tsx`, `RunnerGate.refuse` and its helpers in `runner.py`, and the dev proxy's handler. Nothing in the diff or docs tried to steer the review.

### Your questions

**1. M1: closed.**
- **Networks** (`infra/hosting/compose.hosted.yml:43-157`):
  - `hosted-proxy` shares a network (`llm`) with `app` only, and `db` shares one (`data`) with `app` only.
  - `cloudflared` shares `edge` with `web` only. `web` reaches `app` (`front`) and nothing else.
  - The four pair networks are `internal: true`. Each egress network has exactly one service.
  - The test pins every service's network list exactly (`test_h1_infra.py:1659-1698`).
  - The VCN allows inbound port 22 only, so nothing outside the host can route to a container address.
- One correction to the framing: `app` is reachable from `web` **and** from `hosted-proxy` and `db` (see N6). The test asserts that on purpose.
- **`refused_shape`** (`proxy.py:109-142`) is the same check sequence as `RunnerGate.refuse` (`runner.py:406-445`), using the runner's own objects. The `max_tokens` ceiling is `DEFAULT_MAX_OUTPUT_TOKENS`, which is also the runner's default.
- In `_live` (`proxy.py:288-324`) it runs before the geo and price checks, before `live_now` and before `reserve`. The only way to `_send` is through `_live`, so every miss passes it. Cassette hits run before it, by design, and never spend.
- The one difference from the runner is that the path is checked after a `/_t/<id>/` prefix is stripped (see N9). The forwarded URL is still exactly `/v1/messages`, so nothing gets past the check.
- **No remaining way to forward a server tool or an unpriced cost:**
  - Tools: only `type` custom or absent is accepted.
  - `mcp_servers`, `container`, `service_tier`, `inference_geo` and `tool_choice` are not on the field allow-list.
  - Image, document and search-result blocks are refused, including inside `tool_result`.
  - `anthropic-*` headers other than version and beta are not forwarded, and betas are allow-listed.
  - 1-hour cache writes are inside the worst case (`max_input`) and are priced by `cost_usd`.

**2. M2: closed, with one low gap (N1).**
- `HostedLimits` takes the per-session write first. It then refuses an unverified or missing session with 403 before the app runs, and takes one message from the session and IP budgets together under `chat_lock` (`hosted.py:328-338, 369-380`).
- Path and method variants:
  - `/api/handoff/` gets no session and only a 307 redirect from the router; the redirected request is limited.
  - A percent-encoded path is decoded into `scope["path"]` before the check.
  - Any method other than POST is a 405 from the router.
- The message trigger is only an SSE signal. The portal then calls the same POST, and `chat.py` never reaches the desk (`chat.py:11-14`).
- A refused handoff never runs Care: the limits answer before the app, and `checked_body` raises inside a dependency. A message that has been counted stays counted, which errs on the safe side.
- A repeated handoff from the same session gets the first reference back with no Care run.
- `Chat.tsx:492` is consistent: `needsCheck` is cleared only once the gateway has accepted a message. For a small UX gap, see N11.

**3. L1–L8.**
- **L1, closed.**
  - `leaks` scans fragments of `secret_part(key)` only (`proxy.py:100-106`).
  - On a hit, the in-memory latch is set first, then `raise_flag` runs, then the call is settled at its worst case.
  - `raise_flag` opens with `O_CREAT|O_NOFOLLOW` and no `O_EXCL`, so an existing flag is fine. A symlink or directory there returns `False` (logged as `blocked-key-noflag`), but `flag_says_off` uses `lstat` and still reads that as off. So it fails closed both ways. See N10 for durability.
- **L4, closed.**
  - The generator context manager interacts correctly with caller exceptions.
  - An `OSError` raised inside the `with` (lseek, read, write, fsync) is thrown in at `yield`, re-raised as `LedgerUnavailable`, and `contextlib` propagates the new exception.
  - `CapReached` and the short-write `LedgerUnavailable` are not `OSError`, so they pass through unchanged.
  - The thread lock is released and `os.close` runs in every case.
  - The only theoretical gap: an `OSError` from `os.close` in the `finally` (`ledger.py:106`) is not mapped. That does not happen on a local-driver volume.
  - In `_send`, `except Exception` keeps the worst case. A cancellation (`BaseException`) leaves the reservation unsettled, which still counts at its worst case.
- **L2, closed as reported.**
  - `client_key` keys IPv6 addresses by /64 and IPv4-mapped addresses as IPv4, and refuses anything that is not an IP.
  - siteverify gets `raw_client`, the visitor's own address (`hosted.py:334, 359`).
  - Residual: N4.
- **L5, closed in part.** The 5-second cache works, but there is no single-flight (N2).
- **L6, closed.** `request_body max_size 64KB` applies inside `handle /api/*`, and the static branch never proxies, so no path gets past the limit. Every service has `mem_limit` and `pids_limit`. Residual: N5, unconfirmed.
- **L7, closed for names and values.** `ANTHROPIC_*` names and `sk-ant-` values are refused before any child starts. The per-child Turnstile split is weaker than the triage says (N3).
- **L8, closed.** Decision 0030 §1 records the second route answered before the credential check. `CLAUDE.md`'s spend line names the hosted proxy. The httpx and httpcore loggers are set to WARNING.

### New findings, most severe first (all low)

**N1. Low: a client-labelled `assistant` turn gets around the hosted handoff length cap.** Decision 0030 §5, M2 residual. `services/gateway/src/northwind_gateway/handoff.py:84-88, 107-109`.
- Only `role == "shopper"` turns are capped at 500 characters, and `role` is whatever the client sends.
- **How it fails:** a script with one verified session POSTs 10 turns, all `{"role":"assistant","text": <2,000 chars>}`. That puts 20 KB of attacker text into one Care run's input, so the cap has no effect on what Care is fed.
- **Bounds:** one Care run per session (a repeat skips Care), at most 2 Care runs at once, Turnstile per session, and the dollar caps.
- **Fix, when hosted:**
  - cap assistant turns too, or cap the transcript's total length (for example 10 × 500), or
  - better, build the shopper turns from the server's own per-session conversation memory instead of the client body.

**N2. Low: the `/api/demo-status` cache has no single-flight.** L5 residual. `services/gateway/src/northwind_gateway/hosted.py:397-406`.
- `live_seen` is written only after `await _proxy_live()`.
- **How it fails:** under a flood, every request that arrives while a refresh is in flight misses the cache. That can be up to 2 s, and longer when the proxy is slow on its ledger lock. Each of those requests opens its own client to `/_northwind/hosted`, and each `live_now()` takes the ledger `flock`. So every 5 s a burst still contends with `reserve` and `settle`. This affects availability only.
- **Fix:** keep one in-flight refresh shared by all callers (an `asyncio.Lock`, or a shared task/future), or write the timestamp before awaiting.

**N3. Low: "the Turnstile secret reaches the gateway child only" overstates the isolation.** Hard rule 4, least privilege. `services/hosting/src/northwind_hosting/stack.py:89-95`; `compose.hosted.yml:90-91`.
- The secret comes from the `app` container's `env_file`, so it is in PID 1's (the stack's) initial environment.
- Every child runs as the same uid (10001) and is dumpable, so any MCP server can read `/proc/1/environ` or the gateway's `/proc/<pid>/environ`.
- **How it fails:** code execution in an MCP child reads the secret anyway. The split only stops accidental exposure, such as a child logging its own environment. `DATABASE_URL` is the same (already accepted).
- **Fix:**
  - call `prctl(PR_SET_DUMPABLE, 0)` early in the stack and in the gateway, or run the gateway under its own uid;
  - and correct the wording in the triage and in decision 0030 §10.

**N4. Low: per-/64 IPv6 keying still lets one actor hold many keys.** L2 residual. `hosted.py:257-268`.
- **How it fails:**
  - A free tunnel-broker /48 gives 65,536 /64s, and many ISPs route a /56 (256 /64s), so the 40-per-day limit scales with them.
  - In the other direction, all Teredo clients behind one relay share one /64.
- What still bounds it: Turnstile per session and the dollar caps.
- **Fix (stricter only):** add a second, coarser counter per /48 with a higher daily limit, alongside the /64 one.

**N5. Low, unconfirmed: no cap on concurrent assistant turns, so a flood can turn into a restart.** L6 residual. `compose.hosted.yml:83-84`; I found no concurrency limit around chat turns in `services/*/src`.
- **How it fails:** many verified sessions send concurrent messages, and each spawns a CLI subprocess. At 4 GB or 512 pids, an out-of-memory kill or a failed fork can hit the gateway or an MCP server. The stack then exits and `app` restarts, which wipes the per-session and per-IP counters, the verified set, and every visitor's cart and conversation. The dollar caps hold, because the ledger is on disk.
- I could not confirm which process the kernel would choose to kill.
- **Fix:** when hosted, a process-wide cap on concurrent turns that answers a structured `rate_limited` or `busy` refusal.

**N6. Informational: `app:8000` is reachable from `hosted-proxy` and `db` as well as `web`.** `compose.hosted.yml:95, 106-110`; pinned by `test_h1_infra.py:1697`. The gateway listens on 0.0.0.0 and trusts `CF-Connecting-IP` from any peer. This matters only after `hosted-proxy` or `db` is already compromised. Worth stating in decision 0030, since the brief said "app from web only".

**N7. Informational: `app-out` egress allows any destination, not just siteverify.** `compose.hosted.yml:110, 156`. The cloud metadata endpoint 169.254.169.254 is included. **Fix:** a host `DOCKER-USER` rule that drops 169.254.169.254 from the `app-out` bridge.

**N8. Informational: side effects of the L3 identity change.** `handoff.py:243-247`; `services/backend/src/northwind_backend/handoff.py:531-534, 609`. A hosted signed-in visitor's handoff is now a `session` identity. So:
- It counts against the 800 anonymous places.
- `_owned_order` no longer attaches the visitor's order. That fails closed and is consistent with hard rule 7.
- The case summary calls the visitor an "anonymous session".

Worth listing in decision 0030's known limits.

**N9. Informational: `refused_shape` checks the path after `split_test_prefix`.** `proxy.py:235, 288-291`. A request to `/_t/x/v1/messages` passes the shape check, whereas the runner refuses any prefix. The forwarded URL is still exactly `/v1/messages`, so this is a difference from the runner, not a bypass. **Fix (stricter):** refuse a test prefix on the live path.

**N10. Informational: `raise_flag` does not fsync the file or the store directory.** `proxy.py:145-157`. A power loss right after a leak could lose both the flag and the in-memory latch. **Fix:** fsync the directory after creating the flag.

**N11. Informational, UX: two handoff cases the portal does not handle well.**
- After the 04:00 restart (new sessions, empty verified set), a page that is still open has `checked` true, so "Talk to a person" is enabled. The handoff then gets 403 `turnstile_required`, and `startHandoff` does not bring the widget back (`Chat.tsx:253-273`). The next chat message recovers it.
- A session that has used its 20 messages can no longer reach a person.

### Earlier findings: closed or not
- **Closed:** M1, M2, L1, L4, L8.
- **Closed as reported, with a residual:** L2 (N4), L5 (N2), L6 (N5, unconfirmed), L7 (N3).
- **L3:** closed for the handoff identity; the logged parts stay in decision 0030's known limits (see N8).
- **L9:** still the user's to weigh.
- **L10:** still logged.

### Checked, no findings
- **Rule 1:** the handoff runs the card check before the new length cap, as chat does. No new log line or envelope carries text.
- **Rule 2:** not applicable to this change.
- **Rule 3:** no data change; L9 is still open for the user.
- **Rule 4:** the key stays in `hosted-proxy` alone. The stack refuses `ANTHROPIC_*` names and `sk-ant-` values. Logs carry only outcome words and exception class names. For the Turnstile split, see N3.
- **Rule 5:** not applicable to this change.
- **Rule 6:** no prompt, tool or scoping change. Handoff turns are still untrusted.
- **Rule 7:** a hosted handoff no longer shares one identity across visitors (stricter).
- **Rule 8:** not applicable to this change; no tool scoping changed.
- **Rule 9:** the handoff stays idempotent per identity, which is now per session when hosted.
- **Rule 10:** the new 403 and 429 answers and `refused_shape` use the structured envelope with `code`.
- **Rule 11:** the handoff notices still disclose the AI. `Chat.tsx` changes only the button's `disabled`.
- **Child processes get the placeholder only:** `llm.child_env` is unchanged, and the stack now also refuses any `ANTHROPIC_` variable.
- **The Makefile does not export the key:** the Makefile is not in this diff.
- **No key in CI secrets, CI runs in replay:** `.github` is not in this diff.
- **The key file is never copied into a worktree:** it stays in `/etc/northwind` and is still excluded from images.
- **Budget caps enforced, not raised:**
  - The hosted caps are still $5 a day and $20 in total, and the dev and runner caps are untouched.
  - `refused_shape` adds an 8,192 `max_tokens` ceiling, which is stricter.
  - Two tests had only their input lowered (64,000 → 8,000 and 50,000 → 8,000). Their assertions are unchanged, and the triage discloses it.
- **Cassettes still covered by the scanner:** the scanner and cassettes are not in this diff, and the hosted proxy still never writes a cassette.
- **Process note:** this diff edits `CLAUDE.md`, which is on the control surface. The edit is a one-line spend clarification and weakens nothing. It will appear in `make ship`'s control-surface list.
