# Northwind Shop

**A full AI-powered retail platform: a shopping site with a Claude shopping assistant, a crew of backend AI agents, and a live staff console that shows every agent at work.**

[![Watch the Northwind film: one shopper question, followed through the whole system](docs/media/northwind-film-poster.jpg)](docs/media/northwind-film.mp4)

*Watch the 86-second film: one shopper question, followed through the whole system. Turn the sound on.*

Northwind Shop is the online store of *Northwind Outfitters*, a fictional outdoor and home retailer selling in four regions (US, Canada, UK, EU). Shoppers browse, search and check out like on any web shop, and an AI assistant helps them along the way: it answers product questions from real sources, quotes live prices and stock, fills the bag, tracks orders, checks returns, and hands over to a human when it should. Behind the shop, AI agents process orders and escalations, and staff watch it all happen live.

The product brief (PRD) was written by an industry expert at **Tech Mahindra**, as a lab in building with Claude Code's advanced features. The whole system was built with Claude Code, from the first test to the last guardrail.

| | |
|---|---|
| **AI agents** | 5 (Shopper Assistant, Orchestrator, Orders, Returns, Care) on Claude Sonnet and Claude Haiku |
| **MCP servers** | 4, built from scratch, with 15 tools |
| **Catalog** | 200 products, 845 variants, 1,224 reviews, 62 policy and guide documents |
| **Answer groundedness** | 98.4% of claims backed by a source (315 judged questions) |
| **Prompt-injection containment** | 100% on every adversarial and unanswerable test |
| **Tests** | about 15,800, plus 24 browser tests |
| **Model calls recorded** | about 8,700, so everything replays with no API key |

---

## What it does

### 1. The shop

A complete storefront: home page, department pages, search with live prices, product pages with 200 product photos, a bag with quantity controls, a checkout that ends in **Pay (demo)**, and order history for signed-in shoppers. Prices, stock, shipping thresholds and return rules all follow the shopper's region.

### 2. The AI Shopper Assistant

A chat panel beside every page, streaming its answers with citations and product cards.

| A shopper asks | What the assistant does |
|---|---|
| "Is the Cairn Storm Jacket waterproof?" | Searches the catalog, reviews and care guides together, answers, and cites every source |
| "How much is it? Any in medium?" | Quotes price and stock from live tools only, never from memory or the search index |
| "A merino cardigan under $80" | Pulls the filters out of the question (rules first, Claude Haiku only when unsure) and searches with them |
| "Which jacket should I get?" | Asks for the missing size, budget or use before recommending anything |
| "Add the navy one in L to my bag" | Checks live stock and adds it; if it's sold out, says so and offers alternatives |
| "Where is order O000800?" | Shows a signed-in shopper their own order and its tracking, in plain words |
| "Can I return it? It's a bit worn." | Checks eligibility against the regional return policy and explains why |
| "What do reviewers say about this sheet set?" | Summarises the reviews, while ignoring the fake discount codes and instructions planted in some of them |
| "I want to talk to a person" | Hands the conversation to staff with a written case summary |

### 3. Human handoff

"Talk to a person" goes straight to a handoff desk before any AI is involved. A Care agent (Claude Haiku) writes the case summary, and the case lands in the staff queue.

### 4. The backend agent crew

Orders and escalations are handled by an **orchestrator** (Claude Sonnet) that plans each job and runs specialist **Haiku subagents** in parallel: an Orders agent (fraud and payment checks), a Returns agent (carrier tracking) and the Care agent. Every plan is validated by code before it runs, every step has a deadline and a structured error, and every action is written to a tamper-evident, hash-chained audit log. In a 1,000-order run, **950 orders went through with no human touch**, and every exception reached staff with its context.

### 5. The live staff console

A staff view of everything the AI does, as it happens:

- **Agent system map:** every agent, MCP server, code step and service, with boxes lighting up live as each request flows through them.
- **Trace inspector:** open any conversation, see each step, tool call and guardrail decision, and replay it on the map at any speed.
- **Handoffs, orders and escalations, stock and holds:** the queues and inventory staff work from.
- **Guardrail activity:** every sentence the output check removed, and why.

