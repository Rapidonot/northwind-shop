# 0029: The live staff console: trace events, durable demo stores, guardrail states (OPS-1, part 2)

Status: accepted by the user, 2026-12-03 (the OPS-1 part 2 plan, `docs/reviews/2026-12-03-OPS-1p2-plan.md`, with the
approval change on the store's location). Builds on decision 0028, which stays in force.

## Context
Part 1 (decision 0028) built a read-only demo console over in-memory stores. The user's scope note
(`docs/reviews/2026-12-03-OPS-1-part2-scope.md`, items 1–9) asks for live highlighting as a real request moves through the
system, lifetime history that survives a restart, a guardrails list per query, slowed-down replay, cost and speed per
query, and a "Why this answer" panel. All of it must cost $0 and change no model input, so no recording is re-made.
Window A's row #37 will change the output check and the prompt in one batch, so this row must not.

## Decision
1. **Trace events are a side channel.** A `contextvar` holds the trace ID and a sink (`northwind_common.trace`). Its
   default is a no-op. Entry points (chat, Talk to a person, Pay (demo), and `demo-order` in PR 2) start a trace;
   components emit step events. No prompt, agent option, tool argument or tool result reads the trace, and the trace ID
   is never in anything a model sees. Pinned by a test: the same scripted turns with tracing off and on send requests
   with the same replay key, in order: the proxy's own `match_key` and `request_hash`, over the whole body after its one
   scrub rule (the SDK's per-session `metadata.user_id`). The key covers only two headers, so the pin also compares the
   raw requests, every header included, less only what differs between any two untraced runs (`host`,
   `x-claude-code-session-id`, `metadata.user_id`). The recorded suites also replay with tracing on with no miss
   (`2026-12-03-OPS-1p2-pin-evidence.md`). The eval answerer sets no trace and emits nothing.
2. **`output_check.py` and `prompt.py` are not changed.** So `assistant_id` stays the same, the A2A-05 fixtures stay
   current and the eval answerer's ID does not move. The row's gate report checks this from the diff and prints
   `assistant_id` at base and head. It is not a test with the hashes written in, which would fail row #37 (the lesson of
   `test_ops1_frozen.py`). Anything the console would want from the check beyond what it already exposes (per-pattern
   names, dropped text) is for #37's batch, so the check changes once and is re-promoted once.
3. **D1: durable stores are JSONL files in one directory, `DEMO_STORE_DIR`.** Its default is `~/northwind-demo-store/`:
   outside every checkout, and never under `~/.northwind/`, which holds the key, the ledger and the runner the sandbox
   is kept away from (the user's change at approval). Tests always use `tmp_path`, never the real store. The code
   holds to that too: under pytest, with no `DEMO_STORE_DIR`, there is no store at all, so a test that turns the console
   on without one writes nothing. A directory inside a git checkout is refused, as is anything under `~/.northwind/`,
   with symlinks resolved first.
   - The audit log is the existing hash-chained `JsonlAuditSink`, which refuses to open a broken chain (the process then
     keeps its audit in memory and logs that). The console reads it through a module function,
     `read_jsonl_tail(path, limit)`, which reads only the newest events from the end of the file. It is not a sink method,
     because a sink offers only `append` and `read_all` (BE-08's pin). Counts that must add up use an incremental tally
     that reads only the bytes added since the last read.
   - Traces are append-only JSONL with the same `flock` pattern, read from an offset (the stream) or from the end (the
     trace list); a line cut by a write in progress, or one that does not parse, is left out.
   - The handoff desk's queue is `JournalledHandoffQueue`, whose journal is replayed through the queue's own calls at
     start, so references, cases and idempotency keys come back as they were. The desk is told the restored references
     (`remember`) so a returning shopper gets their reference, and they do not count toward this process's open cap.
     The case queue (`CaseState`) stays in memory: the handoff's case is in the journal, and the order cases are BE-07's.
   - The stores sit behind ports, so the hosting row (H-1) can move them to Postgres.
   - With `DEMO_STAFF_DASHBOARD` off, nothing is written to the store.
   - A store that cannot be written never fails a shopper's request: the event is dropped and counted, and the console
     says so. Chat, handoff and checkout behave exactly as without the console.
4. **Guardrail states: fired, passed, didn't run, not reported** (four since the user's look, 2026-12-03). Each entry
   comes from an event the code running that guardrail emits when it runs. A guardrail with no event is never "passed".
   It is "didn't run" only when the trace shows it could not run on this request: a finished chat with no model step
   (the gateway refused the message, the handoff trigger answered, the turn ended first), or a step it guards that never
   happened. Then the model's and the output check's guardrails (tool scoping, classifier, spend cap, each output-check
   class) are one collapsible line, "Didn't run · no model answer on this request (what answered instead)", each
   counted in the chips. Otherwise no event is "not reported": a guardrail that should have reported and didn't.
   - **The output check**, per class in `COUNTED`, from `OutputCheck.counts` and whether `finish()` ran (the emitter is
     in `turn.py`, never in the check):
     - a count above 0 is "fired ×n";
     - a count of 0 after `finish()` ran is "passed", because `finish()` runs only once the check has decided all of
       the model's text;
     - a count of 0 without `finish()` is "not reported".
   - **The SQL visibility and region filters** can be "passed · applied", never "fired": counting what they excluded
     would need an unfiltered query over internal rows, which is not run.
   - **The spend cap** stays "not reported": the proxy could learn the trace ID only through a request header, which
     would change the recorded requests.
5. **D2: dropped sentences show as the check's class and count only, never their text.** The check's contract is that
   counts are all that leave it.
6. **D3: cross-process events (PR 2; not built, see 12).** The MCP servers learn the trace ID from an `X-Northwind-Trace` header on the
   turn's server configs, next to the bearer header they already carry. That header is not model input; pin 1 covers
   it. mcp-rag reports its filters and the dense and keyword ranks; mcp-catalog reports its region filter.
7. **D4: two PRs.**
   - PR 1: the trace spine, the durable stores, live highlighting, playback, cost and speed, the in-process
     guardrails, "Why this answer" (hybrid rank; later removed, see 14), chat text with the public-demo notice, and
     `make demo-purge`.
   - PR 2: multi-suite replay, `demo-order`, the cross-process events, orders pagination and the stock-out chip label.
     Not built: see 12. The stock-out chip label moved into PR 1 (see 14).
8. **Chat text and the notice switch together.** Chat text is stored only when the console is on, and then the chat
   input shows: "This is a public demo. What you type here is shown on the public staff dashboard; don't enter personal
   information." A message refused for card data stores only that it was refused. Every stored string is screened
   before display (0028 §3). The gateway answers `GET /api/demo-notice` with the text exactly when it keeps chat text,
   and with `{"notice": null}` (200) otherwise; it was the unknown-path 404 until PR #69's e2e found that every
   shop page load then logged a console error (2026-12-04, the user's decision). The portal reads it once at start-up (`main.tsx`) and the chat only shows
   what was read, so the chat makes no request of its own.
9. **`make demo-purge`** empties `DEMO_STORE_DIR` after printing its counts and reading a typed `purge`. It refuses
   without a terminal, so it cannot run from the sandbox. Like the `ask` rules in decision 0006, that is a courtesy,
   not a boundary. It removes only the store's three files, never the directory or anything else in it, and refuses a
   directory the store would refuse. Stop `make dev` first: a running gateway keeps the audit chain's last link in
   memory.
10. **Multi-suite replay (PR 2; not built, see 12).** The proxy in replay mode may open several suites as one read-only union. It refuses
    at startup if one hash has different responses in two suites, and record mode refuses a list.
11. **Steps are what ran, in the order it ran (the user's look, 2026-12-03).**
    - A step has a status (ok, failed, escalated, stopped) and may have a detail that a later event adds: a model
      call's step starts at `message_start` and its stop reason completes it; the output check's step starts when the
      first text enters the check, and its counts complete it when the turn ends. The check decides text as it streams,
      before any is released, so its step comes before the answer: Assistant, then Output check, then Answer. The hooks
      are one line each in `turn.py`; neither changes what the model is sent (pins 1 and 2).
    - An event with no label (a tool result, the run's result) is a fact the guardrails read, not a step. A run that
      ended with an error is the exception: it is a failed Assistant step, because on a failure before any model reply
      (a replay miss, say) it is the only sign the Assistant ran.
    - A chat's output check step comes before its answer in every chat trace, including one stored before
      `check_start` existed: its one `check` event is shown before the answer, at the answer's time.
    - The handoff trigger is the chat's message matcher (`asks_for_person`), run by the chat route. A button press posts
      straight to the handoff route and never runs it. So the map draws Shopper chat → Handoff trigger → Talk to a
      person (a match makes the portal post to the handoff route) → Handoff desk, and the route's live cart read hangs
      off Talk to a person. A button-press trace has no trigger step and no trigger guardrail; a matched message's
      handoff trace shows the trigger guardrail as fired (part 1's map drew Talk to a person → Handoff trigger, and its
      damaged-parcel sample walked it: both fixed, the user's look round 3).
    - A Talk to a person trace shows the desk, the Care agent's audited actions as one step with each result (a failed
      run as failed), and the case queue.
    - Each recorded call is shown by the box that made it and its model's family name ("Shopper Assistant",
      "Sonnet"); the full model ID stays in the data.
    - "No AI on this path" comes from the steps that ran: a step on an AI box of the generated map, query understanding
      only when its path called the model. Never from the request type. A path with an AI step and no cost on the trace
      says "Not reported", not "no cost".
    - Each request type shows only the guardrails that can run on it: "not applicable" is left out, never shown as
      "not reported". Chat: all of them; Talk to a person: the card check, and the handoff trigger only when the chat's
      match asked for the person; Pay (demo): the card check.
    - A handoff's time is when it was opened, kept in the queue's state and its journal; a journal line from before
      this has no known time and shows none.
    - The console's layout follows `docs/design/staff/part2-mockup` (layout only; every value is the trace's own). While
      a trace is selected, the map is capped so it and the player bar under it fit one screen.
    - Repeated identical tool calls in one model turn are one step ("get_price ×8"), at the first call's time and the
      worst status; a new model call starts a new turn (the user's live look, 2026-12-03, item 4).
    - A chat refused for card data is titled "Message refused: card data", with no card text (item 5).
    - The map draws the code's first search, which runs before the model: Query understanding → northwind-rag ("first
      search · before the model") → Shopper Assistant, generated from `turn`'s imports like every flow edge (item 2).
12. **Part 2 ends with PR 1 (the user's scope decision, 2026-12-03).** PR 2 is not planned: multi-suite replay (10),
    `demo-order`, and the cross-process filter and rank events (6) are "won't do for now" in PROGRESS, with the backend
    pipeline (orchestrator, orders, returns, escalation) shown only by the sample traces. The look items not finished in
    PR 1 are on the same list. OPS-1 is done-for-scope once PR 1 merges.
13. **Each trace says how its model calls were served (the user's live look, 2026-12-03, item 1).** Labels used to come
    from the gateway's own `LLM_MODE` when the console was read, so a live question showed "Recorded cost", "Replay
    timing" and "replay spends nothing". Now, at each chat and Talk to a person trace's start, the gateway asks the
    proxy its calls go to (the turn's runtime base URL) once: `GET /_northwind/mode`, a read-only route on the dev
    proxy that answers `{"mode": …}` before any credential check, key load, ledger, log, cassette or upstream call (a
    scripted test server answers "scripted" without spending a canned reply). The answer is stored on the trace's
    start event as `served`: live or replay; anything else is unknown, never replay (no answer within 0.5 s, record
    mode, which replays what it has and spends on the rest, or a scripted model). A trace with no model call is
    served `no_model` and its badge says "No model call" (the console sweep, item 6; it was null, shown "Live"). The portal labels from that field only: live is "Live cost" and "Live timing", noting that every
    live call outside the runner goes through the runner (`runner.proxy_config`), so the timing includes its buffering;
    replay is as before; unknown says neither. The list's note is worked out from the traces present and never claims
    replay over a live trace. A trace stored before this has no `served` and shows unknown.
14. **"Why this answer" is removed; the stock-out chip is fixed (the user's decisions, 2026-12-03).**
    - The tab is gone from the trace detail, and the gateway no longer sends a `why` block, so no source title or
      snippet leaves `/api/staff/traces`. The panel showed only the first search's sources, which misrepresents list
      and price answers, whose facts come from live tool calls. The live look's item 3 (showing those tool results) is
      not built. The `search` events still record each source's id, type and checked text (`trace_events.searched`):
      the steps and the source-labelling guardrail read them; nothing displays the text.
    - Orders: a seeded `stock_out` and Pay (demo)'s `out_of_stock` are both labelled "Out of stock", the shop's
      wording, so they are one chip (part 1's advisor re-review finding 4). Orders pagination stays "won't do for now".
15. **Replay paced by step, and the checkout as the code runs it (the user's replay look and console sweep,
    2026-12-03).**
    - Time belongs to the step doing the work. A model call's step starts when the event before it happened (the
      request went out then; the response arrives whole), and so does an agent's first audited action (the Care
      agent's run, which the desk handed over at once). Each step carries `duration_ms`: to the next step's start, the
      last to the trace's end, none while it runs.
    - The replay paces by step: each step stays on screen for its duration, kept between 250 ms and 1.5 s at 1× and
      divided by the speed, and the step's real duration is its text ("Model call · 2.8 s · answered").
    - A tool call to a tool its server does not have (`mcp__northwind-catalog__retrieve_context`, refused by the CLI)
      is a failed step on the Shopper Assistant, "retrieve_context · no such tool on northwind-catalog": it reached no
      server, so it is drawn on neither catalog nor rag.
    - The Pay (demo) lane follows `checkout.place`: validate, fraud, then the hold (`authorize_payment` claims the
      order and reserves its stock before it authorizes), authorize, commit, capture, confirm. The map's edges, the
      layout, the sample trace and `system.json` changed with it, pinned by a real traced Pay walking the arrows.
    - The checkout's reads (`order.get`, `catalog.stock`, `catalog.price`) before fraud are the one Validate step;
      after it they are status reads and no step, except that a failed one is folded into the step before it.
    - Agent activity shows the web checkout's actor (`orders-subagent` with a `checkout-` correlation) as
      "checkout (code)"; the audit log keeps the name it was written with.
    - Pay (demo)'s guardrails: "One payment per order", from the `order.claim_payment` audit events (passed,
      fired on `claimed_by_another_run`, didn't run when no payment was attempted). The card row shows only when the
      card check reported (a refusal). The order limit and the portal control run in `pay` before the confirmation
      and emit no event, so they are not shown (`pay`'s body is pinned unchanged).
    - The sidebar and header counts and the open page are re-read with each view and every 5 s. Care's
      `agent.tool_use` reads "Tool call". The sample chat searches first, before the model, as a real chat does.
    - Tool scoping also fires for a call to a tool outside the Assistant's scope on its server: the CLI refuses it
      before any server sees it, and it is not in the run's `permission_denials` (tr-hnznkmcdgxtx had `denials: []`).
      The step and the guardrail read the same rule (`guardrails.out_of_scope`).
    - Pay (demo) orders stay in memory (the user's answer), but a restart never reuses an order number: the desk's
      counter starts above the highest `checkout-O9xxxxx` correlation in the durable audit log, read once at
      start. Only the checkout's own correlation IDs are read, never visitor text; payment logic is unchanged.
    - Every box that holds visitor or model text (trace card, title, question, answer box) wraps anywhere and may
      shrink: a 270-character unbroken word had widened the list to 2,219 px and a 390 px page by 690 px.
    - `served` takes the proxy's answer only when it is exactly `{"mode": "live"}` or `{"mode": "replay"}`.

## Consequences
- The sandbox cannot write `~/northwind-demo-store/`. A gateway started from the sandbox therefore records nothing
  (rule 3's drop-and-count). The console with real history is run from the user's terminal.
- **Card data and the store (the security review's M1, its two scoped re-reviews, and the user's stop-9 decision,
  2026-12-03).** The store never keeps a tool call's argument values: only the tool's name and each argument's key (a
  key with anything but letters and underscores is withheld). It keeps no lengths either (the user's decision on the
  third re-review's N10): lengths are numbers the model chooses, and read in key order they could spell a card. Nothing
  on the console needs the values or the lengths.
  Every string field is checked when the event is built, and the exact serialized line is checked as the last step
  before it is written, so what is written is what was checked; a line that fails is replaced by its event's identity
  and a "withheld" marker. Store files are opened without following a symlink and only as a regular file with one link.
  A guardrail read from a withheld line is "not reported", unless a readable event shows it fired: its fields are gone,
  so "passed" or "didn't run" would be a guess (the third re-review's N11).
- **The line check's false positives are accepted (the user's decision, 2026-12-03).** The last check scans the whole
  serialized line, numbers included, so unrelated digits can join into a Luhn-valid run: for example an `end` event
  with `seq` 123 and 10,003 ms in both `t_ms` and `total_ms`. Such a line is withheld and the console loses that fact
  (an `end` event with `seq` ≥ 100 and a duration ≥ 10 s has roughly a 1-in-10 chance). It fails closed; scanning
  strings only was not chosen.
- Row #37 and this row both touch `turn.py`. This row's edits there stay small and sit in functions of their own.
  Whichever PR merges second resolves the conflicts, and the user merges.
- `services/llm-replay` and `services/common` are runner-sync paths, and PR 1 changes both (the proxy's mode route,
  the trace spine), so PR 1 needs `runner-sync` after it merges.
- Part 1's route pin (`test_ops1_flag.py`) lists every staff route exactly. PR 1 adds `traces` and `stream` to that
  list; the equality and the per-route guard and GET-only checks are unchanged.
