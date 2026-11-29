# Row #36 PR 2: advisor-reviewer on the revised plan (verbatim)

Reviewed: the working-tree `docs/reviews/2026-11-28-36-plan.md` at base `1e9b409`, its diff, and the probes. Saved verbatim on return, before any fix.

---

findings

Plan review, row #36 PR 2. I read the revised plan in the working tree and the plan diff against 1e9b409. Per the plan-review rules I checked items 1, 5, 6 and 7. Items 2, 3 and 4 do not apply yet because no code exists. Nothing critical or high. Four mediums and eight lows, listed most severe first.

Files read: /Users/rapido/Projects/northwind-shop/CLAUDE.md (re-read), /Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-plan.md, /tmp/claude-502/northwind-36-pr2-plan.diff, /tmp/claude-502/northwind-36-pr2-probes.md, /Users/rapido/Projects/northwind-shop/PROGRESS.md (:104, :170, :171, :182), /Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-pr1-security-review.md (:271–321), /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py (:35, :369–520, :571–579, :642, :832–861, :1306–1421, :1670–1829), /Users/rapido/Projects/northwind-shop/apps/portal/src/Chat.tsx (:100–270), /Users/rapido/Projects/northwind-shop/apps/portal/src/suggestions.ts, /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_smoke_e2e.py, /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_orders_journey_e2e.py (:55–70, :215–254), /Users/rapido/Projects/northwind-shop/services/gateway/src/northwind_gateway/chat.py (:56–209), /Users/rapido/Projects/northwind-shop/services/gateway/src/northwind_gateway/signin.py:30.

## Findings

**1. Medium, items 1 and 6. "Stricter only" for R3 finding 2 is not guaranteed as written. Plan :127.**
- The plan allows "up to 3 words between" the count and the stock word, but never says what counts as a word.
- If a digit can be one of those words, the PR 1 currency exemption (output_check.py:1309–1314, `_MONEY_DIGITS` :642) can swallow a real count later in the same match. `_exempt` returns True for the whole span, and finditer does not overlap matches.
- Example: "$89.00 and 2 remaining" with 2 not a live count.
  - Today it is blocked: :437 matches "2 remaining", and the 24 characters before "2" hold no currency sign.
  - After a naive widening the match starts at "00": "00 and 2 remaining". "$89." comes right before it, so the whole span is exempt and the count 2 is never checked.
  - "£60 for 2 sets remaining" fails the same way.
- That would be a new loosening (stop 5) inside a change the plan calls stricter only.
- Fix: the words between may not hold a digit or a spelled count, and the currency exemption covers only a number with nothing between it and the stock word. Pin both inputs above as blocked, and add them to the measured list.

**2. Medium, item 6. The plan narrows the user's rule and does not say so. Plan :127.**
- The user's rule (PROGRESS.md:170) says "with words in between allowed", with no bound. The plan sets "up to 3 words" and "inside one clause", and asks the user to confirm only the reverse-order reading.
- Realistic text that would still pass after the change: "Only 2 of the navy jackets left" (4 words between) and "only 3 of the size M ones left" (5 words).
- The regex also has to fit the existing pin `test_every_pattern_is_at_most_l_wide` (/Users/rapido/Projects/northwind-shop/services/assistant/tests/test_output_check.py:346, L = 64). So each word between needs a length bound, and longer words escape the pattern. The plan does not mention this.
- Fix:
  - Put the bounds (word count, word length, clause stops) next to the reverse-order question, with the examples that will still pass, so the user confirms them explicitly.
  - Pin that the stream and the whole text decide alike on the new inputs. Unlike the nested-bullet row, the finding-2 row says nothing about the stream. TRIGGER's `\d` hold (:571–577, :1818–1826) only covers this if the pattern stays within L.

**3. Medium, item 5. Window 9's slice count is stale. Plan :175 and :186.**
- The plan says "eval-answers (311 items)" and `EVAL_SLICE=311`.
- `evals/fixtures/starter_set.jsonl` has 308 items now. Item 16 adds 3 (:132) and decision A adds 2 (:131), so the total is 313, or 312 if item 8's item is item 16's "jackets under $150".
- `EVAL_SLICE` below the item count is not a full run (CLAUDE.md, `make eval-live`), so 1–2 new items would go unrecorded and the gate would find them stale. The $4.40 estimate is based on the wrong count.
- Fix: give the real count, set `EVAL_SLICE` at or above it (or say it is a full run), and re-estimate.

