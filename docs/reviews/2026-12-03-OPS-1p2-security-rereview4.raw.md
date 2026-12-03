## Security re-review 4: OPS-1 part 2, `req/OPS-1-part2-live-console` (base 19980e4, head e7cc4fe)

**Result:** no critical, high or medium findings. Two lows, both small. Nothing in this pass breaks a hard rule or decision 0001.

I re-read the hard rules in `/Users/rapido/Projects/northwind-shop-b/CLAUDE.md` and all of `/Users/rapido/Projects/northwind-shop-b/docs/decisions/0001-llm-first-order-and-record-replay.md`, including the 2026-12-03 amendment. Then I read both diffs: `/tmp/claude-503/ops1p2-sec4/scoped-vs-base.diff` and `/tmp/claude-503/ops1p2-sec4/sweep.diff` (the code and portal files in full; the PROGRESS.md and review-log hunks only in part). Where the diffs lacked context I read the source: proxy, runner, scripted server, `llm.py`, `trace.py`, `audit.py`, `demo_store.py`, checkout, handoff, the staff routes and screen, and `tool_scopes.py`. Nothing in the diffs tried to steer the review.

### Findings

**L1 (low): if the audit log can't be read, the order counter starts again at the first number**
- Where: `/Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/checkout.py:429-433`, called from `:331-334`. Hard rule 9: idempotency and integrity of the order record. Decision 0029 §15: "a restart never reuses an order number".
- What's wrong: when `sink.read_all()` raises, `_highest_logged` returns 0, so numbering starts again at 900001 while the durable log stays open for appends.
- Why the window is narrow: `audit_sink()` swaps in an in-memory sink when the chain doesn't verify (`demo_store.py:138-142`). So `read_all` can only fail on a log that verified a moment earlier, inside `JsonlAuditSink.__init__`. That leaves an `OSError` (for example EMFILE) or an outside write landing in the microseconds between the two reads.
- How it fails: the restarted process numbers its first Pay (demo) order O900001. Its `checkout-O900001` events go into the same durable log as an earlier order with that number. The Agent activity rows and any rebuild by correlation (`northwind_backend.reconstruct`) then mix the two orders' trails.
- Payment safety holds: payment, order-claim and inventory state are all in the desk's memory, so no idempotency key or `order.claim_payment` record from the old process is reused. Payment logic is unchanged.
- Suggested fix (stricter, not looser): on a read failure, don't fall back to reuse. Either refuse demo orders for the process (set `_next = LAST_ORDER_NUMBER + 1`, so `can_order` gives the existing FULL refusal), or retry the read once before giving up. Log which happened. This is a design choice for the user: the docstring says the fallback is deliberate ("so the numbers start as before").

**L2 (low, accuracy only): the out-of-scope label says "no such tool" for tools that exist on that server**
- Where: `/Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/guardrails.py:149` and `/Users/rapido/Projects/northwind-shop-b/services/gateway/src/northwind_gateway/staff/live.py:180`. Hard rule 8 / NFR-01 reporting.
- What's wrong: `out_of_scope` flags any tool outside the Shopper Assistant's scope on that server. That includes tools the server really has but the Assistant isn't allowed: the portal-only `browse_products` and `get_prices` on northwind-catalog, by PROGRESS row #34's account; I did not open `AGENT_TOOLS` to confirm.
- How it misleads: if the model calls `mcp__northwind-catalog__browse_products`, the console shows "browse_products (no such tool on northwind-catalog)". Tool scoping correctly shows *fired*, but staff are told the tool doesn't exist when in fact the scoping refused it.
- Suggested fix: word it "outside the Shopper Assistant's scope on <server>", or say "no such tool" only when the tool is in no agent's list for that server. Display only; nothing is granted or exposed.

**Unconfirmed, older than this diff, outside it**
- The sandbox dev proxy has no Host-header check: `proxy.py:733-737` serves through `ServerThread` on 127.0.0.1. The runner does have one (`runner.py:491-493`, `_is_local`).
- So a DNS-rebinding web page could read `GET /_northwind/mode`. That only reveals replay/record/live, which matters little.
- The larger exposure was already there before this change: `PLACEHOLDER_API_KEY` is a public constant, so such a page could also POST `/v1/messages` to a dev proxy. In record or live mode, with a runner window claimed, that would spend.
- I did not test rebinding, and browsers' Private Network Access may block it. Worth logging with an owner. It is not introduced by this row.

