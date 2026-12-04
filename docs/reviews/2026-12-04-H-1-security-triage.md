# H-1 security review: triage and fixes (2026-12-04)

Report: `2026-12-04-H-1-security-review.md` (verbatim). No critical, no high, nothing unsafe. Both mediums are in
this row's files and are fixed; a scoped re-review follows. Every fix has a mutant that reverts it, and all 20
are caught (`2026-12-04-H-1-failfirst.log` §8, spec `2026-12-04-H-1-mutants-review.json`). `llm-replay` is not
changed: the hosted proxy imports the runner's checks.

| ID | Severity | Outcome | Where | Tests |
|---|---|---|---|---|
| M1 | Medium | **Fixed.** (a) Compose networks per pair (edge, front, llm, data; all internal) plus one egress network each for cloudflared, app and hosted-proxy: only `app` reaches the proxy and the database, cloudflared reaches `web` only. (b) A live request must pass the runner gate's own checks, by import (`refused_shape`): no server tool, model or `max_tokens` outside the allow-lists, no unknown field, setting, content, beta or query, body size, one meaning, ASCII headers. (c) `__main__` docstring corrected | `compose.hosted.yml`, `proxy.py`, `__main__.py` | `test_h1_infra.py` (networks, peers), `test_h1_proxy.py` (refused shapes, beta, query, duplicate keys, ordinary request still live); R1, R2, R17, R18 |
| M2 | Medium | **Fixed.** Hosted `POST /api/handoff` needs a session that passed Turnstile (no token taken there), counts as one message against the session and IP budgets, and caps shopper turns at the hosted length (assistant turns keep 2,000). The portal's "Talk to a person" waits for a checked session | `hosted.py`, `handoff.py`, `Chat.tsx` | `test_h1_review_fixes.py`, `hosted.test.tsx`; R10–R12, R20 |
| L1 | Low | **Fixed.** The leak scan uses the key's secret part (as the runner); a leak also writes `HOSTED_LIVE_OFF`, so a restart stays off until the key is rotated (`blocked-key-noflag` if the write fails) | `proxy.py`, runbook §8 | R3, R4 |
| L2 | Low | **Fixed.** IPv6 counted by its /64 (IPv4-mapped as IPv4); a header that is not an IP address is refused; siteverify still gets the raw address | `hosted.py` | R14, R15 |
| L3 | Low | **Fixed in part.** A hosted handoff's identity is the session's, never the shared demo shopper's. **Logged, not changed:** the desk's `paid` by (shopper, key) needs another visitor's random key and digest; the 200-order cap shared until the 04:00 restart. Both in decision 0030's known limits | `handoff.py` | R13 |
| L4 | Low | **Fixed.** A ledger lock, read, write or fsync `OSError` is `LedgerUnavailable` (rest and latch); every upstream exception keeps the worst case and answers the structured 502 | `ledger.py`, `proxy.py` | R5, R6 |
| L5 | Low | **Fixed.** `/api/demo-status` caches `live` for 5 s | `hosted.py` | R16 |
| L6 | Low | **Fixed.** Caddy `request_body max_size 64KB` on `/api`; `mem_limit` and `pids_limit` on every service | `Caddyfile`, compose | R19, `test_every_service_has_memory_and_process_limits` |
| L7 | Low | **Fixed.** The app container refuses any `ANTHROPIC_` variable and any key-shaped value too; the Turnstile secret reaches the gateway child only. `DATABASE_URL` stays for all (mcp-rag and mcp-catalog need it; the DB is on an internal network with `app` only) | `stack.py` | R7–R9 |
| L8 | Low | **Fixed.** Decision 0030 records the second pre-auth route (`/_northwind/hosted`); `CLAUDE.md`'s spend line names the hosted proxy; the HTTP client's loggers are at WARNING | decision 0030, `CLAUDE.md`, `__main__.py` | — |
| L9 | Low, info | **For the user.** On a public site, what real visitors type is real data, kept in the demo store and shown on the public staff console (decisions 0029, 0030 §11; a notice is shown). Hard rule 3 says no real customer data anywhere. In the gate report | — | — |
| L10 | Low | **Logged.** Images are not pinned by digest (the runbook has the user pin them after the first pull); the reset unit's user is in the docker group (root-equivalent), a runbook choice | decision 0030 known limits | — |

Two existing tests had their *input* changed, not their assertions: `test_a_cap_reached_is_resting_and_nothing_is_sent`
(`max_tokens` 64,000 → 8,000) and `test_calls_that_error_exhaust_the_daily_cap_and_no_call_crosses_it` (50,000 →
8,000). The runner gate's ceiling (8,192) now refuses the old values before the ledger; with 8,000 both still reach
the cap and assert the same thing (resting, no upstream call, no cap crossed).
