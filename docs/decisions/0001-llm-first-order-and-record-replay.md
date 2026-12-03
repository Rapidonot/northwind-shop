# 0001: LLM-first delivery order and LLM record/replay

- Status: accepted
- Date: 2026-11-03
- Deviates from: PRD §9 (phase order P0 → P7)

## Context

The lab has $100 of Claude API credit that expires around 2026-11-24, about three weeks out.
PRD §9 runs the phases in order: data and RAG, portal and assistant, backend crew, payments,
A2A, hardening. In that order most LLM-dependent work (the backend crew in P3, the adversarial
suite in P6) would start after the credits are gone. Without API access afterwards, any test or
eval that calls Claude would also stop passing.

## Decision

1. **Order by LLM dependency, not by PRD phase.** Everything that calls Claude (Shopper
   Assistant, eval judge, RAG-02 enrichment, RAG-04 query understanding, backend crew) is
   scheduled as early as its dependencies allow. Payments (P4), A2A (P5) and hardening (P6) come
   after. Tier A is what must finish by Nov 19; RECORD-ALL runs Nov 20–22 whatever the state of
   the rest; Tier B is done live only if time is left. The order lives in PROGRESS.md.
2. **Model input is frozen before the big recording.** Non-LLM changes that alter what the model
   sees (RAG-03 hybrid retrieval, RAG-11 access filtering, the move to MCP tools) are done inside
   the window, because they would otherwise invalidate recordings made earlier.
3. **One record/replay layer for every LLM call (FOUND-2).** A local proxy speaking the
   Messages API sits behind `ANTHROPIC_BASE_URL`. The Agent SDK's CLI subprocess and every
   direct `anthropic` client are built through one factory that points at it.
   - Modes: `LLM_MODE=replay` (default, forced in CI), `record`, `live`. A `scripted_llm` pytest
     fixture serves canned responses for plumbing tests that need no cassette.
   - Matching: sha256 of the canonical request JSON after scrubbing volatile values (metadata,
     timestamps, UUIDs, paths, session and idempotency IDs). A miss fails and prints a diff against
     the nearest recorded request. `LLM_REPLAY_MATCH=sequence` serves recordings by test ID and
     order; it is for plumbing tests after expiry only and marks results stale.
   - Cassettes: plain JSON under `cassettes/<suite>/`. Only content-type, anthropic-version and
     anthropic-beta headers are stored. A scanner fails the build on API-key patterns or
     Luhn-valid PANs (hard rules 1 and 4).
   - Spend guard: the proxy prices every live response from `usage`, appends it to a gitignored
     ledger, and refuses upstream calls past `LLM_BUDGET_USD` (default 90) or `LLM_RUN_BUDGET_USD`.
   - No API key goes into the CI secret store, so CI cannot spend.
4. **Time-box.** The FOUND-2 spike (does the Agent SDK CLI honour `ANTHROPIC_BASE_URL`, and do
   identical runs produce identical scrubbed requests?) gets at most one day. If the requests are
   not stable by then, the Agent SDK is recorded at its message-stream level instead, and the
   proxy stays for the direct SDK clients. FOUND-2 gets at most three days in total.
5. **Judge model:** Sonnet 5.5.
6. **Budget checkpoint.** After the first 20 live calls, measured costs from the ledger replace
   the estimates in PROGRESS.md. If the projected total exceeds $90, live calls stop until the
   user agrees on cuts.

## Consequences

- After the credits expire, replay proves that **unchanged** LLM behaviour still passes.
  Changing a prompt, tool schema, retrieval output or model ID turns the affected cassettes into
  misses, and re-recording them needs API access. Those evals are reported as stale, not as passed.
- Retrieval metrics (recall@k, MRR) stay live because embeddings are local (fastembed).
- Backend-crew tests run on deterministic port fakes (payment, fraud, carrier). When the real
  adapters arrive in P4/P5, PAY-01's shared contract suite shows they behave like the fakes, so
  the recorded crew behaviour stays valid.
- Gate 1 is passed later, in Window B, on replayed answers plus live retrieval metrics.
- A2A-05 is handled by decision 0002.
- `make test`, `make ci` and `make eval-gate` run in replay. `make record` and `make eval-live`
  are the only targets that spend.

## Resolution 2026-11-04: billing route (open item closed)

Decided by the user before the first live call:

- **Claude Code development sessions** (the interactive tool used to build the lab) are billed to
  the user's **Max 5x subscription**. They are not covered by the $100 API credit, the proxy
  ledger or `LLM_BUDGET_USD`.
- **The $100 API credit is for the app's runtime calls only**: the Agent SDK's `claude` CLI
  subprocess and every direct `anthropic` client. Every one of these goes through the FOUND-2
  proxy, so the ledger and `LLM_BUDGET_USD` cover all of that spend.