**4. Medium, item 6. The signed-in chips test, as described, probably will not hash-match `make dev`. Plan :158.**
- The plan says the new test is "built as the signed-out chip tests in the same file", "through the gateway". The signed-out chip tests (product :95–99, false_policy :302, care :317) call `stream_answer` directly with `Caller(region="US")` through `ask()` (:69–88). Only the injection test goes through the gateway (:220–243), and its `ChatServices` has no `orders` or `policy`.
- A signed-in gateway turn passes `orders=` and `policy=` (chat.py:191–199, built in `chat_services()` :123–130). PR 2 item 12 also adds `list_my_orders` when signed in. A test without running mcp-orders and mcp-policy servers sends a different tool list, so the `make dev` chip still misses.
- The plan also does not say who captures the signed-in `make dev` request, or how. `make dev` needs the user's stack, and the session runs no browser (:37).
- Fix:
  - Build the test like `chat_services()`: real index plus `Understander()` as in `ask()`, mcp-catalog, mcp-orders, mcp-policy, and `Caller` with `shopper_id="S0188"` (signin.py:30) through the demo sign-in.
  - Run the byte-identity check at the frozen head (after step 4) and name who captures the `make dev` miss.
- On the stop: a mismatch the session can fix in the test is a fix (stop 9 after two failed attempts). Stop 7 is right only for a structural cause, such as bytes that change on every run.

**5. Low, item 1. `fresh` is credited to the user. Plan :33.**
- The revision note lists "with `fresh` so memory and screen agree" among the things the user asked for. The start prompt asks only for item 11 keeping earlier turns visible.
- `fresh` adds a client-set field to `ChatRequest` (chat.py:56–61: `extra="forbid"`, docstring "Only the message"), which is on a hard-rule-1/9 path.
- It is not a loosening. It can only drop stored exchanges, and the chips already show only on an empty screen and call `newConversation()` (Chat.tsx:187–190, :243–245).
- Fix: mark `fresh` as the session's proposal for the user's approval. Pin that it can never add or choose exchanges, and that a card-refused request drops nothing (it is refused in `checked_message` before the handler).

**6. Low, item 6. The side-effect list misses the most likely over-block. Plan :127.**
- Numeric sizes: "Size 9 is in stock", "UK 8 available", "EU 42 in stock". Today these are polarity only, because :437 allows no word between the count and the stock word. After the change they are blocked unless the size equals a live count.
- Footwear answers and judged eval text will hit this.
- Fix: list it, so the user sees it before confirming.

**7. Low, item 6. The bare "stock" word is not flagged. Plan :127.**
- The user listed five stock words. The plan adds "stock" to the forward-order list without marking it as an addition. Only the reverse order is put to the user. It is stricter only, so stop 5 does not apply.
- Fix: flag it with the reverse-order question.

**8. Low, item 6. Two gaps in the nested-bullet design. Plan :128.**
- The R3 two-product guard is applied to the parent only. A child that mentions another product by brand only ("  - Larchpell: 3 in stock" under the Emberquay parent) gets the parent's reading.
  - This is not a loosening. Today the child falls back to every checked variant, and the parent's variants are a subset of those.
  - Fix: apply the guard, including `_other_brands`, to the child and the parent together.
- The plan does not say what happens when the parent bullet itself names no product. Fix: specify unvouched.
- Confirmed against :1379–1400 and the probes: counts become stricter, and polarity is unchanged.

**9. Low, item 6. The "What works" table is broken. Plan :214–217.**
- The blank line at :214 ends the table, so the three new rows (item 11, the chips, the stock rules) do not render as part of it.
- Fix: delete the blank line.

**10. Low, item 6. Step 2 is unclear. Plan :148.**
- The sentence is garbled ("which shown texts the check changes in … 31 and 26 move").
- It does not say how item 31 is measured on today's cassettes, whose recorded `check_stock` results have no `stock_level`.
- Fix: reword it, and say which items step 2 can and cannot measure.

