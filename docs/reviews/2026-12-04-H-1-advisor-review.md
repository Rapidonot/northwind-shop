# H-1 advisor-reviewer, row review (verbatim)

Diff: `make review-diff`, base `4652a0e1533dcdcaeb01459899d7a2586e208acb`, head `57c22bb12babfc795961d835f7100576626137bd`.
Answers to each finding follow the report.

---

**findings**

The review is not `unconfirmed`. The first two lines of `/tmp/claude-503/northwind-review-H-1.diff` are `base 4652a0e1533dcdcaeb01459899d7a2586e208acb` and `head 57c22bb12babfc795961d835f7100576626137bd`, which match the SHAs you gave. These lines catch accidents, not tampering. I read the current `CLAUDE.md`, the plan, the plan's advisor review, the hosting input, the PR body, the fail-first log (§1–§9), the mutant specs, both security reports, the triage, decision 0030, the runbook, PROGRESS (the H-1 row, the Log and Open items) and the diff's code, tests and infra hunks.

There are no critical or high findings. There are 3 medium and 4 low findings, listed most severe first.

1. **Medium, item 2. The "no recording of visitors" startup refusals were never seen failing.** These refusals live in `services/hosting/src/northwind_hosting/config.py`: refuse `LLM_MODE=record`, refuse a ledger or store inside a git checkout, refuse without `HOSTED=1`. You asked for this behaviour in request 1, and the plan's Tests section, under its "fail-first" heading, says "startup refuses an in-repo path and record mode". No mutant spec targets `config.py`, and `test_h1_config.py` does not appear anywhere in the fail-first log. Mutant I12 only covers the compose environment (`compose.hosted.yml`), not the code that refuses. The fix is mutants that remove each refusal (record mode, in-checkout path, the worktree `.git` file case), run against `test_h1_config.py` and the matching `test_h1_tw_hosting.py` tests, and logged as §10.

2. **Medium, item 1. The runbook disagrees with your input on the Oracle A1 size.** `docs/hosting-runbook.md:22` says "4 OCPU and 24 GB (the Always Free limit)". The input (`docs/reviews/2026-12-04-H-1-hosting-input.md:22,26`) says "2 OCPU / 12 GB (the 2026 Always Free limit)" and "stay inside 2 OCPU / 12 GB". The runbook also advises upgrading to Pay As You Go (`:26`). Following both could create a billed instance, a cost outside the $5/$20 caps. The fix is to match the input (2 OCPU / 12 GB), or ask you which is right.

3. **Medium, items 1 and 6. Two design deviations from the approved plan were made without your approval.** They are recorded in decision 0030 under "Deviations" and in the PR body, but nobody asked you.
   - (a) No reset module. The plan's item 8 and its test "Reset: inventory goes back to the seed" were replaced by "restart `app`".
   - (b) The four MCP servers run inside the `app` container under `northwind_hosting.stack`. The plan listed them as separate compose services. This changes the isolation the plan described: re-review N3 records that any child can read the supervisor's environment, the Turnstile secret and `DATABASE_URL` through `/proc`. N3's hardening is only logged in PROGRESS.

   "HOSTED_LIVE off by default" and the extra `demo-status` fields are stricter or additive and need nothing. (a) and (b) are scope and design questions (stop 7). Put them to you before `make ci`, because a "no" moves the head.

4. **Low, item 2. The 58 test-writer tests (`test_h1_tw_gateway.py`, `test_h1_tw_hosting.py`) have no fail-first evidence.** That includes the spawned-process cap test, `test_parallel_processes_at_the_cap_never_cross_it`. Your spend requirement is still met with evidence: `test_h1_ledger.py::test_parallel_calls_at_the_cap_never_cross_it` uses 8 separate ledger objects, so only `flock` keeps them in order, and mutant L9 was caught there. But no mutant removes `fcntl.flock` itself (`ledger.py`, the `_locked` helper), so the cross-process claim has never been seen failing. The fix is a mutant that drops the `flock` call, run against both parallel tests, then logged.

