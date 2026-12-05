# 0030: The hosted live demo: its own key and caps, limits, Turnstile, no recording (H-1)

**Date:** 2026-12-04. **Status:** built on `req/H-1-hosting` (plan `docs/reviews/2026-12-04-H-1-plan.md`, approved by
the user 2026-12-04 with the picks below, the advisor's six points and three later additions). **Amends 0005:** one
more process holds a key, the hosted proxy, on the hosting server only. The runner, its key file and its ledger are
unchanged, and `northwind_llm_replay` is unchanged (it is imported, never edited).

## Context
The user wants Northwind Shop open to the public: an Oracle A1 VM (fallbacks below) behind a named Cloudflare
Tunnel, on its own capped key, safe to leave running. Anyone can type into the chat, so every cost and every
write must be bounded, the key must stay with one process, and nothing a visitor does may be recorded into the
public repository.

## Decision
1. **A separate hosted proxy, `services/hosting` (`python -m northwind_hosting`).** Recordings first (the
   `assistant-smoke` suite by default, `HOSTED_SUITES`), at no cost, matched with `llm-replay`'s own `scrub`,
   `match_key` and `request_hash` by import. A miss calls live only if live is on; otherwise it answers the
   structured `business` error "the live demo is resting", which the assistant maps to the turn error `resting`.
   A live request must first pass the runner gate's own request checks, by import from `llm-replay`
   (`refused_shape`: POST `/v1/messages` only, body size, one meaning, the field, model, `max_tokens` ceiling,
   content, settings, client-tools-only and beta allow-lists, ASCII headers), less the window and claim parts; so
   no server tool, whose fees the ledger could not price, is ever forwarded. It never writes a cassette, a proxy
   log, a miss diff or a request line (`access_log=False`, and the HTTP client's loggers at WARNING); it logs
   only "hosted call: <outcome> cost=…". **Exception to decision 0001's 2026-12-03 amendment:** besides
   `/_northwind/mode`, a second route is answered before the credential check, `GET /_northwind/hosted`
   (`{"live": bool}`, nothing else), for the gateway's status; only the `app` container can reach the proxy.
2. **Its own ledger, spend code.** JSONL on a named volume, opened without `O_CREAT` and with `O_NOFOLLOW`, locked
   with `flock`. `reserve` admits and reserves the call's worst case (from `llm-replay`'s `worst_case_usd`) in one
   step under the lock, against a daily cap (UTC) and a total cap; open reservations count at their worst case. A
   call that errors keeps its worst case; only a 200 with complete usage settles at the priced cost. A missing,
   unreadable or malformed ledger means live is off, never "$0 spent". Caps: the user's picks P1 **$5 a day** and
   P2 **$20 in all** (`HOSTED_DAILY_CAP_USD`, `HOSTED_TOTAL_CAP_USD`).
3. **Live is off unless asked for, and can be turned off at once.** `HOSTED_LIVE=1` at start turns it on (compose
   defaults it to 0). The flag file `HOSTED_LIVE_OFF` in the state directory turns it off on the next request,
   with no restart; a flag check that errors means off. A piece of the key's secret part (the runner's scan:
   the public `sk-ant-…-` prefix is left out) seen in an upstream response latches live off, writes the
   `HOSTED_LIVE_OFF` flag so a restart stays off until the key is rotated, and answers 502 with no body passed
   through. Any upstream failure keeps the worst case and answers the structured 502; a ledger that fails to
   lock, read, write or fsync is unavailable (live off).
4. **No recording of visitors.** The proxy refuses to start without `HOSTED=1`, with `LLM_MODE=record`, or with its
   ledger or state directory inside a git checkout. The images carry no `.git` and no env file (root
   `.dockerignore`).