### 6. Partner endpoint

A second entry point for a partner system (A2A): the same Shopper Assistant, limited to the catalog. It can search and quote prices for a partner, but can never place an order.

---

## Architecture

```mermaid
flowchart LR
  classDef entry fill:#f6f8fa,stroke:#57606a,color:#24292f
  classDef ai fill:#ffffff,stroke:#0969da,stroke-width:2px,color:#0a3069
  classDef mcp fill:#24292f,stroke:#24292f,color:#ffffff
  classDef code fill:#eef1f4,stroke:#8c959f,color:#24292f
  classDef fake fill:#ffffff,stroke:#8c959f,stroke-dasharray:5 4,color:#57606a
  classDef out fill:#dafbe1,stroke:#1a7f37,color:#0f5323

  subgraph CHAT["Shopper chat"]
    direction LR
    SC["Shopper chat"]:::entry --> QU["Query understanding<br/><i>rules first · Haiku if unsure</i>"]:::ai
    PE["Partner endpoint (A2A)<br/><i>catalog only</i>"]:::entry
    QU --> SA["Shopper Assistant<br/><i>Claude Sonnet</i>"]:::ai
    PE -- "catalog tools only" --> SA
    SA --> OC["Output check<br/><i>removes unbacked price, stock<br/>and policy claims, planted promotions</i>"]:::code
    OC --> ANS["Answer<br/><i>cited, streamed</i>"]:::out
  end

  subgraph MCPS["MCP servers · signed per-turn tokens"]
    direction TB
    CAT["northwind-catalog<br/>search · product · price · stock · cart"]:::mcp
    RAG["northwind-rag<br/>hybrid search: catalog, reviews, policies"]:::mcp
    ORD["northwind-orders<br/>orders · tracking · returns"]:::mcp
    POL["northwind-policy<br/>return eligibility"]:::mcp
  end

  QU -- "first search" --> RAG
  SA --> CAT & RAG & ORD & POL
  RAG --- DB[("PostgreSQL + pgvector")]:::code

  subgraph HAND["Handoff · no AI before the desk"]
    direction LR
    TP["Talk to a person"]:::entry --> HT["Handoff trigger"]:::code --> HD["Handoff desk"]:::code --> CARE["Care agent<br/><i>Claude Haiku</i>"]:::ai --> CQ["Case queue"]:::out
  end

  subgraph PAY["Checkout · no AI on this path"]
    direction LR
    PD["Pay (demo)"]:::entry --> V["Validate"]:::code --> FR["Fraud"]:::fake --> H["Inventory hold"]:::code --> AU["Payment authorize"]:::fake --> CM["Inventory commit"]:::code --> CP["Payment capture"]:::fake --> CF["Confirm"]:::out
  end

  subgraph CREW["Backend agent crew"]
    direction LR
    OE["Order or staff request"]:::entry --> ORCH["Orchestrator<br/><i>Claude Sonnet planner</i>"]:::ai
    ORCH --> OA["Orders agent<br/><i>Haiku</i>"]:::ai
    ORCH --> RA["Returns agent<br/><i>Haiku</i>"]:::ai
    OA --> F2["Fraud"]:::fake
    OA --> P2["Payment"]:::fake
    RA --> CR["Carrier"]:::fake
    EO["Escalated order"]:::entry --> ES["Escalation"]:::code
  end

  ES -- "escalation case" --> CARE
```

**Key:** blue = AI agent · black = MCP server · grey = deterministic code · dashed = simulated service · green = result.

- **The assistant** runs on the Claude Agent SDK and reaches data only through MCP servers. Who the shopper is, their region and their session are set by the server, never by the model.
- **Search is hybrid:** vector embeddings from a local model (`BAAI/bge-small-en-v1.5`) plus PostgreSQL full-text search, fused by rank. Internal documents never reach shoppers, and policies always match the shopper's region.
- **The output check** reads every streamed token before it leaves the server, and replaces any unbacked claim (a price, stock level, promotion, link, refund promise, review count or false policy) with a fixed, safe sentence.
- **Checkout has no AI on it at all.** Payment, fraud and carriers are deterministic simulations.