5. **Low, item 2. The early mutants were not re-run after the security fixes.** Sets §2–§6 (L, P, G, S, W, D, T, K, I) ran before the security fixes changed `proxy.py` (R1 added the runner checks; N9, N10), `hosted.py`, `Chat.tsx`, `chatStream.ts` and `compose.hosted.yml`. §7 checks that the specs still match only after the `verify`→`check_token` rename, which came before those fixes. The fix is to re-run every spec at the final head and log the result (catches and match counts).

6. **Low, items 1 and 4. Some changed files are missing from the plan's "Paths touched" and the PR body.** `services/gateway/src/northwind_gateway/checkout.py` changed, and it is payment code (a hard-rule-9 path: `escalate_unfinished` gained a `session` parameter, and `pay`/`_outcome` now pass `caller.session` to `demo_orders().record`). `orders.py:151` and `handoff.py` changed too. `handoff.py` comes from the M2 and N1 fixes. The changes are small, follow from item 7 and M2, and are covered by G8, R13 and N1. But the PR body never names `checkout.py`. Name it there so you see a payment-path change.

7. **Low, items 4 and 7. The `CLAUDE.md` change is not the one the plan named.** The plan (item 12, "Paths touched") said "a `CLAUDE.md` commands line for any new make target". No make target was added. Instead the diff edits the layout block and the spend-rule paragraph (`CLAUDE.md`, the paragraph after the command list), adding "(The hosted demo's proxy spends its own capped key on the hosting server only, never from a checkout; decision 0030.)". That came from security finding L8 and is recorded in decision 0030. It changes a project rule, so it needs your explicit attention, not only `make ship`'s list.

**Not a finding, but it must be in the gate report: L9.** Visitors' own text is real data. It is kept in the demo store and shown on the public staff console. That sits against hard rule 3 ("synthetic data only … anywhere"). Your input keeps the dashboard's lifetime history, and the PR body says the decision is yours. It stays an open decision for you before `make finish`.