5. **Gateway limits, only with `HOSTED=1`** (`northwind_gateway.hosted`, an ASGI middleware inside the staff gate):
   20 messages per session (P3), 40 per IP per UTC day (P4), taken together under one lock or not at all; 500
   characters per message (P5; dev and evals keep 2,000); new sessions per IP per hour; writes per session per
   minute (closes F5's second half); `/api/staff` per IP per minute (closes OPS-1 L4 (3)). `POST /api/handoff`,
   which starts a Care run, needs a session that already passed Turnstile, counts as one message against both
   budgets, and its shopper turns are capped at the hosted length. The IP is `CF-Connecting-IP`, exactly one
   valid address, or the request is refused (403): the gateway is reachable from nothing but the tunnel. An
   IPv6 client is counted by its /64 (siteverify still gets the address itself). Every refusal is the structured envelope (hard rule 10) with a `code` the portal reads. The
   counters are bounded (100,000 keys).
6. **Turnstile before a session's first message.** The token rides in `X-Turnstile-Token` (no change to the
   pinned session paths), verified through a `TurnstileVerifier` port with Cloudflare's siteverify. Fail closed:
   no secret, unreachable, a timeout, an exception or anything but `success: true` is a refusal. The session is
   then marked verified in memory. The portal shows the widget (explicit render, one-use token, a fresh widget
   after a Turnstile refusal).
7. **One gateway process.** The limits live in memory, so `northwind_gateway.serve` always starts one uvicorn
   worker and refuses `HOSTED=1` with `WEB_CONCURRENCY` other than 1; compose pins `WEB_CONCURRENCY: "1"`.
8. **Session isolation.** Every visitor signs in as the same synthetic demo shopper, so hosted demo orders are
   held by (shopper, session), and a hosted handoff's identity is the session's, never the shared shopper's;
   the session cookie gets `Secure` when hosted. Carts and conversations were already per session.
9. **`GET /api/demo-status`** answers 200 in every mode with `{hosted, live, turnstile_site_key}`, no-store;
   `live` is cached for 5 seconds so status reads never queue on the ledger lock. The
   portal shows the resting banner from it before anyone types. Replay-miss wording when hosted: "The live demo
   is resting, and this question has no recorded answer. Try one of the suggested questions."
10. **Deployment (`infra/hosting/`).** One Python image (uv, the embedding model baked in, user 10001) used by two
   services: `hosted-proxy` and `app`. The four MCP servers bind 127.0.0.1 only, so `app` runs them and the
   gateway as children of `northwind_hosting.stack`, which makes a fresh MCP token key per start, refuses to start
   with the hosted key, any `ANTHROPIC_` variable or any key-shaped value in its environment, passes the
   Turnstile secret on to the gateway child only, and exits when any child exits. That split stops accidental
   exposure (a child logging its own environment), not a compromised child: every child runs as user 10001 and
   can read the supervisor's starting environment in `/proc`, as with `DATABASE_URL` (re-review N3). Caddy serves the portal and passes `/api` through
   unbuffered with a 64 KB body limit; cloudflared runs the named tunnel. **Networks:** one per pair that must
   talk (cloudflared–web, web–app, app–hosted-proxy, app–db), all internal, plus one egress network each for
   cloudflared, app (siteverify) and hosted-proxy (the API); so only `app` reaches the proxy and the database.
   In turn `app:8000` is reachable from `web`, `hosted-proxy` and `db` (its three pair networks), and it trusts
   `CF-Connecting-IP` from any of them; that matters only once one of them is compromised (re-review N6). The
   egress networks allow any destination; the runbook drops the cloud metadata address on the host (N7).
   No published ports, `restart: unless-stopped`, capabilities dropped, memory and process limits on every
   service. **No platform pin:** images build on the server, arm64 or x86_64.
