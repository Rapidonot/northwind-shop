# H-1 security-reviewer report (verbatim)

Reviewed: `/private/tmp/claude-503/northwind-sec-H-1.diff`, the staged row diff against base `4652a0e` (62 files,
+6,136/−34), 2026-12-04. Saved unedited below; the triage and fixes follow in `2026-12-04-H-1-security-triage.md`.

---

## Security review of H-1 (hosted live demo), diff `/private/tmp/claude-503/northwind-sec-H-1.diff` (base 4652a0e)

There are no critical or high findings and no hard rule is broken. I found 2 mediums, both spend-control gaps, plus lows. The ledger itself is sound. What is missing is everything around it: who can reach the proxy, what the proxy forwards, and which route can start a live call without passing Turnstile.

I read every changed source file in full in the working tree, along with `CLAUDE.md` "Hard rules", decision 0001, decision 0030, the runbook, and the runner gate and pricing code the hosted proxy imports. Nothing in the diff, docs or reviews tried to steer this review.

### Findings

**M1. Medium: the hosted proxy is reachable from containers other than `app`, and it forwards request bodies the runner would refuse. Server-tool fees are not covered by the ledger.** Decision 0001 §3 spend guard; decision 0030 §1/§10. Not unsafe as deployed, but it leaves one failure point.
- `infra/hosting/compose.hosted.yml:25-111` declares no `networks:`, so `db`, `hosted-proxy`, `app`, `web` and `cloudflared` all share the default network.
  - `web` and `cloudflared` (`cloudflare/cloudflared:latest`, not pinned) can reach `hosted-proxy:8790`, `app:8000` and `db:5432`.
  - The docstring at `services/hosting/src/northwind_hosting/__main__.py:3-4` says "only the gateway, on the compose network, can reach it". That is not true.
- The proxy's only credential check is the placeholder `northwind-proxy-placeholder`, and that string is public in the repo (`proxy.py:177`).
- `HostedProxy._live` (`proxy.py:215-233`) checks only the path, that the body is a dict, `inference_geo`, the model's price and that `max_tokens` is an int. It has none of the runner's `RunnerGate.refuse` checks (`runner.py:406-445`):
  - client tools only ("a server tool bills and acts outside the reservation")
  - the beta allowlist (only fallback betas are refused here)
  - the model allowlist and `max_tokens` ceiling
  - the field and settings allowlists
  - `MAX_BODY_BYTES`, the query allowlist and ASCII-only headers
- `cost_usd` prices tokens only. Web search, web fetch and code-execution fees are neither reserved nor settled.
- **How it fails:** the runbook's Public Hostname is one dashboard field (`runbook:73`). If it is mis-set to `hosted-proxy:8790` or `app:8000`, or the unpinned cloudflared image is compromised, anyone can POST `/v1/messages` with the placeholder, small `max_tokens` and `tools:[{"type":"web_search_…","max_uses":…}]`.
  - The ledger reserves and settles only the token cost.
  - The real bill is bounded only by the Anthropic workspace limit, which sits outside the code.
  - The same access lets anyone forge `CF-Connecting-IP` to `app:8000` and read Postgres.
- **Fix:**
  - Split the compose networks: cloudflared+web; web+app; app+hosted-proxy (`internal: true`, plus a separate egress network for hosted-proxy only); app+db (`internal: true`).
  - Bring the runner's request-shape checks into the hosted proxy (everything except the window and claim parts).
  - Correct the `__main__` docstring.