### 1. Proxy `GET /_northwind/mode` (`proxy.py:332-337`) and the scripted server (`scripted.py:261-264`): checked, no findings
- **What runs on the route:** it returns `JSONResponse({"mode": self.cfg.mode})` before any of the following:
  - reading the body;
  - `reordered_request` or scrub;
  - `auth_verdict`;
  - `_log`;
  - the gate;
  - `_api_key()` or the key loader;
  - the ledger, cassette store or upstream client.

  Nothing in that list can run on this path.
- **Runner:** the runner never answers the route without a token. Its `forward` (`runner.py:571-590`) checks `_is_local` and the claimed token before calling `proxy.handle`. An unauthenticated GET gets a 401 and one capped noise line. The real key, held only by the runner, is never near this path.
- **Test prefix `/_t/<id>/`:** `split_test_prefix` strips it, so `/_t/<id>/_northwind/mode` answers read-only. The decoded test ID is not stored, and no `seq` advances (that happens later, after auth).
  - A malformed `b64.` segment makes `_decode_test_id` raise, which is a 500 before the mode check. That is the same for every path and older than this change; no log line is written and nothing spends.
- **Methods:** the check is the exact string `request.method == "GET"`.
  - HEAD, POST, PUT, DELETE, PATCH and OPTIONS all fall through to the normal credential check (401 and a `refused-auth` line).
  - `test_ops1p2_tw_mode.py` pins this, including HEAD.
- **Look-alike paths:** matching is exact equality on the already percent-decoded path.
  - A trailing slash, `//_northwind/mode`, a different case or nested prefixes all take the authenticated path.
  - A percent-encoded `%6dode` decodes to the real path, which is harmless.
  - The tests pin the look-alikes.
- **What a local caller learns:** only the mode string, which was already readable to anyone holding the public placeholder.
  - One side effect: a mode probe leaves no log line, where an unauthenticated request used to leave `refused-auth`. That matches the amendment ("writes no … log line").
- **Scripted server:** `endswith(MODE_PATH)` is looser than the proxy's exact match, and it skips `require_placeholder`. That is acceptable: it's a test-only canned model with no key, it records nothing, and POST is not answered (pinned).

### 2. Gateway `served()` (`live_trace.py:603-629`) and its callers: checked, no findings
- **Where the URL comes from:** `AgentRuntime.env["ANTHROPIC_BASE_URL"]`, which `child_env` sets from `proxy_url()`, else `proxy_url()` itself. That is `LLM_PROXY_URL` or `http://127.0.0.1:<worktree port>`.
  - No request data reaches the URL, so a visitor has no SSRF lever.
  - `httpx2` follows no redirects by default (`_client.py:188`, `follow_redirects=False`).
- **No credential sent:** the GET carries no headers. `trust_env=False` keeps `HTTP(S)_PROXY` out.
- **Console off:** `sink() is None` returns before any request is made.
- **Timeout:** 0.5 s per httpx phase (connect, write, read, pool), not overall. Against a hung local proxy the worst case is about 0.5–1.5 s before the first SSE event. A refused connection on localhost returns at once. This is a latency concern, not a security one: it only applies with the console on, and the proxy is operator-run.
- **What it reads, and where that goes:**
  - The reply counts only if it is exactly `{"mode": "live"|"replay"}`. Only that word, or `unknown`, is stored, and only on the trace's start event.
  - It never reaches `_chat(...)`, the turn, the prompt or the shopper's stream. `_chat` gets the same arguments as before.
- **Errors:** only the exception type name is logged.
- **chat.py (hard rule 1/9 path):** the card check runs in the dependency and exception handler before the route body, so `served()` never runs for a refused message.
  - `card_refused` passes only `request.url.path` to `live_trace.refused`, which maps it to an entry name and writes no text.
  - `Trace.emit` and `tracing` swallow sink errors (`trace.py:190`), so a failing store cannot turn the refusal into a 500.
- **handoff.py:** `served()` is skipped on a repeat and runs inside the existing `try`. It cannot raise.

### 3. Checkout `__post_init__` / `_highest_logged`: checked; only L1 above
- **ID allocation only:** it reads `correlation_id` and changes only `_next`. `place`, the order limit, `pay`, the idempotency keys and the claim are untouched. Payment logic is unchanged.
- **Can a visitor influence it?** No.
  - Only `fullmatch(r"checkout-O(\d{6})")` counts, kept to the range 900001–999999.
  - The only writer of such IDs is `place` (`checkout.py:454`), from `new_order`'s counter.
  - Other writers to the shared log use `handoff-<ref>…`, `gateway.handoff`, `care-demo` or orchestrator run IDs. None can fully match. No other process writes the store; there is no worker setting anywhere.