- So a runtime call can never land on the subscription: the CLI subprocess gets a child
  environment built from scratch, with a placeholder `ANTHROPIC_API_KEY`, an isolated
  `CLAUDE_CONFIG_DIR` and no inherited `ANTHROPIC_*` / `CLAUDE_CODE_*` / `CLAUDECODE*` variables.
  The proxy rejects any request whose only credential is not exactly that placeholder (as
  `x-api-key` or `Authorization: Bearer`), and only the proxy holds the real key. It reads the key from `.env` with
  `dotenv_values` and never exports it to the environment. A client that bypassed the proxy would
  present the placeholder to Anthropic and get a 401, so it fails closed and spends nothing.
- The Makefile no longer exports `ANTHROPIC_API_KEY` into recipe environments.

## Resolution 2026-11-04: spike result (gate passed: proxy path)

The FOUND-2 spike (`services/llm-replay/SPIKE.md`, live spend $0.000363) showed:
- The Agent SDK's bundled CLI (2.1.318 in `claude-agent-sdk==0.2.178`) sends every request to
  `ANTHROPIC_BASE_URL`, one `POST /v1/messages?beta=true` per query, with no other egress when
  nonessential traffic is off.
- Identical runs differ only in `metadata.user_id`. That is the only scrub rule.
- No date, OS, username or path appears in request bodies (`--bare`, custom system prompt).
- Cassettes recorded on macOS replay on Linux.

So §4's fallback (message-stream recording) is not used: every call goes through the proxy.
Two details changed from §3:
- `anthropic` 2.x sends an API key as `Authorization: Bearer`. The proxy accepts exactly one
  credential, and it must be the placeholder, in either form.
- The CLI's default `max_tokens` is 128000. The factory always sets it (default 8192), because
  worst-case reservations are priced at `max_tokens`.

## Amendment 2026-11-04: parallel git worktrees (user addendum to FOUND-2)

The build uses parallel git worktrees, so local LLM state is shared or derived, not per checkout:
- **Ledger:** one file outside the repo, `LLM_LEDGER_PATH` (default `~/.northwind/ledger.jsonl`),
  with a file lock. Budget reservations happen under the lock, so worktrees cannot jointly exceed
  `LLM_BUDGET_USD`. This replaces "a gitignored ledger" in §3.
- **Key:** the proxy reads one fixed file, `LLM_ENV_FILE` (default the main checkout's `.env`,
  found from git's common dir). `.env` is never copied into worktrees, and `make setup` does not
  create one in a linked worktree.
- **Dev proxy port:** per worktree, `LLM_PROXY_PORT` (default derived from the worktree path),
  never a fixed port. Tests use random ports.

## Amendment: tool results in `tool_use` order (row #16, the user, 2026-11-23)

The proxy now rewrites one thing in a model request: the order of `tool_result` blocks.
- **Why.** The Claude CLI runs read-only tools in parallel and appends their results in the order they finish,
  so the same turn could produce two request bodies, and a replay could miss on timing (EV-165 in the W5
  rescore, and #12's flaky smoke test). Evidence: `docs/reviews/2026-11-23-16-tool-order-probe.txt`. No
  assistant-side lever fixed it without changing a control or a contract.
- **What the proxy does.** Straight after it parses a body, it puts each user message's tool results into the
  order of the preceding assistant message's `tool_use` blocks, in the slots tool results already hold
  (`northwind_llm_replay.tool_order`).
  - If that changed anything, the re-serialized bytes are what every later step sees: scrub, match key, log,
    the runner gate's checks, the ledger's worst-case reservation, the leak scan and the upstream request.
  - Otherwise the original bytes are used untouched.
- **Effect on recordings.** Recordings made in `tool_use` order keep their keys, and a test holds that every
  committed cassette is in that order. The one recording that was not (EV-165 seq 1) is re-recorded in #16's W6.
- **Miss reports.** `miss_diff` compares a miss with the same test's cassettes first, so it is reported in
  seconds rather than minutes.

## Amendment 2026-12-03 (OPS-1 part 2, decision 0029 §13): one read-only route before the credential check

The rule above ("the proxy rejects any request whose only credential is not exactly that placeholder") has one
exception: `GET /_northwind/mode` answers `{"mode": …}` before the credential check. It reads only the proxy's own
mode, and loads no key, writes no ledger line, log line or cassette, and makes no upstream call; any other method or
path still needs the placeholder. The gateway asks it once per traced chat or handoff, so the staff console can say
whether that trace's calls were live or replayed. Details and its tests: decision 0029 §13,
`services/llm-replay/tests/test_ops1p2_mode.py`.

## Open items

None.