**M2. Medium: `POST /api/handoff` starts a live Care run without Turnstile and outside the per-IP daily message limit.** Decision 0030 §5/§6. The ledger still bounds the dollars.
- `services/gateway/src/northwind_gateway/hosted.py:303-309`: the handoff path gets only the per-session write limit (30 a minute). Turnstile and the session/IP message counts apply only to `CHAT_PATH`.
- `handoff.py:244-256`: each new anonymous identity (one per session) opens a handoff and runs Care, which misses replay (decision 0030 "Known limits") and so goes live.
- Turns are 10 × 2,000 characters (`handoff.py:64,96`). The hosted 500-character cap does not apply to them.
- **How it fails:** a script with no browser and no Turnstile solve can, from each IP:
  - get a cookie (`GET /api/products`), then `POST /api/handoff` with 20 KB of text, 30 sessions an hour;
  - rotate IPv6 addresses (see L2) to reach `MAX_SESSION_HANDOFFS` = 800 Care runs per process lifetime;
  - drain the $5 daily cap, so the demo rests for everyone until 00:00 UTC;
  - fill the 800 anonymous handoff places, so real visitors get "can't reach a person" until 04:00.
- **Fix:** when hosted:
  - require `state.is_verified(session)` on `POST /api/handoff`;
  - count a handoff against the session and IP message budgets;
  - apply the hosted character cap to the handoff turns.

**L1. Low: the key-leak scan uses fragments of the whole key, and the latch is held in memory only.** Hard rule 4; decision 0030 §3.
- `proxy.py:83-87` calls `key_fragments(key)`. The runner deliberately calls `key_fragments(secret_part(key))` (`runner.py:156-161`). The reason is that a fragment overlapping the public `sk-ant-api03-` prefix has only 3 secret characters, which makes it a guessing oracle and a trivial false positive.
- **How it fails:**
  - A visitor gets the model to print many `sk-ant-api03-XYZ` strings. A hit latches live off and forces a key rotation (DoS), and also confirms 3 key characters.
  - `_latched_off` (`proxy.py:295`) lives only in memory. A hosted-proxy restart (crash, `restart: unless-stopped`, host reboot) turns live back on with a key the proxy flagged as exposed, before the operator has rotated it.
- **Fix:** use `secret_part(key)`. On `blocked-key`, also create `HOSTED_LIVE_OFF` in the store directory, failing closed if that write fails.

**L2. Low: per-IP limits use the full IPv6 address.** Decision 0030 §5. `hosted.py:243-244,289,340`.
- **How it fails:** a single /64 gives 2^64 addresses, so the per-IP limits (40 a day, sessions an hour, staff reads a minute) and the Cloudflare per-IP rule are easy to get around. It also lets anyone fill each `Counter` to `MAX_TRACKED` and evict older entries. What remains is the per-session Turnstile check and the ledger.
- **Fix:** key IPv6 clients by their /64.

**L3. Low: on hosted, some per-shopper state is shared across sessions.** Decision 0030 §8.
- `checkout.py:593,659`: `desk.paid` is keyed by `(shopper, idempotency_key)`. A visitor who knew another visitor's key and digest would get that visitor's stored pay response. The keys are random, so this is unlikely.
- `checkout.py:345`: `MAX_ORDERS_PER_SHOPPER` = 200 is shared. With 30 writes a minute, one session can use it up in under 7 minutes, so nobody can check out until 04:00. This is documented as a known limit.
- `handoff.py:236`: every signed-in visitor shares `Identity("shopper", demo)`. Only the first one's handoff, restored from the journal, ever builds a case.
- **Fix:** when hosted, key `paid`, the order count and the signed-in handoff identity by session as well.

**L4. Low: some ledger and upstream errors are not mapped.** Decision 0001 spend guard; hard rule 10 envelope.
- `ledger.py:123-128`: an `OSError` from `os.write` or `os.fsync` (for example ENOSPC) is not turned into `LedgerUnavailable`.
- `proxy.py:272-284`: only `httpx.HTTPError` is caught, so something like a `UnicodeEncodeError` in `build_request` is not.
- **What happens:** a bare 500 instead of the structured envelope, and no latch after a failed settle. Spend still fails closed, because the reserve line is written before any upstream call.
- **Fix:** map `OSError` to `LedgerUnavailable` and latch; catch every exception in `_send` and settle at the worst case.