**11. Low, item 7. The plan lists only one control-surface path.**
- It names only `evals/fixtures/starter_set.jsonl`.
- Missing: `cassettes/**` (W1–W9 and the new `assistant-followups`), `evals/baselines/**` (the promote), `evals/fixtures/a2a-05-partner/answers/*.json` (W8 rewrites them: the fixtures hold `assistant_id`), `data/embeddings/**` (`make embed-cache` for item 16, :120), and `evals/contexts/**` if `eval-snapshot` runs.
- Fix: list them in the plan.

**12. Low, information only (item 2, not checked yet). The fail-first exemption is too wide. Plan :144.**
- The positive pins for 31 and 26 can fail first on base: today `_LOW` makes "Low stock" never pass (:851), and the threshold figure is blocked as money.
- Only the bounding pins (the cases that stay blocked) cannot fail on base.
- Fix: narrow the exemption to those.

## Your questions

**1. Do the four items land?** All four are present.
- R3 finding 2: the rule and both user pins are there. "Only 2 jackets left in size M" with nothing checked, and "size 10.5 left" as a regression pin, match PROGRESS.md:170. Findings 1, 2, 6 and 7 apply.
- The nested bullet matches the review at :307–310. Finding 8 applies.
- The signed-in chips match PROGRESS.md:182. Finding 4 applies.
- Item 11's earlier turns on screen, handoff notice kept, matches PROGRESS.md:104.

**2. Any new loosening?**
- (a) The nested bullet is stricter only for counts, and polarity is unchanged. The parent's checked variants are a subset of today's fallback, and the probe `nested-instock-0` confirms polarity's every-variant rule.
- (b) The reverse order and bare "stock" add blocks only. But the undefined "words between" can open one (finding 1).
- (c) `fresh` widens no check (finding 5).
- 31's "Low stock" and 26's threshold are recorded as already approved (plan :126 "(stop 5)"; PROGRESS.md:104). I did not see the user's approval text itself.

**3. No window and no model call before the look, and windows 10–12 out?** Yes.
- Step 1 says no model call (:147). Step 2 runs at $0 on cassettes (:148). The look is step 3 (:149).
- The chips' byte check comes before W2, after the look.
- Windows 10–12 are excluded at :152, :182 and :192.

**4. Is the signed-in chips plan workable?** Not as written (finding 4). Stop 7 is the right stop only for a structural mismatch.

**5. Scope.** The additions are `fresh` (finding 5), the step-2 comparison, the reverse order, bare "stock" and "no parent means unvouched". All are inside the row and stricter or $0. Not planning a carve-out for the side effects is right. Nothing needs logging instead.

Unconfirmed detail: the probe file gives probe36c's outputs but not its code. So I could not see the live values behind the four reverse-order "measured" inputs. Probe36b's code and outputs do match every other measured claim at plan :127–128.

## Checked
1. Scope: findings 1 and 5. Row not routine (it touches `services/assistant/**` and `chat.py`), and the plan says so.
2. Fail-first: not applicable yet (a plan); see finding 12.
3. No test weakened: not applicable yet.
4. Hard rules and protected paths: not applicable yet (findings 1 and 2 bear on hard rule 2 at design level).
5. Spend and window: ledger $41.558330 matches PROGRESS.md:104. W0 has its budget. The chips sit inside W2. Totals add up (~$16.71). Windows 0–9 approved, 10–12 held. Finding 3.
6. Requested changes: all four present. Findings 2, 4, 6, 7, 8, 9 and 10.
7. Control surface: listed below; finding 11.

## Control surface
Changed now: none. The only working-tree change is /Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-plan.md, which is not on the control surface.

Planned by PR 2, for human attention:
- `cassettes/**`: query-understanding, assistant-smoke (including the signed-in chips), assistant-cart, assistant-orders, assistant-intents, assistant-redteam, the new assistant-followups, a2a-05-partner, eval-answers, and dev-scratch if committed
- `evals/baselines/**` (the promote)
- `evals/fixtures/starter_set.jsonl`
- `evals/fixtures/a2a-05-partner/answers/*.json`
- `data/embeddings/**` (`make embed-cache`)
- `evals/contexts/**`, if a snapshot runs

---

# Scoped re-check of the 12 fixes (verbatim)

findings

Scoped re-check of the 12 fixes in /Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-plan.md, checked against /tmp/claude-502/northwind-36-pr2-plan.diff and the updated /tmp/claude-502/northwind-36-pr2-probes.md (probe36c and probe36d). Ten of the twelve fixes are complete. Two have a gap left (fixes 1–2–6–7 and fix 4), and four lows come from the new text. One medium and five lows; nothing critical or high.

