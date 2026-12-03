# OPS-1 part 2, PR 1: evidence for the three checks asked for before the review chain (2026-12-03)

Base `origin/main` 19980e4; working tree, before the first commit. All runs in replay, $0.

## 1. Pin 2 covers the chat path: recorded suites replay with tracing on, 0 misses

| Suite | What runs traced | File | Result |
|---|---|---|---|
| `assistant-smoke` | all 19 cases of `test_smoke_e2e.py` (each parameter set), unchanged, inside a trace; the demo console on with its store in `tmp_path`, so the gateway's own chat route traces too | `services/assistant/tests/test_ops1p2_smoke_traced.py` (`e2e`: needs the real index) | 19 + 1 coverage check passed |
| `backend-care` | `test_sa06_recorded.py` (3) and `test_be07_recorded.py` (6) | `services/backend/tests/care/test_ops1p2_recorded_traced.py` | 9 + 1 passed |
| `backend-orchestrator` | `test_be01_recorded.py` (5) | `services/backend/tests/orchestrator/test_ops1p2_recorded_traced.py` | 5 + 1 passed |

- The proxy replays by request hash: a changed request is a cassette miss and the test fails. No miss in any run.
- **Not vacuous:** each smoke case that calls the model must record `model_call` events.
- **Failing first:** with the trace ID added to the prompt, the traced smoke run fails with "LLM cassette miss (3
  request(s); suite 'assistant-smoke', mode replay)", then passes once restored. See
  `2026-12-03-OPS-1p2-failing-first.log`, last entry.
- **Where it runs:** the traced smoke file is `e2e`, like the smoke tests, so it runs in `make e2e`, not in `make test`
  or GitHub's python job.

## 2. The `pay` / `pay_route` rename keeps hard rule 9

BE-05's pin (`test_be05_prerequisites.py`) allows one confirmation issuer outside the backend: the function `pay` in
`checkout.py`. Moving its body into `_pay` broke that pin. The pin was not changed. Instead the names were swapped:
- `pay` is the body again;
- the route is `pay_route`, which opens the Pay trace and calls `pay`.

**Structural evidence** (an AST comparison against `origin/main`, script output):
```
pay body statements identical to origin/main: True
pay decorators now: [] | on main: ['router.post(PAY_PATH)']
pay params main: [('request', 'Request'), ('body', 'PayBody'), ('caller', 'Shopper'), ('reader', 'Reader'), ('writer', 'Writer')]
pay params now:  [('request', 'Request'), ('body', 'PayBody'), ('caller', 'Caller'), ('reader', 'CartReader | None'), ('writer', 'CartWriter | None')]
pay_route decorators: ['router.post(PAY_PATH)']
pay_route params: [('request', 'Request'), ('body', 'PayBody'), ('caller', 'Shopper'), ('reader', 'Reader'), ('writer', 'Writer')]
```
- `Shopper`, `Reader` and `Writer` are `Annotated[Caller | CartReader | None | CartWriter | None, Depends(...)]`
  (`checkout.py:495-497`). The route resolves the same dependencies as before and passes the resolved values to `pay`.
- Every check inside `pay` is unchanged, including the portal-origin guard, the sign-in, the digest, the order limit,
  stock, idempotency and the card check.

**Pinned by tests** (`services/gateway/tests/sa01_checkout/test_ops1p2_pay_route.py`, 10 passed):
- `POST /api/checkout/pay` is `pay_route` alone, and POST only.
- In the gateway's source, `pay(...)` is called only from `pay_route`, once.
- `pay_route` does nothing before `pay` but open the trace: its body is one `with live_trace.pay(caller):`, whose first
  statement is `response = await pay(request, body, caller, reader, writer)`.
- With the console on and tracing, a confirmation is still issued only after the portal's Pay control:
  - none at the summary, exactly one after Pay, and authorize comes before capture;
  - a request without the portal header, or from a foreign origin, is refused with no confirmation and no payment
    audit step;
  - over the order limit it is refused before any confirmation or authorization.
- The trace's read of Pay's outcome (`live_trace.paid`) runs after the payment and never raises. A body it cannot parse,
  or a non-response, is recorded as an unknown outcome. This was hardened in this round: the route used to call
  `json.loads` itself, after the payment.

**Unchanged suites, rerun after the change:**
- `services/gateway/tests/sa01_checkout`, `services/backend/tests/test_be05_prerequisites.py` and
  `services/backend/tests/orders_place` (CHK-02, CHK-05, BE-05): 491 passed.
- These include the existing pins: `test_pay_from_anywhere_but_the_portal_is_refused`,
  `test_over_the_order_limit_is_refused_before_issue`,
  `test_an_order_exactly_at_the_limit_is_placed_and_one_minor_unit_over_is_refused`,
  `test_nothing_but_a_pay_press_ever_creates_an_order_or_a_confirmation` and
  `test_the_gateways_pay_route_is_the_only_confirmation_issuer_outside_the_backend`.

**For security-reviewer:** check this rename explicitly against hard rule 9. Confirm that a confirmation is still issued
only after the portal Pay control and within the deterministic limit, and that nothing in `pay_route` or `live_trace`
can change, skip or repeat a step of `pay`.

## 3. Every field the replay key ignores

The key (`northwind_llm_replay.scrub.match_key` and `request_hash`; the proxy's `handle`) covers the following:
- the method;
- the path with its query string;
- two headers: `anthropic-version` and `anthropic-beta`;
- the whole JSON body after the scrub rules, with parallel tool results put in `tool_use` order first. That reordering
  normalises order and drops no field.

It ignores:

| Where | Ignored | Why |
|---|---|---|
| Body | `metadata.user_id` only, the single entry in `SCRUB_RULES` | the SDK's per-session ID; SPIKE.md: the only body field that differed across identical runs |
| URL | the `/_t/<test-id>` prefix | it tags which test sent the request; it is not sent upstream |
| Headers | every header except `anthropic-version` and `anthropic-beta`. Measured on this SDK: `accept`, `accept-encoding`, `anthropic-dangerous-direct-browser-access`, `connection`, `content-length`, `content-type`, `host`, `user-agent`, `x-api-key`, `x-app`, `x-claude-code-session-id`, and the `x-stainless-*` headers (`arch`, `lang`, `os`, `package-version`, `retry-count`, `runtime`, `runtime-version`, `timeout`) | auth and transport; by design, never auth headers in a cassette |

So, for the body, the answer is yes: `metadata.user_id` only. Headers are wider. A trace ID could ride in a header
without causing a cassette miss, which means the replay key alone cannot prove "nothing reaches the model". Pin 1 was
tightened for that reason (`test_ops1p2_model_input.py`, `test_ops1p2_backend_input.py`). It now also compares the raw
requests, traced against untraced, with every header included. The only things left out are the parts that differ
between two runs with no trace at all, measured as:
- `host` (each scripted server gets a new port);
- `x-claude-code-session-id`;
- `metadata.user_id`.

It also checks that the trace ID appears in no header, no body and no tool result.