**L5. Low: `/api/demo-status` is unlimited, and each request takes the ledger lock.**
- `hosted.py:60,349-369` opens a new client to `/_northwind/hosted` on every request.
- `proxy.py:171-173` → `live_now()` → `ledger.check()` takes the `flock` and parses the whole ledger.
- **How it fails:** a flood (the Cloudflare rule covers only `/api/chat`) contends with `reserve` and `settle`. This affects availability only.
- **Fix:** cache the status for a few seconds in the gateway, or limit the route per IP.

**L6. Low, unconfirmed: no request body limit and no memory or process limits.**
- `Caddyfile:19-24` has no `request_body max_size`.
- `compose.hosted.yml` has no `mem_limit` or `pids_limit`.
- **How it fails:** large bodies or many concurrent CLI subprocesses could exhaust the VM. Any child crash restarts `app` and resets the in-memory limits (`stack.py:122-131`). I could not confirm that a visitor can actually crash a child.

**L7. Low: env scoping in the app container.** Hard rule 4 / least privilege.
- `stack.py:66-75` gives `TURNSTILE_SECRET_KEY` and `DATABASE_URL` (with the password) to all four MCP servers.
- It refuses `NORTHWIND_HOSTED_API_KEY` only by that exact name, not `ANTHROPIC_API_KEY` or any `sk-ant-` value.
- **Fix:** give each child only the variables it needs, and refuse any `ANTHROPIC_*` variable or `sk-ant-` value as well.

**L8. Low, process/docs.**
- `proxy.py:171` adds a second route answered before the credential check (`/_northwind/hosted`). Decision 0001's 2026-12-03 amendment allows exactly one (`/_northwind/mode`), and decision 0030 does not record this exception.
- `CLAUDE.md` still says only `make record`, `make eval-live` and `make enrich` spend API credit.
- `__main__.py:20` uses `basicConfig(level=INFO)`, so httpx may log an `HTTP Request: POST https://api.anthropic.com/v1/messages…` line. That contradicts "no request line" (decision 0030 §1). It contains no visitor text. Unconfirmed for `httpx2`.

**L9. Low, informational (hard rule 3): visitor text is stored and shown publicly.** On a public site, what real visitors type is written to `demo-store` (lifetime history) and shown on the public staff console. This is the user's recorded decision (0029, 0030 §11) and a notice is shown. I flag it only because hard rule 3 says no real customer data anywhere.

**L10. Low: image provenance and server privileges.**
- Images are not pinned by digest; this is a documented known limit. It matters more because of M1.
- `northwind-reset.service:11` runs as `northwind`, which is in the docker group and so root-equivalent. Acceptable as a runbook choice.

### Checked, no findings

**Hard rules**
- **Rule 1:** `chat.py:123-128` runs the card check before the length cap; both refuse before the model, and `MessageTooLong` holds only the cap. The handoff card check is unchanged.
- **Rule 2:** not applicable to this change.
- **Rule 3:** synthetic data is unchanged; see L9.
- **Rule 4:**
  - The key is read only through `environ_key` in the hosted-proxy container (`env_file` scoped to that service only).
  - It is never in a response: upstream headers are dropped, and errors carry only the exception class name.
  - It is never in a log, image (`.dockerignore` excludes env files, `*.key`, `secrets` and `.git`) or compose file.
  - The app container refuses it.
  - `.dockerignore`'s `.llm-proxy-log` pattern is root-only, which is fine because builds run from a clean clone on the server.
- **Rule 5:** not applicable to this change.
- **Rule 6:** `turn.py` only adds the `resting` code, matched on `is_error` results only. No tools, prompts or scoping changed.
- **Rule 7:** not applicable to this change. Replay serves only exact-hash hits.
- **Rule 8:** no tool scoping changed.
- **Rule 9:** not applicable to this change. No new state-changing tools.
- **Rule 10:** gateway refusals in `hosted.py:253-260` carry `isError`, `errorCategory`, `isRetryable`, `message` and `code`; the proxy uses `error_response`. See L4 for the exceptions.
- **Rule 11:** the resting text keeps the AI disclosure, and `AiDisclosure.test.tsx` covers the new code.