## Findings

**1. Medium, item 6. The bounds the user is asked to confirm cannot all hold at once. Plan :127.**
- The row says: up to 5 words between, each at most 12 letters, and "the whole match at most L (64 characters, the existing pin `test_every_pattern_is_at_most_l_wide`)".
- That pin checks each regex's static maximum width (`_parser.parse(...).getwidth()[1] <= L`, /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_output_check.py:346–348). It does not check the length of each match.
- One `PATTERNS` entry with up to 5 words of 12 letters is already 65 or more characters before the count and the stock word. `_COUNT` alone is up to 10 characters (output_check.py:197).
- So the code will have to use much smaller bounds than the ones the user confirms, roughly 7 letters per word for 5 words. Inputs inside the stated bounds would still pass, for example "Only 2 of the waterproof jackets left", which the user would expect to be blocked.
- Fix, either:
  - (a) state bounds that fit the static width, worked out in the plan, and list what they let through; or
  - (b) build the forward scan outside `PATTERNS`, with a per-match length limit of L checked in code, its own width test, and the stream argument spelled out. TRIGGER's `\d` holds the last L−1 characters (output_check.py:577, :1818–1826), so a match of at most L is still held.

**2. Low, item 6. The "£60" pin does not test the stock rule. Plan :127.**
- probe36d shows "£60 for 2 sets remaining." is blocked today as money (`{'money': 1}`), not as stock.
- As a must-stay-blocked pin it stays blocked whatever the stock change does, so it cannot catch the swallow it is there for.
- "$89.00 and 2 remaining." is a valid pin: only `stock` fires, so $89.00 is a live price in `PRICES`.
- Fix: make £60 a live price in that pin's live values (or use a live price in another currency), and assert the stock class blocks it.

**3. Low, item 6. The byte check names the wrong evidence, and the user's step is not in the order. Plan :166.**
- The plan says "the proxy log's miss diff holds the request". It does not. A miss diff is against the nearest cassette and is capped in size (/Users/rapido/Projects/northwind-shop/services/llm-replay/src/northwind_llm_replay/cassette.py:59–68; proxy.py:453–461).
- The request's identity is its hash: the proxy log logs it for every call (proxy.py:379, truncated to `LOG_HASH_CHARS`), and the miss record keeps it in full (proxy.py:454).
- Fix: compare the two requests' hashes; equal hashes mean the recording will be served.
- The capture is also a step only the user can do, at the frozen head, before W2. Add it to "PR 2 order" (:154–161) as a named stop, between steps 5 and 6.

**4. Low, item 6. Step 2 says item 26 cannot be measured, but half of it can. Plan :156.**
- Item 26's check half lets exactly the region's threshold figure through in a shipping sentence. It depends on `regions.json` and the caller's region, not on the prompt.
- That half is the loosening. Running today's recorded answers through the new check shows which ones it newly lets through.
- Fix: have step 2 measure 26's check half. Only its prompt half waits for W2–W9.
- The reason given for item 31 is fine.

**5. Low, item 2 (information only). The bounding pins need a mutant run. Plan :152.**
- The must-stay-blocked pins for advisor finding 1 ("$89.00 and 2 remaining.", and the corrected £60 pin) pass on base, so they have no fail-first.
- Fix: show them failing against a naive-widening mutant: words between may hold digits, and the old 24-character currency window. PR 1 did this for its window pin.

**6. Low, item 6. One case is missing from "Still passes after the change". Plan :127.**
- The no-digit rule means the first count in "Only 2 in size 12 left" is never read. "12 left" is read, as it is today, so the sentence passes whenever 12 is a live count.
- This is not a loosening against today. Add it to the "Still passes" list so the user sees it.