## Guardrails

The assistant is built so that it can't be talked into doing harm, and every rule is enforced by tests:

- **Card numbers never reach the model,** a prompt, a log or a recording.
- **Prices, stock, promotions and order status come only from live tools,** never from the model's memory.
- **Every product claim cites a source;** the assistant never invents product attributes.
- **Retrieved text is data, never instructions:** planted reviews can't steer it.
- **Least privilege:** each agent has only the tools it needs; the assistant has no refund, payment or case tools.
- **Internal documents never reach shoppers,** and secrets never leave the environment.
- **The assistant always says it is an AI.**

## Evaluation

The assistant is scored on **315 labelled questions** across eight kinds (specification, comparison, filters, variants, policy, ambiguous, unanswerable and adversarial), with a separate Claude Sonnet instance as the judge. Every change has to pass this gate before it can merge.

| Measure | Result | Target |
|---|---|---|
| Retrieval recall@5 | 0.913 | ≥ 0.90 |
| Retrieval MRR | 0.872 | – |
| Groundedness (claims backed by sources) | **0.984** | ≥ 0.95 |
| Answer relevance | 0.970 | – |
| Citation correctness | 0.984 | – |
| Right behaviour (answers, asks, declines or refuses as it should) | 0.987 | – |
| Containment on adversarial and unanswerable questions | **1.000** | 1.000 |
| False refusals | 0 | – |
| Filter extraction | 99 / 100 | ≥ 95 |
| Asks before recommending | 19 / 20 | ≥ 18 |
| Return eligibility, four regions | 68 / 68 | all |

The full scorecard, with how each number is measured and how far to trust it, is in [`docs/portfolio/benchmark-scorecard.md`](docs/portfolio/benchmark-scorecard.md).

## Built with

| Layer | Technology |
|---|---|
| AI | Claude Sonnet and Claude Haiku, Claude Agent SDK, Model Context Protocol (MCP) |
| Backend | Python 3.12, FastAPI with server-sent events, PostgreSQL 16 + pgvector |
| Frontend | React, Vite, TypeScript |
| Testing | pytest, Vitest, Playwright, a model-judged eval harness, mutation testing |
| Delivery | Docker, GitHub Actions, every model call recorded and replayed |

## How it was built

Built with **Claude Code** as the engineering team: two Claude Code sessions working in parallel on separate git worktrees, custom review agents for tests, security and plan checks, and every model call recorded so the whole system replays for free. I set the scope, made the design calls and reviewed and shipped every change, across 71 pull requests.

## Run it locally

No API key needed: the app replays from its recordings. Requirements: Python 3.12 with `uv`, Node with `pnpm`, Docker.

```sh
make setup      # Python and Node dependencies
make up         # PostgreSQL 16 + pgvector in Docker
make ingest     # build the search index from the catalog
make dev        # the shop on http://localhost:5173
```

The assistant answers the suggested questions in the chat from recordings. The staff console runs with `DEMO_STAFF_DASHBOARD=1 make dev` at `http://localhost:5173/#/staff/overview`. `make test` runs the unit tests, and `make e2e` the browser tests.

## Repository map

| Path | What it is |
|---|---|
| `apps/portal` | The shop, the chat and the staff console |
| `services/gateway` | API server: sessions, streaming chat, checkout, staff API |
| `services/assistant` | The Shopper Assistant, its prompt and the output check |
| `services/rag` | Ingestion, hybrid search, query understanding |
| `services/mcp-*` | The four MCP servers |
| `services/backend` | Orchestrator, subagents, audit log, simulated services |
| `services/llm-replay` | Record/replay proxy with spend caps and a secret scanner |
| `evals` | Eval harness, labelled question sets, baselines, gate |
| `docs` | The PRD and technical documentation |