**Decision 0001 key and spend items**
- Child processes get the placeholder only: `llm.child_env` is unchanged, and the app container cannot hold the key.
- The Makefile does not export the key: the Makefile is not in this diff.
- No key goes into CI secrets and CI runs in replay: `.github` is not touched.
- The key file is never copied into a worktree: it lives in `/etc/northwind`, outside the repo, and is excluded from images.
- Budget caps: dev and runner caps are unchanged. The hosted caps ($5 a day, $20 in total) are new user picks, checked as finite and non-negative, with compose defaults matching.
- Cassettes are still covered by the scanner: the scanner is unchanged, and the hosted proxy never writes a cassette (`CassetteStore.put` is never called, and `/app` is root-owned and read-only for uid 10001).

**Ledger and proxy spend logic**
- Admit and reserve are one step under a thread lock plus `flock`.
- `O_NOFOLLOW`, and no `O_CREAT`.
- A missing, malformed or non-finite ledger reads as live off.
- Errors, cut-offs and non-200 responses keep the worst case.
- The daily window is by UTC reservation date; the total cap is checked too.
- Oversized `max_tokens` or body leads to `CapReached`; an int overflow is a 500 with no spend.
- The response is buffered at most 8 MB and scanned before it is sent on.
- `trust_env=False`.
- Flag file: an error checking it, or a symlink, means off.
- Startup refuses without `HOSTED=1`, with `LLM_MODE=record`, or with the ledger or store inside a checkout.
- `access_log=False`.

**Gateway**
- Exactly one `CF-Connecting-IP`, with no comma.
- Turnstile fails closed: no secret, non-200, an exception, or anything but literal `success: true`; tokens are at most 2,048 characters.
- Session and IP message counts are taken together under `chat_lock`, with the session count given back if the IP count fails.
- Counters are bounded at 100,000 keys.
- Staff reads are limited per IP.
- `serve.py` pins one worker with `proxy_headers=False`.

**Session isolation**
- Demo orders are keyed by (shopper, session) when hosted (`demo_orders.py`, `orders.py:154`, `checkout.py:361-372,674`).
- Carts are per (session, region) in mcp-catalog; conversations are per session.
- The shopper cookie is bound to the session; cookies are `Secure` when hosted.
- The staff console shows everyone's activity, by design (decision 0029).

**Portal**
- Refusal text is shown only when it is a string, rendered as text.
- `code` is allow-listed.
- The site key must match `^[0-9A-Za-z_-]{1,100}$`.
- The Turnstile script comes from one fixed origin, and the token is used once.

**Caddy**
- The CSP allows only `challenges.cloudflare.com` for scripts and frames, `frame-ancestors 'none'`, `nosniff`, `X-Frame-Options DENY`, the admin API off, and `/api` not buffered.

**Infra**
- No published ports.
- `cap_drop ALL` and `no-new-privileges` on four services.
- Non-root uid 10001; volume ownership is set in the image.
- `app` does not mount `hosted-state`; the ledger is initialised as uid 10001.
- `uv sync --frozen` and pnpm `--frozen-lockfile`.
- The reset unit restarts `app` only.

Files referenced: `infra/hosting/compose.hosted.yml`, `services/hosting/src/northwind_hosting/proxy.py`, `services/hosting/src/northwind_hosting/ledger.py`, `services/hosting/src/northwind_hosting/__main__.py`, `services/hosting/src/northwind_hosting/stack.py`, `services/gateway/src/northwind_gateway/hosted.py`, `services/gateway/src/northwind_gateway/handoff.py`, `services/gateway/src/northwind_gateway/checkout.py`, `services/llm-replay/src/northwind_llm_replay/runner.py`, `infra/hosting/Caddyfile`, `infra/hosting/northwind-reset.service`.