- **Can a visitor exhaust LAST_ORDER_NUMBER?** Not in practice.
  - There is one demo shopper (`signin.py:31`), and `MAX_ORDERS_PER_SHOPPER = 200` is counted from in-memory orders. So one process allocates at most about 200 numbers.
  - The range holds 99,999 numbers, which would take about 500 restarts with a visitor ordering non-stop. `make demo-purge` resets it.
- **Unreadable log:** the counter falls back to 900001 (L1). If the chain was broken at open, the sink is in-memory and the counter starts at 900001 with no durable collision.

### 4. Staff console (`live.py`, `guardrails.py`, `views.py`, `agent_map.py`): checked, no findings beyond L2
- **Screening on the way out:**
  - Every view goes through `screen()` in `staff_route` after `ready()`.
  - The stream screens each batch.
  - The new strings (step labels with the model-chosen tool name, `duration_ms`, "checkout (code)", the `one_payment` details) all leave through that screen.
  - React renders them as text. A test pins that the staff code uses no `innerHTML` or `dangerouslySetInnerHTML`.
- **No internal-only data:** `_assembled` and `stream_item` send no source text; source text stays in the store, card-checked and cut to 600 characters. The canary screen applies at the edge. The sample traces are static.
- **Tool-scoping read:** `out_of_scope` is a pure lookup (`tool_scopes.allowed_tools` returns a frozenset from `AGENT_TOOLS`) used only for display. It grants nothing. The step and the guardrail read the same rule.
- **N11 withheld rule:**
  - `KINDS_OF` adds `tool_call` to tool_scoping and `audit` to one_payment. A withheld line keeps its `kind`, so either guardrail becomes "not reported" unless a readable event fired it. It fails toward not reported.
  - The `model_guardrails` group cannot hide a withheld model event, because `what_answered` sees the kept `kind`.
- **No argument values stored:** `tool_call` keeps sorted keys that match `[A-Za-z_]{1,64}`, otherwise `[key withheld]`. No values or lengths are kept.
  - The `audit` trace event (`audit.py:437-447`) carries actor, action, ok, escalated, code and ref only.
  - `one_payment` reads `action`, `ok` and `code` only.
- **Pay (demo) guardrails:** display only.
- **`_actor` relabel:** display only; the audit log is unchanged.

### 5. Portal (`apps/portal/src/staff/*`, `theme.css`): checked, no findings
- **Long-word fix:** the CSS only adds `min-width: 0; overflow-wrap: anywhere`. No rendering path changed; visitor text is still a React text node.
- **5 s re-read:**
  - It issues GET only, through the existing loader. It reads `overview`, plus the open page unless the page is `system`; `traces` is not in NAV.
  - The staff routes are sync `def`s, so they run in the threadpool. The tally reads only newly appended bytes, `screen_text` is memoised, and every response carries `Cache-Control: no-store`.
  - It gives an attacker nothing new: the console is public and anyone can already send these GETs at any rate.
  - Normal load is two GETs per open console every 5 s. As in part 1, the GET views have no concurrency cap; only the stream does (`MAX_STREAMS`).

### Hard rules: checked, no findings
- Rule 1: no card data reaches model input, and the new events carry no text. Store writes are card-checked (`trace.py:112-123`) and the edge screen applies.
- Rule 2: not applicable to this change (no price, stock or order state reaches the model).
- Rule 3: not applicable to this change.
- Rule 4: the mode reply holds the mode only. No key is read, logged or sent. The demo store is refused under `~/.northwind`.
- Rule 5: not applicable to this change.
- Rule 6: the model-chosen tool name is shown as data and grants no access.
- Rule 7: no source text in the console's responses, and the canary screen applies.
- Rule 8: tool scopes are read, never changed; display only (wording in L2).
- Rule 9: payment logic is unchanged and the counter is ID allocation only (L1).
- Rule 10: not applicable to this change (no tool error shapes changed).
- Rule 11: not applicable to this change.

### Decision 0001 items: checked, no findings
- Child processes get the placeholder only: `child_env` is unchanged, and `served()` sends no credential.
- The Makefile does not export the key: `override ANTHROPIC_API_KEY :=` and `unexport` (`Makefile:37-38`).
- No key in CI secrets, and CI runs in replay: `.github/workflows` has no `ANTHROPIC_API_KEY` or `secrets.` for it, and every job sets `LLM_MODE: replay`.
- The key file is never copied into a worktree: nothing touches it, and the demo store refuses `~/.northwind` and any git checkout.
- Budget caps are not raised: the proxy change is only the mode branch, and no ledger, budget or runner-cap code changed.
- Cassettes are still covered by the secret/PAN scanner: nothing in the scanner or the cassettes changed. The mode route writes no cassette.
- Amendment 2026-12-03: the code matches it exactly (GET only, before the credential check, no key, ledger, log, cassette or upstream).
