<!-- Copied 2026-12-03 by the advisor from the claude.ai project doc
     claude/2026-11-27-staff-dashboard-scope.md (not previously in the repo), so window B
     can read it. The project doc stays the original; this copy is input for the OPS-1 part 2
     plan. -->

# Staff dashboard: scope note (the user, 2026-11-27, updated 20:08)

A row for window B after SA-01 PR 2 ships. **Read-only, for live demos on the hosted site.** There is no staff sign-in (the user's decision); it sits behind a demo flag (`DEMO_STAFF_DASHBOARD=1`, off by default). v2 (staff actions) is not needed.

## Purpose
Proof, and the demo moment, that the shop is a whole agentic system. The shopper sees one assistant; the console shows everything working behind it, live.

## What the user wants (2026-11-27, for live queries on the hosted site)
1. **A live, highlighting agent map.** As a real request moves through the system, each box lights up, and the step is added to the trace list. Replay of recorded traces, at their real timing, is the secondary mode.
2. **Real handoff notes:** the Care agent's actual summaries for real handoffs, in the Handoffs view.
3. **The 1,000 synthetic orders,** real data from the order store and `data/backend/orders.jsonl`, with their real statuses and escalation reasons. No invented counts.
4. **Real lifetime agent activity:** everything agents have done since launch, from the hash-chained audit log, kept durably.
5. **Sample traces** like the mockup's four cards: chat question, damaged parcel plus handoff, web checkout, backend order event. They are marked sample and highlight their path on the map.

## Added 2026-12-02 (the user), for OPS-1 part 2
6. **Guardrails per query.** Each trace shows a list of the guardrails that ran on that request, marked *fired* or *passed*, beside the highlighted path. Advisor's notes for the plan:
   - Every check emits its own trace event from code when it runs, so the list is honest: one that didn't report is shown as "not reported", never as passed.
   - Candidates (the plan confirms against the code): card-number refusal at the gateway; query-understanding filters; the internal-only visibility filter and the region filter (RAG-11); source labelling of retrieved text (NFR-03); each output-check rule that dropped a sentence (price/stock offer, stock count, uncited product, free-shipping wording, and so on), with the rule name and count; tool scoping (NFR-01); the handoff trigger; the spend cap and classifier refusals.
   - Dropped sentences may be shown only after the existing card/secret/canary screening, like every other dashboard field.
   - Same hard rule as the trace events: nothing enters a model's input; recorded requests stay byte-identical with tracing on (so no re-recording and no credit needed).
7. **Slowed-down replay of the map highlighting.** Playback controls on any trace (live or sample): speed (for example 0.25×, 0.5×, 1×), pause, and step forward/back one step at a time, with the matching trace-list row and guardrail entries highlighted as each step plays. Frontend only, over stored trace events; $0.
   - Status on 2026-12-02: not built. Part 1 has no playback or guardrail code (checked on disk in `apps/portal/src/staff`).
8. **Cost and speed per query.** On each trace: input/output tokens, cache read/write tokens and cache-hit rate, cost in dollars, and time to first word (plus total time). Advisor's notes for the plan:
   - Take the numbers from the usage the app already reports (RAG-13, NFR-16) and the ledger's pricing, never re-computed by hand in the portal; one source, pinned by a test against a known recorded call.
   - In replay (everything after Dec 22) the tokens and cost are the **recorded** call's, and the screen says so ("recorded cost"); times are measured on the replay and labelled as replay timing, not presented as live latency.
   - A trace with several model calls (query understanding, assistant, refinement) shows each call and the total.
   - $0; no model input changes.
9. **"Why this answer" panel.** For each answer: the sources retrieved for it, in rank order (with the hybrid path's rank, and dense/keyword where available), and which of them the answer actually cited; sources retrieved but not cited are shown greyed. Advisor's notes for the plan:
   - Built from the part 2 trace events (`retrieve_context` results and the output check's citation list), not by re-running retrieval.
   - Only what the shopper's own call returned is shown, so internal-only documents never appear (RAG-11); source snippets pass the same card/secret/canary screening as every other field.
   - $0; no model input changes.

## Visibility and retention (the user's decision, 2026-11-27)
- **Full lifetime history for everyone,** including every visitor's chat text and every handoff summary. Nothing is anonymized, and nothing is deleted on a schedule. This overrides H-1's 7-day log deletion for the dashboard's data. The user declined the "own session in full, others anonymized" rule.
- **Safeguards the build still keeps** (the advisor's, not a reversal of the user's decision):
  - **A notice where shoppers type.** Next to the chat input: "This is a public demo. What you type here is shown on the public staff dashboard; don't enter personal information." Visitors must know before they type.
  - **Card data is still refused** at the gateway, as today, so it never reaches a log or the dashboard.
  - **Secrets and card numbers are still screened** before display, by the existing scanner rules.
  - **A purge command** (`make demo-purge`, terminal-only) so the owner can wipe the stored history if something sensitive is ever posted.

## Needed in code (beyond the views)
- **Trace events:** a trace ID at each entry point, with step events from each component. The hard rule: nothing enters a model's input (prompts, tool arguments or results). A test shows recorded requests are byte-identical with tracing on. This touches frozen files, so it waits until RECORD-ALL ships.
- **Durable stores:**
  - the handoff desk's open cases (today in memory: SA-06 open item N10);
  - the audit log and trace events on the hosted database.
- **Replay demos:** the demo server's replay opens every suite a demo uses (assistant-smoke, backend-care, …), so handoff summaries also work in replay (the SA-01 PR 2 open item).
- **A `demo-order` command:** replays one recorded backend order at $0, so the orchestrator and order agent light up live.

## The map (verified against `tool_scopes.py`; from the user's corrected mockup, 2026-11-27)
- **Legend:**
  - AI agent (AI · Sonnet or AI · Haiku);
  - MCP server, with its tools by name;
  - Code (not a tool);
  - Fake service;
  - eval only (greyed).
- **Generated from `AGENT_TOOLS` and the model constants in `llm.py`, never hand-written.** A test pins it.
- **Entry points:** Shopper chat, the Talk to a person button, the Pay (demo) button, and Order events (backend pipeline).
- **Chat path:**
  - Query understanding (rules; Haiku if unsure), with `northwind-catalog` · `eligible_products`;
  - the Shopper Assistant (Sonnet), with four MCP servers:
    - `northwind-catalog` (product reads and cart tools);
    - `northwind-rag` (`retrieve_context`);
    - `northwind-orders` (`get_order`, `request_return`; signed in);
    - `northwind-policy` (`evaluate_return_eligibility` and the policy resources; signed in);
  - the output check (Code);
  - the answer.
  - The assistant never calls the orchestrator.
- **Handoff path, no MCP:** handoff trigger (Code), handoff desk (Code), Care agent (Haiku), case queue (Code).
- **Checkout, no AI:** validate, inventory hold, fraud (Fake), payment authorize (Fake), inventory commit, payment capture (Fake), confirm.
- **Backend pipeline:** the orchestrator (Sonnet plus Haiku), the order agent (Haiku), then fraud, payment and carrier (Fake) and inventory (Code) through code ports, not MCP, then escalation, then the Care agent.
- **The partner endpoint** has `northwind-catalog` only. **The judge** is greyed out.
- **The design point:** money and stock are decided by code, never by a model.

## Mockup fixes for the build
- Drop "Signed in as staff (demo)", since there's no sign-in. Show "Demo console · read-only".
- The order counts and reasons come from the real data. The mockup's 75 / 900 split is invented; the recorded backend replay placed 950 of 1,000 with no human touch.

## Order of work
1. **Now, after SA-01 PR 2 ships:** the plan, the look (match `docs/design/staff/`), the views over real data (orders, the map from `tool_scopes`), sample traces, and the flag.
2. **After RECORD-ALL ships:** trace events, the durable stores, live highlighting, `demo-order`, the replay suites, the chat notice and the purge command — plus (2026-12-02) the per-query guardrails list, the slowed-down replay controls, cost and speed per query, and the "Why this answer" panel (items 6–9).
- Same look-first rule as SA-01. Window A and window B take turns on heavy runs.