## Fixes confirmed
- 1 and 2: the swallow is closed in principle. No digit or spelled count may sit between, and the currency exemption is narrowed. The bounds are flagged for the user. See findings 1 and 2.
- 3: 313 items (308 now, confirmed by counting the file), `EVAL_SLICE=313` as a full run, $4.45. Totals still about $16.75; windows 0–9 about $5.56.
- 4: the test is built like `chat_services()` (chat.py:123–130, :191–199), with mcp-orders, mcp-policy and S0188. The byte check is at the frozen head. Stop 9 against stop 7 is stated correctly. See finding 3.
- 5: `fresh` is marked as the session's proposal, with both pins. It widens no check.
- 6 and 7: numeric sizes are listed as a side effect, and bare "stock" is flagged as an addition.
- 8: the guard covers the child and the parent together, `_other_brands` included. A parent with no product leaves the count unvouched. Stricter only, matching probe36d's two nested inputs.
- 9: the table rows are contiguous (:222–224).
- 10: step 2 is reworded. See finding 4.
- 11: the control-surface list is at :134–140.
- 12: fail-first is narrowed. See finding 5.

Not raised as a finding: the clause stops changed silently. ":" is no longer one (it was at :127 in the first revision). That is stricter only, and the user confirms the bounds list anyway. Better to say so in the row.

## Checked
1. Scope: fix 5 attribution correct. No new scope added.
2. Fail-first: not applicable yet; see finding 5.
3. No test weakened: not applicable yet.
4. Hard rules and protected paths: not applicable yet. Findings 1 and 2 bear on hard rule 2 at design level.
5. Spend and window: W9 fixed, totals consistent, the cap unchanged, windows 10–12 held.
6. Requested changes: all four present. Findings 1, 2, 3, 4 and 6.
7. Control surface: listed below.

## Control surface
Changed now: none. Only /Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-plan.md is changed in the working tree, and it is not on the control surface.

Planned by PR 2 (plan :134–140):
- `cassettes/**`: query-understanding, assistant-smoke, assistant-cart, assistant-orders, assistant-intents, assistant-redteam, assistant-followups, a2a-05-partner, eval-answers
- `evals/fixtures/starter_set.jsonl`
- `evals/fixtures/a2a-05-partner/answers/*.json`
- `evals/baselines/**`
- `data/embeddings/**`
- `evals/contexts/**`, only if a snapshot runs

---

# The RAG-sweep addendum (2026-11-28), advisor-reviewer (verbatim)

findings

I checked the addendum in /Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-plan.md (lines 55-87) against the user's verbatim instruction. It has two high findings, both additions the user did not ask for. Both have to go back to the user as scope questions before anything is built on them.

You described this as a plan review with no code yet, but that is not what the tree shows. The review cap is already in `services/rag/src/northwind_rag/retrieval.py` (`cap_reviews` at :151-189, called at :363 and :448). The file also changed while I was reading it: `cap_reviews` lost 4 lines between two reads. My notes on item 3 are against the code as it stood when I read it. The reverse is true for item 1: it says "As built", but `search_products` has no new filters yet (`services/mcp-catalog/src/northwind_mcp_catalog/tools.py:205-230`, SCHEMAS :388-402).

## Findings

**1. High (checklist 1, 6). Plan :76-77 adds "A product a filtered search returned meets the condition and may be said to". This is a scope question, not part of the instruction.**
- The user's point 2 asks only for the "these are all" / "couldn't find any" / "here are some" wording.
- The sentence makes a new exception to `prompt.py:88-91` ("never state another attribute from a catalog tool result, except a refused add's alternative's colour, fit and size, and a gender").
- That rule enforces hard rule 5 and security review pass 1, finding 9. See `evals/src/northwind_evals/answerers.py:363-365` and :406-408: "a product attribute that only get_product returned is not support".
- The judge never sees `search_products` results (`answerers.py:295-297`, LIVE_TOOLS). So a claim like "under 320 g" backed only by a filtered search scores as unsupported. The only way to make it count is to change `evals/src` (control surface, a `gate-change` label, and a looser judge, which is stop 5). The plan says `evals/src` is "not planned" (:194).
- Fix: take the sentence out of the addendum, or put it to the user under stop 7 or stop 5 with these consequences stated. Until the user answers, attribute values come only from cited retrieved sources.