11. **Daily reset = restarting `app`** at 04:00 UTC (a systemd timer). Carts, conversations, demo orders, Pay (demo)
   stock and the limits are all in its memory, and the hosted database has no BE-04 inventory tables, so the
   catalog sees no holds. The ledger, the flag and the demo store are on volumes and stay. The demo store keeps
   its lifetime history (the user's decision); `make demo-purge` stays.
12. **Hosting fallbacks, in order** (the user, 2026-12-04): Oracle A1; if sign-up or the A1 instance still fails
   after 48 hours, Contabo Cloud VPS 4 (x86, 8 GB, a one-month term); then the M2 Mac mini or the M1 Max. Hetzner
   is out. The steps are in `docs/hosting-runbook.md`, all in the user's terminal.

## Deviations from the plan
The user accepted the first and the last (2026-12-05), after advisor-reviewer's finding 3 put them to the user:
"a restart is the reset", and the MCP servers inside `app` "as built; N3 stays logged in PROGRESS". The middle two
are stricter or additive and were not put to the user.
- **No reset module.** The plan had `python -m northwind_hosting.reset` putting BE-04's inventory back. Pay (demo)
  stock is in the gateway's memory (`InventoryState.from_fixtures`) and the hosted database has no inventory
  tables, so a restart is the whole reset.
- **`demo-status` returns `hosted` and the site key too** (the plan said `{live}`): the portal needs both.
- **`HOSTED_LIVE` defaults to off** in compose; the user turns it on in the server's settings file.
- **The MCP servers run inside the `app` container** (the plan listed them as separate services): they listen on
  loopback only, and changing them is out of this row's scope.

## Security review (2026-12-04)
`docs/reviews/2026-12-04-H-1-security-review.md` (verbatim) and its triage `2026-12-04-H-1-security-triage.md`:
M1 and M2 fixed (above), L1–L8 fixed or recorded there; L9 (visitors' text is real data on a public console) is
the user's to weigh. **The user's decision on L9 (2026-12-05): accepted as built.** The console stays public with
its notice, as in decision 0029. What visitors type on the public site is real data, kept in the demo store
volume and shown on the console; the user owns that exception to hard rule 3 for the hosted demo. Two controls
stay in the user's hands (runbook §8): `DEMO_STAFF_DASHBOARD=0` in the server's settings file, then a restart of
`app`, turns the console off (compose reads it, default on; pinned in `test_h1_infra.py`), and
`python -m northwind_gateway.demo_purge` (what `make demo-purge` runs), with `app` stopped, empties the store.
Scoped re-review `2026-12-04-H-1-security-rereview.md` (verbatim): no medium or higher; N1
(the hosted handoff transcript is capped at 8,000 characters in total, whatever the roles say), N2 (one shared
status read), N9 (a test prefix never goes live) and N10 (the off flag and its directory are fsynced) fixed;
N3, N6, N7 and N8 recorded here; N4 and N5 logged in PROGRESS; N11's stale check fixed in the portal.

## Known limits
- **No token streaming on a live hosted answer.** The proxy buffers the whole upstream response (8 MB at most) to
  check it for the key before passing it on. Replayed answers stream as before.
- **The console labels hosted traces with an unknown mode** (`/_northwind/mode` answers `hosted`, which the console
  does not know).
- **The checkout desk's 200 orders per shopper** are shared by every visitor until the daily restart, and its
  paid responses are held by (shopper, idempotency key): a visitor would need another's random key and digest.
- **Care (handoff) summaries** miss in replay; their live spend is bounded by the caps and the write rate.
- **Images are not pinned by digest** (`caddy:2-alpine`, `cloudflare/cloudflared:latest`, `node:24-slim`,
  `python:3.12-slim`). The runbook has the user pin them after the first pull.
- **"Talk to a person" waits for a checked session** when hosted: a visitor sends one message first, and a
  session that has used its 20 messages can no longer reach a person (re-review N11).
- **A hosted signed-in handoff is a session identity** (L3), so it counts against the desk's 800 anonymous
  places, no order of the visitor's is attached to the case (fails closed, as hard rule 7 wants), and the case
  summary calls the visitor an "anonymous session" (re-review N8).
- **IPv6 by /64 only** (re-review N4): one actor with a routed /56 or /48 holds many /64 budgets; Turnstile per
  session and the dollar caps still bound it. A second counter per /48 is logged in PROGRESS.
- **No cap on concurrent turns** (re-review N5, unconfirmed): a flood of checked sessions could reach the `app`
  container's memory or process limit, and the restart that follows clears every limit and conversation. The
  dollar caps hold (the ledger is on disk). Logged in PROGRESS.
- **The limits reset on restart**, so a visitor gets a fresh session budget after 04:00 UTC or a crash; the
  Cloudflare rate-limit rule on `/api/chat` is the outer bound.