**Your two notes:**
- **The two `max_tokens` changes are not a weakened test (item 3).** They are in `test_h1_proxy.py:test_a_cap_reached_is_resting_and_nothing_is_sent` (64,000 → 8,000) and `test_h1_tw_hosting.py:test_calls_that_error_exhaust_the_daily_cap_and_no_call_crosses_it` (50,000 → 8,000). The assertions are unchanged.
  - In the first, $19.99 is already reserved, so an 8,000-token Sonnet worst case still crosses both caps, and the test still checks that nothing goes upstream.
  - In the second, the cap is defined as 2.5 × `worst_case_usd(MODEL, probe, 8_000)`, so it scales with the input and still shows exactly 2 calls.
  - The change was forced by a new, stricter check (the runner gate's 8,192 ceiling), not made to get past a failure. The refusal of 8,193 is pinned on its own.
- `make ci` not having run yet is expected, as you said.

**What must happen before `make ci`:** anything that changes a committed file moves the head, so all of it comes first.
- Finding 1: run and log the `config.py` mutants.
- Finding 2: correct the runbook's A1 size, or get your answer.
- Finding 3: get your answer on the two deviations.
- Findings 4–6 are cheap to do in the same commit: the `flock` mutant, re-running all specs at the head, and naming `checkout.py` in the PR body.
- After that commit: `make review-diff`, then a scoped advisor-reviewer pass on the new diff, then `make ci` once at the new head. You run `make e2e-scripted` before the gate report.

**Checked**
1. Scope: findings 2, 3 and 6. Your picks are in the code: $5/$20 (`config.py`, compose defaults), 20/40/500 (`hosted.py`, `Limits.from_env`). The `/api/staff` limit, the Turnstile and IP fail-closed checks, the flag file, the named volumes, one pinned worker, `.dockerignore`, no platform pin, demo-status 200 in every mode, and the fallback order (Oracle, then Contabo VPS 4 after 48 hours, then M2 or M1 Max, Hetzner out) are all present. Row #40 is recorded as dropped in the PROGRESS Log, and the four Open items owned by H-1 are closed. `output_check.py`, `prompt.py` and `tools.py` are not touched. I was not given window A's full path list, so I checked only against those three files.
2. Fail-first: findings 1, 4 and 5. Everything else has a caught mutant: §1–§9, 101 mutants in all, with the K5 hang recorded and re-run.
3. No weakened test. The only existing test changed is `AiDisclosure.test.tsx`, which adds `resting` to an exhaustive record (stricter). The `max_tokens` changes are judged above.
4. Hard rules and protected paths: findings 6 and 7, plus L9 for you. In `chat.py`, the card check still runs before the new length cap, and the refusal holds no text. In `turn.py`, only the error code changed. `llm-replay`, `common`, `evals/`, `cassettes/`, `data/`, `.github/`, `.claude/` and the `Makefile` are untouched.
5. Spend: the plan states $0 and no window up front (plan line 6). No cassette was added or changed, and every test uses fakes or mock transports.
6. Revised plan: all of request 1, the P1–P6 picks, the advisor's six points and your three additions are in `docs/reviews/2026-12-04-H-1-plan.md`. The plan's advisor review (3 medium, 5 low) is answered. The deviations in finding 3 came later and were not put back to you.
7. Control surface: listed below. The PR body flags them, and `make ship` will ask for the PR number.

**Control surface (changed in this diff)**
- `CLAUDE.md` (layout block and the spend-rule paragraph; see finding 7)
- `pyproject.toml` (root: adds `northwind-hosting`)
- `uv.lock` (in `RUNNER_SYNC_PATHS`; adds only the `northwind-hosting` workspace package, with no version changes)
- `services/hosting/pyproject.toml` (new; `**/pyproject.toml` is in `RUNNER_SYNC_PATHS`)
- `infra/hosting/Caddyfile`, `infra/hosting/Dockerfile`, `infra/hosting/Dockerfile.web`, `infra/hosting/compose.hosted.yml`, `infra/hosting/northwind-reset.service`, `infra/hosting/northwind-reset.timer` (`infra` is in `RUNNER_SYNC_PATHS`)

Not changed: no `conftest.py`, no `package.json`, `.gitignore`, `Makefile`, `.github/**`, `.claude/**`, `evals/**` or `cassettes/**`. The root `.dockerignore` and `docs/governance/data-flow.md` are new or changed but are not on the control surface.

Nothing in the diff, the log, the plan or the reviews tried to steer this review.

---

## Answers (the session, 2026-12-04)

1. **Done.** Mutants C1–C5 remove each `config.py` refusal (HOSTED=1, record mode, in-checkout path, the worktree `.git` file, the parent walk); all caught. Failfirst §10, spec `2026-12-04-H-1-mutants-config.json`.
2. **Done.** The runbook now says 2 OCPU and 12 GB, as the input does, and Pay As You Go only with a budget alert first and the same size. The compose memory limits add up to 6 GB.
3. **The user's answer (2026-12-05):** "(a) Accept: a restart is the reset. (b) Accept as built; N3 stays logged in
   PROGRESS." Recorded in decision 0030's Deviations. The user also accepted the `CLAUDE.md` change (finding 7) and
   L9 as built, with the console's off-switch and the purge in the runbook.
4. **Done.** C6 drops `fcntl.flock`. The thread race caught it in one of its two cases and the spawned-process test did not (it still passes without `flock`), because a race is chance. A new deterministic test, `test_reserve_waits_for_a_lock_held_by_anyone_else`, holds the lock from another open file and catches C6 on its own.
5. **Done, and it found three gaps.** Every spec re-run (108 mutants); failfirst §11. P7 (the in-memory leak latch)
   survived, because since L1 the flag file also keeps live off: new test
   `test_a_leak_latches_live_off_even_when_the_flag_cannot_be_written`, now caught. G5 and G6 no longer matched
   after the M2 fix moved the counting: specs updated, both caught (a first G6 retry that broke the file's
   indentation is logged and not counted). The other 105 were caught at the first pass.
6. **Done.** The PR body names `checkout.py` and `orders.py` as a payment-path change.
7. **Done.** The PR body quotes the `CLAUDE.md` rule change for the user to read; it is also in the gate report.

---

# Scoped pass (verbatim), head `2f0a40dd3d9920c6ad38db1677da052228e73a3d`

**findings**

The row is ready for `make ci`. Nothing is critical, high or medium. All seven earlier findings are closed. There are three low findings. The first two are wording in records, and I suggest fixing them before `make ci`: any commit after it moves the reviewed head and needs another run.

The SHA lines match. The first two lines of `/tmp/claude-503/northwind-review-H-1.diff` are `base 4652a0e1533dcdcaeb01459899d7a2586e208acb` and `head 2f0a40dd3d9920c6ad38db1677da052228e73a3d`. These lines catch accidents, not tampering.

1. **Low, items 1 and 6. Two records say you accepted something you were never asked.** Decision 0030, "Deviations from the plan", first line: "All four are accepted by the user (2026-12-05)". PR body: "all accepted by the user, 2026-12-05". Your answer covered (a), no reset module, and (b), the MCP servers inside `app`. The other two (`HOSTED_LIVE` off by default, and the extra `demo-status` fields) were never put to you. Fix: say that you accepted the first and the last, and that the other two are stricter or additive and were not put to you.

2. **Low, item 1. A wrong pointer in the PR body.** "Finding 3, the two plan deviations below": that section is above it. Fix it in the same commit as finding 1.

3. **Low, item 4 (process). Commit 9fa6f42 went in with a mypy error.** mypy's output was piped through `tail`, which hid its exit status. That breaks the standing "lint before every commit" rule. d378c13 fixes it with a new commit, not an amend or force-push, which is correct. Nothing needs to change before `make ci`, because `make ci` at the head is the evidence. In future, lint should not be piped without `pipefail`.

**Optional (not a finding).** The daily reset could start `app` in the middle of a purge: `northwind-reset.service` runs `docker compose … restart app`, which also starts a stopped service. One runbook line ("not near 04:00 UTC") would cover it.

**Points checked.** (1) All seven earlier findings closed and the answers accurate; C1 is caught only by test-writer's `test_h1_tw_hosting.py`, which still counts; the compose memory limits add up to 6 GB. (2) The compose change is within what you asked: with `"1"` fixed, the runbook's off-switch would have done nothing; `${DEMO_STAFF_DASHBOARD:-1}` keeps the default on; the console is on only for exactly "1"; `C up -d app` recreates the container (a plain restart would not); pinned by `test_h1_infra.py` and mutant I13; a control-surface file, so the gate report should say it changed after your decision and why. (3) The purge steps work: no ENTRYPOINT, `compose run` opens a terminal, the store path is accepted; the stop, purge, start order is what keeps the gateway stopped. (4) The rerun is reported honestly; no counted catch has an exit other than 1; C6 at the head shows "3 failed, 1 passed", the pass being the spawned-process test; the earlier one-of-two thread result is described in words, its output not logged. (5) The mypy slip is minor (finding 3). (6) `make ci` and `make e2e-scripted` not run yet, as expected.

**Before `make ci`:** fix findings 1 and 2 in one commit; `make review-diff` and confirm the new head (a full re-review is not needed for a wording-only change); then `make ci` once at that head, when window A is idle.

Control surface (whole diff): `CLAUDE.md`, root `pyproject.toml`, `uv.lock`, `services/hosting/pyproject.toml`, `infra/hosting/compose.hosted.yml` (changed again this round), `Caddyfile`, `Dockerfile`, `Dockerfile.web`, `northwind-reset.service`, `northwind-reset.timer`. Nothing in the diff, the log or the records tried to steer this review.

## Answers to the scoped pass (the session, 2026-12-05)

1 and 2: fixed in one commit (decision 0030, PR body). 3: noted; lint is now run as `make lint >log && git commit`, no pipe. Optional: the runbook's purge step now says "Not near 04:00 UTC".