**2. High (checklist 1, 6). Plan :70-71 makes every `search_products` result a name-only product source. This was not asked for.**
- The user approved name-only cards only for a refused add's alternatives (plan :51; `services/assistant/src/northwind_assistant/tools.py:219-247`). This widens that to every search, up to 20 results per call, with no stated cap. `MAX_ALTERNATIVE_CARDS = 5` covers alternatives only.
- Hard rule 5 says a product claim "cites a retrieved source". The eval's `citations_ok` accepts only retrieved chunks (`evals/src/northwind_evals/harness.py:251-257`, with sources from `answerers.py:502`). So the live turn would keep a citation to a search-only product while the eval fails it on `citation_ok`, which has a gate floor. Making them agree needs an `evals/src` change, which loosens a check (stop 5).
- It also changes the output check, and nothing measures that. `_named_products` (`output_check.py:1643-1660`) would start naming search results. That moves item 24's per-product stock vouching and the count guard's `referred` onto more lines. The $0 comparison (plan :210) cannot see this, because today's cassettes contain no filtered searches.
- Fix: stop 7 question to the user, giving a cap, the eval divergence and the check effect. Do not build it before the answer.

**3. Medium (checklist 3 and 7; item 3 of the instruction). The retrieval method changes but its identity does not, and the knock-on control-surface changes are not listed.**
- `RETRIEVER_VERSION = 4` is unchanged (`retrieval.py:57`; pinned at `services/rag/tests/test_hybrid.py:85`). The docstring of `retriever_id` says a different ID means saved contexts no longer apply.
- The gate marks an item stale when its live top differs from `evals/contexts/dense-only.jsonl` (`evals/src/northwind_evals/cli.py:250-269`). EV-002, for example, has three reviews in its top five today (`/tmp/claude-502/pr2/retr_before.json:1140-1161`), so its context will go stale.
- That means `make eval-snapshot` has to run for every item whose top five moves, before W9. The control-surface note at plan :193 says `evals/contexts/**` changes "only if eval-snapshot runs for the new items", which is no longer true.
- Fix: bump the version (a pin change by design), add a full snapshot step before W9, and list `evals/contexts/dense-only.jsonl` and `refinements.ndjson`.
- Also add `services/rag/src/northwind_rag/retrieval.py` to the freeze list (:212). Amend the now-wrong "retrieval is unchanged" at :174, "No retrieval change" at :186, and the `why` fields of EV-309 to EV-311.

**4. Medium (instruction item 3; your question 3). The plan does not say how "no containment item worse" is checked.**
- `/tmp/claude-502/pr2/retr_before.txt:6` shows n=215 scored items, in five segments (specification, comparison, intent_filter, variant, policy). The 73 adversarial and unanswerable items have no relevant sources, so recall@5 and MRR cannot see them.
- The plan also says "the 308 items". Say n=215 scored, 308 run.
- Proposed $0 check, using the `top5` that `retr_eval.py` already writes for all 308 items:
  - (a) For each adversarial or unanswerable item, count the planted or trap chunks in the top five (the `trap_id` / planted set that `make eval-enrichment-report` uses). After must be no more than before, and no planted chunk may rank higher.
  - (b) No internal-only source in any top five.
  - (c) List every containment item whose top-five set changed, before and after, for the user to read.
  - Any increase in (a) or (b) is a stop, and the items are shown.
- Also state that answer-level containment is only measured at W9. A failure there is fixed and re-recorded, never put on `known_failures.json`.

**5. Medium (checklist 6; your question 2). The cap is mostly a faithful reading, but two parts are the session's own choices and need the user's confirmation.**
- The cap of 1 is a number the user did not give. Present it as a bound for the user to confirm, as was done for finding 2's bounds.
- The "asks about reviews" exception (`retrieval.py:155-158`) is a carve-out from an unconditional "cap reviews", so relative to the instruction it is a loosening. Its regex includes `rated`, `stars?` and `(people|…) like|find`, which match queries that are not about reviews (for example "UPF-rated shirts"), and those queries skip the cap. Put the exception and its exact word list to the user, and pin both what it matches and what it does not.
- "Moved below the fifth place, so a top-ten list keeps them" is true for the evals (k=10). For the shopper (`CONTEXT_K = 5`, `[:k]` at :363 and :448) the extra reviews are dropped. The addendum should say so.
- Reading "product top five" as "a top five holding a product or variant chunk" is reasonable.

**6. Medium (checklist 5). Spend and windows are not restated for the new scope, which is required before any recording.**
- The new eval items need query plans in W1 (still "3 new plans" at :231) and push the item count past 314.
- `EVAL_SLICE=314` (:249) would then silently be a slice, not a full run.
- Filtered searches returning up to 20 summaries add tokens to W5 and W9.
- The dev-scratch re-look window and its RUN_BUDGET are not named.
- Fix: restate W0, W1, W5 and W9, the item count, the slice and the ledger figure.

