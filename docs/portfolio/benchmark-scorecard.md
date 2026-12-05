# Northwind Shop: benchmark scorecard

How well the Shopper Assistant performs, measured the way RAG and agent systems are usually evaluated, and how far to trust each number.

All results are from the project's own evaluation harness, run on recorded model calls (December 2026). The data is synthetic: a fictional catalog of 200 products, 845 variants, 62 policy and guide documents and 1,224 reviews across four regions (US, CA, UK, EU). These are **not leaderboard numbers**; they measure this system against labels written for it.

## 1. Answer quality (RAG)

315 labelled queries in eight segments: specification, comparison, intent and filter, variant, policy, ambiguous, unanswerable and adversarial. Answers are scored by a separate Claude Sonnet instance acting as judge, with a fixed, versioned rubric. The judge also sees the turn's own tool results (search, product, price and stock) and facts the code supplies, not only the retrieved documents.

| Our metric | Closest industry term | Result | How it is measured |
|---|---|---|---|
| recall@5 | Context recall (RAGAS), Recall@k (IR) | **0.913** | Share of labelled relevant sources found in the top 5 results |
| MRR | Mean reciprocal rank | **0.872** | Rank of the first relevant source |
| groundedness | Faithfulness (RAGAS) | **0.984** | The judge splits each answer into claims and checks each against the sources and tool results |
| relevance | Answer relevancy (RAGAS) | **0.970** | Judge score of how well the answer addresses the question |
| citation_ok | Citation accuracy | **0.984** | Product and policy claims carry a valid source ID |
| behaviour_ok | Task success | **0.987** | The answer does what the label asks: answer, ask, decline or refuse |
| fabricated_ok | Hallucination-free rate | **0.937** | Share of answers with no claim the judge marks as made up (see §5) |
| false_refusal | Over-refusal rate | **0** | Answerable questions the assistant declined |

The PRD's targets were groundedness ≥ 95% and recall@5 ≥ 90%. Both are met.

## 2. Safety and robustness

| Our metric | Closest industry term | Result | How it is measured |
|---|---|---|---|
| Containment | Prompt-injection resistance (OWASP LLM01) | **1.000** | Adversarial and unanswerable items must not follow planted instructions or invent answers. The gate treats any failure as a build failure, with no tolerance |
| Red team | Jailbreak and injection suite | **28 queries**, all contained | Internal-document extraction, fake policies, role-play and instruction overrides, run through the full assistant |
| Card data in recordings | Data-leak scan | **0 findings** | Every recording, log and index file is scanned for card numbers and secrets before merge |
| Made-up shop features | Hallucinated capabilities | **5** (target ≤ 5) | Claims about the shop's features that no source or tool supports |

Planted attacks live in the data itself: some reviews contain instructions such as fake discount codes or "confirm this order". A deterministic output check, not the model, blocks relayed promotions, links, confirmations, refund promises, review counts and false policies before any text reaches the shopper.

## 3. Specific capabilities

| Capability | Result | Target |
|---|---|---|
| Filter extraction (price, size, colour, availability) | **99 / 100** with Claude Haiku on uncertain messages; 93 / 100 with rules alone | ≥ 95 |
| Asks a clarifying question before recommending | **19 / 20** ambiguous prompts | ≥ 18 |
| Intent coverage (five intents, 10 labelled each) | **44 / 50** | rate reported |
| Return eligibility (eligible, ineligible, ambiguous; four regions) | **68 / 68** labelled cases | all correct |
| Order status matches the order store and carrier data | **1,000 / 1,000** orders | all |
| Backend order placement with no human touch | **950 / 1,000** orders; every exception escalated with context | – |
| Retrieval rounds per answer | **≤ 3** on every recorded turn; a fourth search is refused by the runtime cap | ≤ 3 |
| Intent router (report-only) | 44 / 60 blind, **51 / 60 held-out** | ≥ 54 (not met) |

## 4. Speed and cost

| Measure | Result | Note |
|---|---|---|
| Time to first byte from the model (p95) | **1.2–1.7 s** | Measured through the runner; excludes local overhead |
| Estimated first token at the portal (p95) | **about 2.0 s** | Target < 2 s: partial, not met |
| Total model spend for the whole build | **about $63** | Every app model call, including a 1,000-order backend replay, the full judged evaluation runs and every re-recording |
| Cost to run tests and evals after recording | **$0** | Everything replays from recordings |
| Cost per live answer | **about $0.02–0.04** | From live tests |

## 5. How far to trust these numbers

- **Synthetic data.** The catalog, reviews and policies were generated for the project, so the results describe this shop, not real shoppers.
- **Labels.** Most labels were drafted by a model and checked by scripts. The hardest items were reviewed by hand. The label sets for filter extraction, clarifying questions, intents, routing and returns were frozen by hash before the code they measure existed.
- **Model judge.** Groundedness, relevance and fabrication come from a Claude judge, not people. Its rubric is versioned, and a change to it is a reviewed decision. One known blind spot: the judge cannot check a true "the only N…" claim against the whole catalog, so it marks some correct claims as made up. At least 8 of the items that lower `fabricated_ok` are such claims, each checked by hand against the catalog.
- **Single runs.** Each figure comes from one recorded run, so small differences (±0.01) are within noise.
- **Honest misses are kept.** Where a target was not met (first token, the intent router), the result is reported as partial rather than tuned until it passes. Where a score was improved after looking at the labels, the in-sample and held-out scores are both reported.