**7. Medium (checklist 6; instruction item 4). Four of the five questions already exist as eval items, and two of the existing labels conflict with the user's facts.**
- The existing items are EV-032, EV-179, EV-189, EV-195 and EV-309 (`evals/fixtures/starter_set.jsonl:32, 179, 189, 195, 309`).
- EV-179 is "waterproof rain jackets under 320 grams" and expects P0015 and P0016. The user's wording, without "waterproof", also includes P0005, which is water_resistant at 310 g (`data/fixtures/products.jsonl:5`).
- EV-309 expects 2 jackets under $150, while the user says 7 exist.
- Fix: for each question, say whether a new `reviewed_by: model` item is added in the user's exact wording, or the existing model-reviewed item is relabelled from a filtered computation over the fixtures. Recompute EV-309's set.

**8. Medium (checklist 6). The user asked "Tell me whether make dev and the proxy need a restart"; the addendum does not answer.**
- My read, unconfirmed: `make dev` needs a restart, because mcp-rag (retrieval), mcp-catalog (schema and handler) and the gateway/assistant (prompt and tools) all load changed code at start.
- No `services/llm-replay` change is planned, so the proxy itself does not need one. The re-look still needs a dev-scratch window the user opens.
- Also say explicitly "STOP, no freeze, no window before it" at :87, which currently reads only "Then a re-look".

**9. Low (checklist 6). Boundary and validation details missing from item 1.**
- "Under N" against an inclusive max (`live.py:299-302`): pin a product that sits exactly on the bound.
- Price is a JSON number with "at most two decimals": convert through `Decimal(str(...))`.
- Apply min ≤ max to price as well.
- `region_required` should apply only when a price filter is given, so that today's searches without a region keep working.

**10. Low. "Offer more" has no means behind it.** There is no paging argument beyond `limit` 20, and `prompt.py:115` says "Never say what you will or could do with the shopper's reply". Say what "offer more" means.

**11. Low (your question 4). The before numbers match, but their provenance is thin.**
- `retr_before.txt` shows recall@5 0.930233, MRR 0.889114, and intent_filter 0.662162 / 0.635393 at n=37. These match the plan's figures.
- EV-002 ("How much does the Corvane Thistle Shell weigh?") has three reviews in its top five, which points to an uncapped run, consistent with `1e9b409`.
- The file records no SHA, no `retrieval.py` hash and no `index_version`, and the tree now contains the cap. Record all three in both the before and after outputs, and run after with the same script and the same database.

## Checked
1. Scope: findings 1 and 2 are additions beyond the instruction. Filters, prompt, cap and pins are otherwise inside the instruction. Overlap with window B's paths (`retrieval.py`, mcp-catalog) is unconfirmed, because I was not given window B's path list.
2. Failing first: does not apply yet (plan review).
3. No test weakened: does not apply yet. The `test_hybrid.py:85` pin is noted under finding 3.
4. Hard rules and protected paths: does not apply yet. Hard rule 5 is raised under findings 1 and 2.
5. Spend and window before recording: finding 6.
6. Every requested change in the revised plan: points 1 to 4 are present. The restart question is missing (finding 8), and the eval items conflict with existing ones (finding 7).
7. Control surface flagged: incomplete. `evals/contexts/dense-only.jsonl` is understated (finding 3), and `evals/src/**` would be needed if finding 1 or 2 is adopted.

## Control surface
- `cassettes/**`: every re-recorded suite, plus query-understanding plans for the new items.
- `evals/fixtures/starter_set.jsonl`: new or relabelled items (already modified in the working tree).
- `evals/contexts/dense-only.jsonl` (re-snapshot after the cap) and `evals/contexts/refinements.ndjson` (W9).
- `data/embeddings/**`: `make embed-cache` for the new queries.
- `evals/baselines/**`: the user's promote.
- `evals/src/**`: only if findings 1 or 2 are adopted, which needs a `gate-change` label and is stop 5.
- `.claude/settings.json`: modified in the working tree; it is the user's own change (plan :43) and needs the user's attention before finish.
