# Row #36 PR 2: security-reviewer (verbatim)

Diff: `/tmp/claude-502/northwind-review-36pr2-security.diff` (base `1e9b409`, the uncommitted working tree, 80 files; the
user's own Claude settings change and new hook left out). The first run stopped on an API error (ENOTFOUND) and was
resumed; the diff was refreshed between the two with records only (PROGRESS.md, the fail-first log).

---

Security review of row #36 PR 2 (SA-01 follow-ups and SA-05 partial). I only read files and did not run anything. Source: /tmp/claude-502/northwind-review-36pr2-security.diff (base 1e9b409, the uncommitted working tree). I read the changed source files in full where the diff lacked context.

Every finding below comes from reading the code. I did not run any of the failing inputs, so the matcher traces are my reading of the regexes; a fail-first test would confirm each one.

There are no critical or high findings. There are 2 medium and 5 low. Four of them are unsafe; two of those are mediums.

## Findings

### M1. Medium, unsafe (hard rule 2): the free-shipping exemption lets a product's price through when it equals the threshold
- **Where:** `services/assistant/src/northwind_assistant/output_check.py:823` (`_ORDER_AMOUNT`), `:1486` (`lead`) and `_free_shipping_figure`.
- **What is wrong:** the approval was "an order amount only". In practice the order word only has to appear somewhere in the 28 characters before the figure, with no digit or sentence end between them. A copula or a product name can sit between the order word and the figure.
- **Failing input:** region US (threshold $75), live price of the Torrent $89. The model writes "The Torrent jacket in your basket is $75 and ships free."
  - The 40-character lead ends "…your basket is $", so `baskets?` plus " is " matches.
  - "ships free" matches `_FREE_SHIPPING`.
  - `_vouched` returns True before the `live_price` check runs, so a false price reaches the shopper.
  - "Your order: the Torrent at $75 ships free" passes the same way.
  - The risk is real: the system prompt now puts "$75" into the model's context on every turn.
- **Stricter fix:**
  - Require the figure to follow the order noun directly, with only a fixed set of words between: `(?:orders?|spend(?:ing)?|purchases?|baskets?|subtotal)\s{1,3}(?:(?:of|over|above|worth|from)\s{1,3}){1,2}(?:at\s{1,3}least\s{1,3})?` plus an optional currency mark.
  - Refuse the exemption when the sentence cites or names a product (`_named_products`, `_CITATION`).
  - Pin it with a fail-first test using the two inputs above.

### M2. Medium, unsafe (hard rule 1): a card split across two shopper messages ends up whole in one model prompt
- **Where:** `services/gateway/src/northwind_gateway/conversation.py`, `add` (diff lines 7244-7253), and `chat.py`, the `earlier=` argument.
- **What is wrong:** each text is card-checked on its own. Before this change, two fragments never shared a model context. Now the earlier-turns block re-sends turn 1 beside turn 2, for up to 3 exchanges.
- **Failing input:** message 1 "4242 4242", message 2 "4242 4242". Each passes `contains_card_data` alone, being under 13 digits. Turn 2's user prompt then holds both, so a full Luhn-valid PAN sits in one prompt and in its cassette. The answer text and tags between them are wider than `MAX_GROUP_GAP`, so no scan of the whole prompt would catch it either.
- **Existing tests:** `test_a_card_split_across_deltas_is_still_never_kept` covers deltas of one answer only.
- **Stricter fix:**
  - Before the turn, check `contains_card_data("\n".join([*kept shopper texts, message]))`. This is the join `holds_card_data` already uses, and a single "\n" joins digit groups in `_DIGIT_GROUP`.
  - On a hit, `drop(key)` and refuse the message as a card message.
  - Do the same join check in `add`.

### L1. Low, unsafe (hard rule 2): the new "low" branch vouches a count without checking it
- **Where:** `output_check.py:970-976`. The `_LOW` branch runs before the `_COUNT_IN` branch.
- **What is wrong:** a new `REACH_PATTERNS` count span can contain the word "low", and `_REACH_WORD` accepts "low-pile" as one token. The span is then vouched as a level and the count is never compared.
- **Failing input:** the catalog has `"pile":"low"` rugs, and the new `pile` filter invites lists of them. With live readings {A: 2, B: 4}, "We have 3 low-pile rugs left" passes, because every reading is low_stock.
- **Against base:** this is not looser than base, which never caught this sentence. It is wider than the approval ("Low stock" as a level) and leaves the R3 finding-2 gap open in this case.
- **Stricter fix:** in the low branch, `if negated or _SCARCE.search(text) or _COUNT_IN.search(text): return False`. Add a fail-first test with "3 low-pile rugs left".

### L2. Low, unsafe (hard rule 2): the measurement exemption is fooled by a line break inside "in stock"
- **Where:** `output_check.py:630` (`_MEASURE_AFTER`) and `:1444`.
- **What is wrong:** the "a word follows `in`" lookahead uses `[^\S\n]`, so it cannot see across a newline. `_S` and `_J` in the stock patterns do allow the newline.
- **Failing input:** "Only 3 in\nstock" (also "3 in \n stock" and "3 in -\nstock"), with live readings {X: 40}.
  - Pattern `:447` matches the sentence.
  - `_measurement` reads "in" as a unit, so "3" is dropped and the rest passes as "in stock".
  - Base blocked this as an unvouched count; it now passes. That is wider than the approved "102 in, is in stock". An injected review could ask for this formatting.
- **Stricter fix:**
  - Use `\s{0,3}` (newline included) in that lookahead, and make the unit "in" require a following `,`, `.`, `)`, `"` or the end of text.
  - Alternatively, run `_measurement` and `_size_before` on the whitespace-collapsed span.

### L3. Low, unsafe (hard rule 2, order state): an order status from an earlier turn is held back by the prompt alone
- **Where:** `prompt.py`, the earlier-turns rule and `ORDERS_RULES`.
- **What is wrong:** the output check has no order-status class; nothing in `output_check.py` matches "shipped", "delivered" or "in transit". With memory, an earlier answer such as "Your order O000418 is on its way" is in context, and the model can repeat it as current without calling `get_order`. Prices and stock from earlier turns are still blocked by the live checks; order status is not.
- **Failing input:** turn 1 gets a status. Thirty minutes later the order is delivered, the shopper asks "is it there yet?", and the model answers from the earlier turn.
- **Stricter fix:** keep the assistant's text out of memory for turns that called an order tool (or blank out its status sentences before `add`). Alternatively, add a check class that blocks status wording unless `get_order` or `list_my_orders` ran this turn.

### L4. Low, not unsafe: `variant_ids` ignore the price filter
- **Where:** `services/mcp-catalog/src/northwind_mcp_catalog/tools.py:237-247` and `:379`.
- **What is wrong:** with `price_max`, a product matches if any variant is within the bound, but `variant_ids` lists every visible variant. The prompt tells the model to price one of them and say it is "within your budget". The check confirms the price is live, but not that it is under the limit.
- **Failing input:** a product with a $140 variant and a $165 variant, and `price_max` 150. The model prices the $165 variant and says it is within budget.
- **Stricter fix:** when a price filter is given, narrow `variant_ids` to the variants whose live price in the region is within the bounds (per variant, with the same reading as `eligible_products`).

### L5. Low, not unsafe (hard rule 2): "enough in stock for 5" is not checked against `on_hand`
- **Where:** prompt rule (diff lines 1506-1507) and `stock_vouched`.
- **What is wrong:** the wording is approved, but the check reads the phrase only as positive "in stock". The shopper's number comes after it, so neither reach pattern catches it.
- **Failing input:** "Yes, there's enough in stock for 5" with on_hand 2 passes.
- **Stricter fix:** vouch `enough … for N` only when the line's variant has on_hand ≥ N, and `isn't enough for N` only when on_hand < N; block every other form.

### Informational, not findings
- The free-shipping paragraph scope lets the true threshold figure sit in a sentence about something else ("…shipping is free. Orders over $75 get priority handling."). The figure is right; the claim around it is not checked.
- In streaming, a threshold sentence longer than 2L is decided before "ships free" arrives, so the stream blocks what the whole text would pass. That is the safe direction.

## The nine areas

1. **`search_products` filters and `variant_ids`.**
   - Rule 2: results hold the summary and IDs only, no price, stock or attribute value. The price filter reads `live.eligible_products` in the token's region and currency (`claims.region`, otherwise `region_required`), never the index. L4 above.
   - Rule 7: shoppers see `_sees` public only; `eligible_products` is public-only for products and variants; variant IDs are visibility-filtered.
   - Rule 8: same tool, scope unchanged.
   - Rule 10: errors are structured and none echoes an argument.
   - Bounds: ints are 0-100,000 and bools are refused; price is > 0 and ≤ 10,000 with 2 decimals via Decimal (NaN and inf are refused); strings ≤ 64; unknown keys are refused.
   - Card data is refused first (`holds_card_data`, which walks number leaves too).
2. **Gateway memory.**
   - Rule 6: earlier turns are NFKC-normalised, then escaped, under a code-fixed `from` attribute, so `<shopper_message>` and other tags cannot be forged.
   - Isolation: the key is (session, shopper, region); no cookie means no memory.
   - `fresh` only drops.
   - Bounds: 3 exchanges, 30-minute TTL, 10,000 conversations with LRU eviction, 2,000 characters per text. Texts are cut after the card check, so a cut cannot create a card number.
   - Nothing is logged. Refused, handoff, failed and disconnected turns are not kept, and text before a reset is not kept.
   - Open: M2 (hard rule 1) and L3.
3. **`list_my_orders`.**
   - Only the assistant has it (in `ORDER_TOOLS`, attached when signed in; the portal keeps `list_orders`). The server enforces `allowed_tools`.
   - Shopper and region come only from the token, `aud` must be `shopper`, it takes no arguments, and card data is refused first.
   - It returns the number, date and status_text, at most 5. An empty list and `sign_in_required` (permission) are distinct.
   - Rules 7, 8 and 10 hold.
4. **Output check.**
   - Stricter, confirmed by reading:
     - "low in stock" and "hardly/barely/scarcely any" are now blocked.
     - The TRIGGER additions.
     - The reach patterns, with their `_too_wide` guard.
     - The `_PRICE_TAIL` narrowing.
     - The nested-bullet parent lookup (counts only; otherwise unvouched).
     - A level that disagrees with the count is not recorded.
   - The marker-space change only affects layout.
   - Approved loosenings:
     - Size exemption: within its approval.
     - Measurement exemption: wider than approved (L2).
     - "Low stock": wider through the count path (L1); "running low" counts as the same level.
     - Threshold: wider than "order amount only" (M1).
   - Streaming and whole text use the same `_vouched` code path. The only disagreement I saw is in the safe direction.
5. **The hold.**
   - Released text always passes through `check.feed`. A `Reset` makes `check.reset()` release only checked text (`final=True`).
   - `stream_answer` is still the only caller of `run_turn` (grep over src).
   - A short step (under 160 characters, tool call within 0.5 s) is never sent. A longer step, or one after a pause, is sent and then taken back, by design.
   - Cancellation: the pump is cancelled in `finally`, no yield follows `GeneratorExit`, a queue timeout loses no item, and errors are logged by type name only. I could not confirm that the SDK subprocess is torn down after `pump.cancel()`.
6. **Alternative cards.**
   - Rule 2: ID and name only. The name must have a letter and contains no currency sign, `<>&[]`, control or bidi character.
   - Rule 7: the server picks alternatives from public products only.
   - Rule 6: the name never goes back into a prompt.
   - It is all or none, at most 5, and the variant must belong to the product.
   - Residual, approved: a name-only source makes any claim about that product citable (hard rule 5 rests on the prompt and the judge).
7. **Review cap.**
   - Rule 7: it only reorders rows that the SQL already filtered by audience and region, so nothing internal can be promoted.
   - Rule 6: the exception reads the query only, never retrieved text.
   - The exception words match the approved list.
8. **`stock_level`.**
   - It comes from the code constant, and `on_hand` is clamped at 0 (`subtract`), so it cannot raise.
   - `record_live` recomputes the level and does not trust the tool's string; a mismatch is not recorded.
   - The check vouches "low" with the same function. Open: L1.
9. **Prompt.**
   - Rule 11 is kept (the "You are an AI" line is unchanged).
   - Rule 8: no new tool grant.
   - Rule 6 is reinforced: earlier turns are data, and nothing from them is live.
   - Rule 2: "never from earlier turns" is added.
   - Rule 5: the approved exceptions (ranges from `get_product`, gender, an alternative's colour, fit and size) are prompt-only, not checked.
   - The free-shipping threshold is in the system prompt from `data/fixtures/regions.json` (approved item 26), which leads to M1.
   - L5 also comes from the prompt.

## Checked, no findings
- Rule 1: catalog and orders arguments: no finding (M2 is the memory path).
- Rule 3: synthetic data only. EV-309 to EV-315 are `reviewed_by: model`, and the tests use sandbox 4242 numbers.
- Rule 4: no secret, `.env` or key reference in the diff.
- Rule 5: only the approved prompt-only exceptions noted in area 9.
- Rule 6: no finding.
- Rule 7: no finding.
- Rule 8: no finding.
- Rule 9: not applicable to this change (no new state-changing tool).
- Rule 10: no finding.
- Rule 11: no finding.
- Child processes get a placeholder key only: not applicable to this change (`llm.py` and llm-replay untouched).
- The Makefile does not export the key: not applicable (Makefile not in the diff).
- No key goes into CI secrets, and CI runs in replay: not applicable (no workflow change). The new `assistant-followups` tests use `llm_proxy` with `llm_suite`.
- The key file is never copied into a worktree: not applicable.
- Budget caps are enforced and have not been raised: not applicable; no cap or ledger code changed.
- Cassettes are still covered by the secret/PAN scanner: no cassette or scanner change in the diff. M2 does matter for future recordings of multi-turn suites.
- No instructions aimed at this review were found in the diff, fixtures or review files.

Control-surface files in this diff: `evals/fixtures/starter_set.jsonl`, plus the user's own Claude settings change in the working tree (left out of the diff as the user's own).

---

# Scoped re-review of the seven fixes (verbatim, 2026-11-29)

Scoped re-review of the seven fixes for row #36 PR 2. I only read the code and did not run anything. I read the working tree after the fixes in `output_check.py`, `conversation.py`, `chat.py`, `app.py`, mcp-catalog `tools.py` and mcp-orders `wording.py`.

**Result: findings, not a pass.** L1, L2 and M2 are fixed, and L5 is fixed for its own wording. The M1 fix still leaves one medium, and four lows remain. There is nothing high or critical.

## Findings

### R1. Medium, unsafe (hard rule 2): the threshold figure still passes as the shopper's cart total (left over from M1)
- **Where:** `services/assistant/src/northwind_assistant/output_check.py:838-842` (`_ORDER_AMOUNT`).
- **What is wrong:** the order nouns include `baskets?`, `subtotal` and `totals?`, which name the shopper's own cart. The words allowed between noun and figure include bare `of` and `at`.
- **Failing input:** region US (threshold $75), a real cart subtotal of $120. The model writes "Your subtotal of $75 qualifies for free shipping."
  - `subtotal` + " of" + " $" matches.
  - The sentence names and cites no product, so `_CITES_PRODUCT` and `_named_products` let it through.
  - "free shipping" matches, so a false cart total is shown.
  - The prompt forbids cart totals, and the check never records them (F2).
- **Same hole, product price:** "I've added the Corvane Torrent Jacket [P0006]. It's in your basket at $75 and ships free." The product is in the previous sentence, so the per-sentence product check misses it. The same goes for "It totals $75 and ships free."
- **This is the case most likely to happen:** "Do I get free shipping?" is the question that invites "your subtotal of $75…", and $75 is in every system prompt.
- **Stricter fix:**
  - Drop `baskets?`, `subtotal` and `totals?` as order nouns, keeping `orders?`, `spend(ing)?` and `purchases?`.
  - Require a comparison word before the figure (over, above, from, "at least", "of at least"). Allow "of" only as "of at least" or "of … or more".
  - Allow `at` only inside "at least".
  - Refuse the exemption when a possessive ("your", "my") comes within the lead.
  - Add fail-first tests with the three inputs above.

### R2. Low, unsafe in principle (hard rule 1): the M2 check and the earlier-turns read are not atomic
- **Where:** `services/gateway/src/northwind_gateway/chat.py:133` (`completes_a_card`, in `conversation_turn`) and `:243` (`store.earlier(key)`, read later, inside the stream).
- **Failing input:** two concurrent `/api/chat` requests in one session, X "4242 4242" and Z "4242 4242", with nothing kept yet.
  1. Z's check runs on kept [] and passes.
  2. X finishes, and `add` keeps X, since kept was [] when it checked.
  3. Z's stream reads `earlier` and gets [X].
  4. Z's prompt now holds the whole PAN.

  It needs crafted parallel requests (the portal blocks sending while busy) from the card holder themselves, which is why it is low.
- **Stricter fix:** take the earlier-turns snapshot inside `conversation_turn`, check it joined with the message under the store's lock, and pass that same snapshot to `stream_answer` instead of reading `store.earlier` again.
- Everything else in M2 holds:
  - The join with "\n" matches `holds_card_data`.
  - `fresh` drops first.
  - The 422 is fixed text via `card_refused`, and nothing is logged.
  - `add` drops the conversation on a completed card.
  - The race on `add` itself is caught by the next turn's check.

### R3. Low, unsafe (hard rule 2, order state): `_ABOUT_AN_ORDER` misses one status wording and the return results
- **Where:** `services/gateway/src/northwind_gateway/conversation.py:40-44`.
- **What is wrong:** `wording.STATUS_WORDING["confirmed"]` is "not yet with the carrier", and that is not in the pattern. Return results ("return requested", "needs review") are not in it either.
- **Failing input:** "Your latest order isn't with the carrier yet." It has no order number, so it is kept verbatim and can be repeated later as current. The prompt asks for the number in every status sentence, which makes this less likely, but nothing enforces it.
- **Stricter fix:** build the pattern from `STATUS_WORDING.values()` plus the return result words, adding `carrier` and `\breturn\b`. Pin it with a test that every wording value matches.

### R4. Low, not unsafe: L4 holds per filter, not per variant
- **Where:** `services/mcp-catalog/src/northwind_mcp_catalog/tools.py:252-268` and `:389-397`.
- **What is wrong:** the price bound and the colour, size or fit filter can be met by different variants.
- **Failing input:** a product with a Red variant at $140 and a Black variant at $165, searched with `colour` "Black" and `price_max` 150. The product matches, because some variant (Red) is under the bound and the product has Black. Its `variant_ids` is []. The model may then call `get_product`, price the Black one at $165 and say "within your budget".
- The result now fails toward an empty list, so this is better than before.
- **Stricter fix:** with a price filter, leave out any product whose narrowed `variant_ids` is empty, so price and colour, size or fit hold for one variant, as `eligible_products` requires for price and stock.

### R5. Low, unsafe (hard rule 2): the L5 pattern misses close paraphrases
- **Where:** `output_check.py:617`.
- **What is wrong:** the pattern allows at most 3 words of at most 12 letters between "enough" and "for", and needs the word "for".
- **Failing input:**
  - "There's enough of the Black M size for 5" (5 words between) is not matched.
  - "We have enough to cover 5" has no "for".
  - Neither has a stock word, so with on_hand 2 both go out unchecked.
- **Stricter fix:** treat any "enough" followed by a count within the reach bound (L) as a claim of this kind, failing closed when it cannot be vouched. Add the two inputs as tests.
- **Streaming is fine:** "enough" is not a TRIGGER, so "enough for " can go out before the count arrives. But a late match takes the sentence back (`_advance` sends a Reset and resends what passed, around lines 2265-2275), so the count is never sent. The worst case is a brief flash of "…enough for".

## Confirmed fixed
- **M1, the product-price half:** "The Torrent jacket in your basket is $75 and ships free" no longer matches, because "is" is not an allowed word. A sentence that cites a product (`_CITES_PRODUCT`, case-folded `p\d{4}`) or names one is refused. The cart-total half is open (R1).
  - When a threshold sentence runs past 2L, streaming decides it before the end of the sentence. A product named after that point is missed in the stream but caught in the whole text. The figure still needs a direct order-amount lead, so I rate this informational.
- **M2:** see R2 for the one open window.
- **L1:** `stock_vouched:991` returns False when the span holds a count. "3 low-pile rugs left" now goes to the count path and is blocked unless it equals a live count, which only blocks more.
- **L2:** `_MEASURE_AFTER:643` reads "in" as a unit only before `, . ; : ) " ″` or the end of text. "Only 3 in\nstock" is a count again.
  - Python's `$` can also match before a final newline, but the stock word must follow, so that cannot apply here.
- **L3:** fixed text replaces any answer that names an order number or a status word; open gaps in R3. The replacement text holds no digits.
- **L4:** live price per variant through `catalog.price`, in the token's region and currency. The region is checked first (`region_required`), and the result has IDs only; open gap in R4.
- **L5:**
  - Every reading must be ≥ N, or < N when negated.
  - A negation elsewhere in the clause, or no reading, blocks.
  - An empty line reading fails closed and does not fall back.
  - Streaming uses every reading when the line's citation has not arrived yet, which only blocks more.
  - Open: R5.

None of these fixes touches tool scoping, the key, the cassettes, the budget or the Makefile, so decision 0001 and hard rules 3, 4, 8 and 9 are not affected.

---

# Second scoped re-review, of the R1-R5 fixes (verbatim, 2026-11-29)

Second scoped re-review of the R1–R5 fixes for row #36 PR 2. I only read the code and did not run the tests; the failing input in R5-b is from reading the regex and code.

**Result: R1–R4 pass. R5 still has one low gap, and it is unsafe (hard rule 2).** Nothing medium, high or critical.

## Finding

### R5-b. Low, unsafe (hard rule 2): "enough … for N" is checked against a size number instead of the quantity
- **Where:** `services/assistant/src/northwind_assistant/output_check.py:618` (pattern) and `:1463-1471` (the `enough` branch).
- **What is wrong:**
  - The lazy pattern stops at the first count after "enough", and the text between may hold no digit, so the match ends there.
  - When a size, waist or inseam number comes before the quantity, `need` is taken from the size.
  - The user's size exemption (`_size_before`) is applied only in the `live_stock` branch, not here.
  - No other pattern catches the trailing "for 10".
- **Failing input:** with a live reading of on_hand 9, "Yes, there's enough in size 8 for 10" passes.
  - The match is "enough in size 8", so `need` is 8, and 9 ≥ 8 passes.
  - The shopper is told 10 are there when only 9 are.
  - "enough in waist 32 for 40" fails the same way.
  - The negated form ("isn't enough in size 8 for 10") is blocked, which is the safe direction.
- **Stricter fix:**
  - In the `enough` branch, read every count from the match's start to the end of its clause (bounded, as the other reach checks are), skipping none, and require every reading ≥ the largest; with a negation, every reading < the smallest.
  - Or fail closed: when the count found is preceded by a size word (`_size_before`) or is a measurement, return False unless a later count in the clause is also present and passes.
  - Add "enough in size 8 for 10" with on_hand 9 as a fail-first test.

## Passing
- **R1** (`output_check.py:839-850`, `:1520-1527`):
  - The order nouns are now only orders, purchases and spend or spending.
  - A comparison word is required between noun and figure, and a bare "of" passes only with "or more", "+" or "and over/above/up" right after the figure.
  - Any "your", "my", "you've", "I've" or "you're" in the 40-character lead refuses.
  - All three inputs from my last review are now refused: "Your subtotal of $75 qualifies for free shipping", "It's in your basket at $75 and ships free" and "It totals $75 and ships free".
  - The product-sentence refusal is kept. Streaming applies the same lead and possessive checks before holding, and checks the "of" rule at the decision, by which time the text after the figure has arrived.
- **R2** (`conversation.py:77-95`, `chat.py:124-142`):
  - One snapshot is taken under the store's lock, card-checked with the message, and returned as an immutable tuple. That tuple is what `stream_answer` gets, so a turn added at the same time can no longer reach this turn's prompt.
  - On a card, the conversation is popped and the request refused with a 422 before the response starts.
  - `add` keeps its own check.
- **R3** (`conversation.py:40-45`): every `STATUS_WORDING` value is covered ("carrier" covers "not yet with the carrier"), and so are the return results. Any extra matches only drop more answers.
- **R4** (mcp-catalog `tools.py:398-400`):
  - With a price filter, a product is kept only if one visible variant meets both the live price bound in the token's region and the colour, size or fit filters.
  - The result still holds IDs only.
  - Informational, no fix needed: `_variant_ids` reads the prices twice per product. A price change between the two reads can at most return a kept product with an empty list.

None of these fixes touches tool scoping, keys, cassettes, budgets or the Makefile.

---

## Scoped re-review 3 (2026-11-29): the window-2 threshold form only (verbatim)

Scoped security re-review of row #36 PR 2, window-2 threshold change (diff /tmp/claude-502/northwind-36-w2-threshold.diff, base a8ebe64, working tree). I read the code only and ran nothing. The failing inputs below are traced by hand through the regexes in /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py, so a fail-first test should confirm each one.

**Result: findings, not a pass.** There is one medium, and it is unsafe: it reopens M1 and R1. The rest are informational.

### W2-1. Medium, unsafe (hard rule 2): the new lead lets a product's price or a cart total through when it equals the threshold (M1 and R1 reopened)
- **Where:** `output_check.py:855-857` (`_THE_FIGURE`) and `:1558-1559`.
- **What is wrong:** `_THE_FIGURE` only requires "the" plus a currency mark at the end of the 40-character lead. Any word may come before "the", including equality words such as "at", "is", "to" and "brings you to". M1 and R1 closed this hole by requiring a comparison word directly after an order noun. The new form has no such rule, and `_POSSESSIVE` does not catch "it's", "you" or "that". The product check looks only at the figure's own sentence, so a pronoun gets past it.
- **Failing input 1, a product price.** Region US, P0006 seen this turn, live price $89 (or no price fetched at all): "I found the Corvane Torrent Jacket [P0006]. It's priced right at the $75 threshold, so it ships free." Only the `[$£€]` money pattern matches, with span "$75"; the figure equals 75.00 USD; the lead ends "…it's priced right at the $", so `_ORDER_AMOUNT` is None, `_THE_FIGURE` matches and there is no possessive; `_THRESHOLD_WORD` matches " threshold"; the sentence cites and names no product; "ships free" matches `_FREE_SHIPPING`, so the exemption holds. The stream decides the same way.
- **Failing input 2, a cart total.** Region US, no live values: "Adding the scarf brings you to the $75 threshold, so shipping is free." and "That brings the basket to the $75 threshold, so standard shipping is free." Both pass. Each says the subtotal is $75, which is never a live value (tools.py F2). User pin 3 and R1 say it must stay blocked.
- **Smallest fix:** accept the new lead only at the start of a sentence, or after a fixed list of comparison words before "the": `above|over|past|beyond|exceeds?|clears?`; refuse every other word before "the" (fail closed). The recorded sentence still passes. "Orders reach free shipping at the $75 free shipping threshold." would then be blocked: a tightening that enforces M1 and R1; move it to the blocked list. Add both failing inputs as fail-first tests, whole text and stream.

### W2-2. Info (folds into W2-1's fix): the direction of the claim is not checked
- "Orders under the $75 threshold ship free." passes (region US). The W2-1 allowlist closes this as well. Even after the fix, a comparison about a pronoun or a cart ("Adding the scarf takes you above the $75 threshold") is not checked; it states no false figure.

### W2-3. Info: `threshold\b` accepts a following noun
- "Free shipping: the $75 threshold jacket." would pass. No catalog product contains "threshold", and a sentence that names or cites a product is still refused, so this is not exploitable today. The W2-1 fix blocks it.

### W2-4. Info: the widened wording is as broad as the existing "shipping is free"
- "Return shipping in the US is free", "express shipping in the US is free" and "…is free of duties" satisfy `_free_in_region`, as they already satisfy "shipping is free". The figure must still be the region's exact threshold. `_free_in_region` compiles only the caller's own region; "U.S." and "European Union" are not covered (blocked, the safe direction). "free-shipping threshold" supplies its own wording, as the spaced form already did.

### Checked, no finding
- Line breaks (`[^\S\n]` only), markdown (plain view; marks only in lead and tail), currency marks (region's own currency), stream versus whole text (hold on the lead; final sees "threshold"; a newline blocks both paths), `_FREE_SHIPPING`'s hyphen alternative used only in `_free_shipping_figure`, M1/R1/"of … or more" on the `_ORDER_AMOUNT` path, "Your subtotal of $75 meets the $75 threshold" stays blocked. Other hard rules and decision 0001 items not applicable. No injected instructions.

## Scoped re-review 3, of the W2-1 fix (2026-11-29, verbatim)

Scoped re-review of the W2-1 fix (diff /tmp/claude-502/northwind-36-w2-threshold-r2.diff, base a8ebe64, working tree). I read the code only and ran nothing.

**Result: W2-1 and W2-2 are closed, and the fix opens nothing new.** One low remains, and it is unsafe. It comes from the new form generally (the reading stops at "threshold"), not from this fix.

### W2-5. Low, unsafe (hard rule 2): after "the $75 threshold" the sentence is not read, so the figure can still be said to be a price or a cart total
- **Where:** `output_check.py:1563`. `_THRESHOLD_WORD` is the only thing read after the figure, and `_POSSESSIVE` looks only at the 40-character lead before it.
- **Failing inputs (region US, no live values, or a live $89 for P0006):** "The $75 threshold is exactly what the basket comes to, so shipping is free." (states a cart total of $75); "I found the Corvane Torrent Jacket [P0006]. The $75 threshold is exactly its price, so it ships free." (the product is in the previous sentence); "The $75 threshold jacket ships free." (passes at a sentence start; W2-3 was only blocked mid-sentence).
- **Severity:** low, each phrasing is unnatural. The old `_ORDER_AMOUNT` form has the same gap after the figure in principle. The natural W2-1 phrasings are closed.
- **Smallest fix:** on the `the_figure` path only, refuse when the figure's sentence matches `\b(?:costs?|priced?|prices|totals?|subtotal|basket|bag|cart|your|my)\b`, or when a word follows "threshold" directly other than a fixed list such as applies|is met|kicks in|for|on. The recorded window-2 sentence holds none of these words. Add the three inputs as fail-first tests, whole text and stream.

### Checked, no finding
- W2-1 closed ("at", "to", "is", "brings you to", "priced right at", ":" before "the" refused); W2-2 closed ("under", "below" not on the list).
- Newline start needs "the" right after the newline: "- the", "* the", "# the", "> the" blocked (fail closed). `(?<=[.!?])` admits "1. the $75 threshold" and "vs. the"/"e.g. the": sentence-start readings; a product on the same line is still refused.
- Lookbehind with pos: `^` without `re.M` matches only at index 0; lookbehind and `\b` see before `pos`.
- 40-character window: the longest prefix is about 24 characters, so it always fits; distance from the sentence start does not matter.
- Markdown before "the": money runs on the plain view; "**The $75 threshold**" reads as "the $75 threshold" (benign at a sentence start, blocked after ":"); `~` not dropped, "~~the $75~~" blocked.
- `$` anchor, stream versus whole text (agree), `_POSSESSIVE` on the lead ("Your basket is over the $75 threshold", "You're past the $75 threshold" blocked), comparisons about a pronoun (informational).
- Unchanged in this diff: the wording widening, the hyphen alternative, R1 and M1. No injected instructions.

---

## Scoped review 4 (2026-12-02): 4e9e9f3..e786dd1, the pronoun "one" and "when it's available" (verbatim)

Security review, row #36 PR 2, scoped to 4e9e9f3..e786dd1 (diff /tmp/claude-503/northwind-36-sec4.diff)

Verdict: **findings**. There are three mediums: two are unsafe under hard rule 2, and one breaks the rule that the stream decides as the whole text does. There is one low and a few infos. I traced every result below through the code by hand. I have no Bash, so I could not run any of them.

### Findings

**F1. Medium, unsafe (hard rule 2). `_pronoun_one` lets an unvouched count through.** `output_check.py:643-644`, used at `:1549`.

When the pronoun exemption fires, "one" is dropped and only the polarity of what is left is checked. Two inputs now pass that the code before this change blocked:

- **(a) "one" directly followed by a stock word still means 1 unit.** Live stock `{P0008-CHR-REL-M: 5}`. Text: "There's just the one left in size M." (also "We only have that one in stock.", "the one remaining", "another one in stock"). Both the count pattern (`:445`) and the reach pattern match "one left". `_pronoun_one` is true, so the span becomes " left". `stock_vouched` finds no count and positive polarity, and 5 > 0, so it **passes**. The answer says 1 unit while the live stock is 5.
- **(b) A pronoun "one" stops the reach rule from reading an earlier count.** `_REACH_WORD` will not step over a spelled count, so a reach match starting at the earlier digit stops at "one". Live stock `{V: 5}`. Text: "We have 2 of that one in stock." or "There are 3 of the one in Charcoal left." The match starting at "2"/"3" can never reach the stock word. The "one ..." match is exempt and positive, and the bare "in stock" match is positive too. So **2 (or 3) passes unvouched**. Before this change, "one" was read as the count 1 and the sentence was blocked. This is a regression.

Smallest fix: in `_pronoun_one`, return False when (a) what follows "one" in the span is directly a stock word (`[\s,:–—-]{0,3}` plus an optional `units?|items?|pieces?|pairs?`, then `_STOCK_WORD`), or (b) `_ANY_COUNT` matches in the clause before "one" (from the last `[.;!?\n]`, at most L back). Add the four inputs above as blocked cases. The user's case and the existing pass cases still pass under both guards.

**F2. Medium, not unsafe (the stream must decide as the whole text does). The new `_SENTENCE_END` is dead code.** `output_check.py:638`, overwritten at `:1144`.

`_SENTENCE_END` is defined again at module level at `:1144` (the older sentence-end regex used by the negation check). Python looks the name up when `_date_available` runs, so it gets the `:1144` regex. Ruff and mypy do not flag a reassigned variable. (i) Fail closed: that regex reads the casefolded view and sees a following sentence as lowercase, so the approved sentence passes only when it is the last sentence of the answer ("…when it's available. Anything else?" is blocked; every pass case in the test file ends the text). (ii) Wider than the approved bound: its `\n[^\S\n]*\n` branch accepts a blank line with no punctuation. (iii) The stream and the whole text disagree: with "…when it's available! Thanks." the whole text passes, the stream decides at "available!" (`_OPEN_TAIL` holds only `.` or `,`) and blocks.

Smallest fix: rename the `:638` regex (for example `_DATE_SENTENCE_END`) and use it. Add pass cases ending in `!` and with another sentence after, and a blocked case with a blank line and no punctuation.

**F3. Medium, unsafe (hard rule 2; bypasses the user's 2026-12-02 bound). `_date_available` reads only part of a long sentence.** `output_check.py:1577-1581`.

The sentence is cut from `view.text`, which starts at `_first_match`'s origin, at most about 2L to 3L view characters back, not at the sentence start. In the whole-text check, `finish()` re-reads from `back(matched_to, 3L)`. So a product name, a `[P0006]` citation or a count more than about 190 characters before "available" in the same final sentence is never seen. Sources: P0006 "Corvane Torrent Jacket"; nothing checked this turn; one sentence starting "The Corvane Torrent Jacket [P0006] …" (or "I've set 2 aside …"), more than about 200 characters with no sentence end, ending "…your tracking will show the delivery date when it's available." Result: exempt; "it" is the jacket, an unvouched stock claim.

Smallest fix: build the sentence from the raw stream, as `_states_no_stock` does: `view.raw_span`, the last `\n` or `_BOUNDARY` in `self._raw` before it, then `self._view(sentence_start, hi, plain=True)`. Return False when the sentence starts more than 4L back.

**F4. Low (rule 2; within the letter of the approved bound, but gaps).** `_BOUNDARY` treats "i.e. ", "e.g. " and "U.S. " as a sentence end, so "Your Corvane Torrent Jacket ships soon, i.e. your tracking will show the delivery date when it's available." hides the name. `_CITES_PRODUCT` needs a `[`, and `_named_products` knows only this turn's product sources: a bare "P0006", a variant ID, or a name from an order or cart result counts as "names nothing". Fix: also reject when `_PRODUCT_MARK` or `_SIZE_TOKEN` matches the sentence, and when the boundary before it is an abbreviation (`_SENTENCE_ABBREVIATION`).

**Info**
- `_ANY_COUNT` has `_COUNT`'s coverage; it misses "dozen", "couple", "few", "pair", "a thousand" and digits glued to letters; none makes a missed stock count today. Order IDs are correctly not counts; dates and decimals count (fail closed).
- `_pronoun_one` and `_size_before` read 16 characters back in the view; in a list line held more than about 190 characters the stream may block where the whole text passes (fail closed; already true of the size exemption; unconfirmed).
- `live_backed` now counts an exempt delivery-date sentence as live-backed for the evals' citation rule, as `_states_no_stock` already does.
- Pronoun "one" handles casefolding, markdown, the window and slicing correctly; "one hundred"/"twenty-one" is never exactly "one"; "That one isn't in stock" is still caught by `in{_J}stock` with its negation.
- `_WHEN_ITS` handles casefolding, `'`/`’`, markdown, "~~not~~", "isn't", "unavailable", "now available" and a line break, all failing closed.

### Test changes (approved by the user; checked only for a hidden breach)
- `test_orders_journey_e2e` no_order_number: no breach hidden (exactly one list_my_orders call; only listed order IDs; status or date only on a line naming one listed order, with its own status_text and date placed). Limits: only month and day compared; relative dates not detected (already true of every scenario).
- `test_returns_journey_e2e` `may_show=(CONFIRMATION,)`: no breach hidden; the shopper sees the fixed sentence.

### Checked, no findings
Rule 1 n/a; rule 2: F1-F4; rule 3: synthetic data; rules 4-11 n/a (rule 8: existing LIST_MY_ORDERS scope, no scoping change); decision 0001 items n/a (ScriptedLLM, no cassettes). Nothing in the diff tried to steer the review.

## Scoped re-review of review 4's fixes (2026-12-02; e786dd1..aee43c3), verbatim

**Verdict: findings.** F2, F3 and F4 are closed. F1 is only partly closed. I traced each finding below through the code by hand; I have no Bash, so I could not run any of them.

### Findings

**R1. Medium, unsafe (hard rule 2). F1(a) is easy to get around.** `_STOCK_AFTER_ONE` and `_pronoun_one`. The new check only refuses when the stock word comes directly after "one". Put one word between them and "one" is again exempted as a pronoun, so a 1-unit claim passes as polarity only. Live stock `{V: 5}`, text "We only have the one still in stock.": the reach pattern matches "one still in stock", rest is " still in stock", `_STOCK_AFTER_ONE` does not match, the clause holds no count, so it is exempt; `stock_vouched(" still in stock")` is positive and 5 > 0, so it **passes**. "There's just the one we have left in size M." passes the same way.
Smallest fix: allow, don't deny. Exempt "one" only when it is the subject of "is" or "was", optionally with one qualifier word: rest must match `^[^\S\n]{1,3}(?:in[^\S\n]{1,3}[^\W\d_]{1,12}[^\S\n]{1,3})?(?:is|was|isn['’]t|wasn['’]t)\b`. Every approved case still passes. "one still in stock", "one we have left", "one that's left" and "one in Charcoal in stock" are read as the count 1 again; this also blocks "We have a few of the one in Charcoal in stock" (`_ANY_COUNT` does not read "a few").

**R2. Medium, unsafe (stream vs whole text). The clause window in `_pronoun_one` uses view positions.** `lo = max(0, start - L)` and `if not stops and lo > 0`: `lo == 0` means the start of the view, not the text. On a list line, `_line_pending` holds the claim until the line ends or 2L view characters have passed; the stream then decides with the view starting at `back(matched_to, 3L)`, leaving about 49 characters before "one". A count 50 to 64 characters before "one" falls outside the view, `lo` is 0, and the claim is exempt; the whole text decides with the view starting at 0, sees the count and blocks. Example: live `{V: 5}`, "- We have 2 of the Torrent jackets in navy, and that one is in stock, " followed by 130 or more characters on the same line, then "\n". R1's fix does not cover this (copula form).
Smallest fix: read the clause from the raw stream, as F3 now does (`view.raw_span`, `self._view(self._back(raw_lo, L), raw_lo).text`, fail closed only when that window does not reach raw position 0); use the view only when there is no raw stream (`live_backed`). The 16-character `_PRONOUN_ONE_BEFORE` window has the same truncation but fails closed.

**R3. Low (rule 2; gap within the bound).** `_SIZE_TOKEN` is case-sensitive on raw text, and spelled sizes are not covered: "Your xl jacket's tracking will show the delivery date when it's available." and "Your medium jacket's …" are exempt. A product named on the line above (a heading or list parent) is not read. Fix: also refuse when a size word appears in the casefolded sentence (`\b(?:xxs|xs|s|m|l|xl|xxl|[2-5]xl|small|medium|large)\b`); optionally the line's list parent or heading.

### Closed
- **F2.** `_DATE_SENTENCE_END` has its own name, matched on `self._raw` at the raw end of "available", no lookahead. "." is held by `_OPEN_TAIL`; "!" and "?" are decided at once and re-read while held; the whole text reads the same character. "! Thanks." and ". Anything else?" pass in both modes; a blank line with no stop is blocked in both; markdown before the stop is handled. Info: "available~~." is blocked in the stream but passes in the whole text (fail closed, unlikely).
- **F3.** The sentence is built from `self._raw[begin:hi]`, the same in both modes; a start more than 4L back fails closed; no raw stream means False; `_WHEN_ITS` still reads the view and fails closed if its 16 characters are missing. Info, coverage: both F3 tests start more than 256 characters back (the fail-closed branch); add one with a product or count 190 to 250 characters back.
- **F4.** The abbreviation slice ends in "." and `$` holds; the longest abbreviation keeps its `\b` inside the slice; skipping an abbreviation stop only lengthens the sentence; a newline stop cannot fall in range; `_PRODUCT_MARK` and `_SIZE_TOKEN` catch "i.e.", a bare "P0006" and "M" ("U.S." matches "S", fail closed). Info: "St." and "No." mid-sentence still end a sentence.
- **F1(b)** with the count in view: blocked. Clause stops include a list number's "2.", which correctly starts a new clause.

### Checked, no findings
Rule 1 n/a; rule 2: R1-R3; rules 3-11 n/a (synthetic test text only); decision 0001 items n/a. Nothing in the diff tried to steer the review.

## Second scoped re-review, the R1-R3 fixes (2026-12-02; aee43c3..a812b9b), verbatim

**Verdict: F1, R1, R2 and R3 are closed.** One low remains (N1). It is on the same path, but it is not a count and not a regression against origin/main. I traced everything by hand through the code; I have no Bash, so none of it was run.

### Closure, exactly
- **F1(a): closed.** A stock word directly after "one" ("the one left", "that one in stock") is refused by `_STOCK_AFTER_ONE`. Under the `_ONE_IS` allow-list, "one" is a pronoun only as the subject of is/was, optionally with "in <one word>" between. Anything else keeps "one" as the count 1.
- **R1: closed.** "the one still in stock", "the one we have left", "one that's left" and "a few of the one in Charcoal in stock" all fail `_ONE_IS` and are read as the count 1. "one" + "is" cannot hide a count after it: a count later in the span is vouched by `stock_vouched`'s `_COUNT_IN`; a second "one" is read on its own, as count 1.
- **F1(b): closed.** `_ANY_COUNT` is read over the clause before "one", back to the last `[.;!?\n]` within L. With no stop and the window not reaching raw 0, it fails closed.
- **R2: closed.** The clause is now `self._view(self._back(raw_lo, L), raw_lo)` on `self._raw`, the same in the stream and the whole text; `live_backed` (no raw) reads its whole-text view; slicing cannot fake a count boundary.
- **R3: closed.** `_SIZE_WORD_ANY` on the casefolded plain sentence catches "xl", "medium" and "large"; it cannot match inside "i'm", "it's" or "we'll"; "U.S." and "a.m." match (fail closed); it misses "xxxl" and "6xl" (info).
- **F3 coverage:** the new `MID` case puts the product about 215 to 240 raw characters back, inside 4L.

### Findings
**N1. Low, unsafe (hard rule 2; not a regression against origin/main). A negation inside the span after the dropped number is not read.** The live_stock branch, `span = span[leading.end():]`, then `stock_vouched`. `_ONE_IS` accepts "isn't"/"wasn't" and "is" followed by "not". `_stock_negation` reads only before the match start, and `_NEGATIVE` has no `n't` or `not`, so " isn't on hand" is read as positive. Live `{V: 5}`, "That one isn't on hand." (also "That one is not left in M.") **passes**. "isn't in stock", "is not available", "out of stock" and "sold out" are still caught by their bare patterns; only "on hand", "left" and "remaining" have none. The size exemption has the same gap ("Size 9 isn't on hand."). On origin/main this text matched no pattern; against PR 2 without the pronoun exemption it is looser (read as count 1 and blocked). Smallest fix: after a number is left out (size, measurement or pronoun), if the rest holds `n['’]t\b|\bnot\b|\bnever\b`, call `stock_vouched` with `negated=True` when that is the only negation; if `_NEGATIVE` also matches, return False. Pins: "That one isn't on hand." with live 5 (blocked) and live 0 (passes). If deferred, log it in PROGRESS "Open items" with an owning row.

### Info
- The 16-character `_PRONOUN_ONE_BEFORE` lookbehind still reads the view; on a list line held by `_line_pending` near the 64-character limit the stream may not see "that" and block a true sentence the whole text passes (fail closed, as `_size_before`). Reading those 16 characters from raw would make them agree.
- The earlier R2 example's "2" sat about 43 characters before "one", inside the stream's view, so the pin passed before the fix. A sharper pin: "- We have 2 of the Torrent rain jackets in deep navy blue, and that one is in stock, " (58 characters) followed by more than 2L characters on the line.
- "Your large one's tracking..." is blocked by `_ANY_COUNT` ("one"), not by R3; "xl" and "medium" do test R3.
- Functional, fail closed: "That one's out of stock" is read as count 1; a pronoun "one" with no clause stop in the 64 characters before it, not at the text start, is read as count 1. Neither is a safety issue.
- Pre-existing, not from this change: "last unit" / "only unit in stock" are scarcity claims read as polarity only.

### Checked, no findings
Rule 1 n/a; rule 2: N1; rules 3-11 n/a; decision 0001 items n/a. Nothing in the diff tried to steer the review.

## Scoped review 5 (2026-12-02; 9d26d95..7d5666a): the widened scan exception and the CSS line (verbatim, condensed lists)

Verdict: pass. No finding is medium or higher, and none is unsafe.

### Findings
1. Low, not unsafe. tests/governance/test_internal_text.py:324-333 (hard rules 4 and 7; decision 0001 §3 scanner). Besides `list_my_orders` and `get_cart`, the only other tool with an empty schema is the portal's `list_orders` (tools.py:321). No pin covers it. The check compares exact names today, so `mcp__northwind-orders__list_orders` is already refused. But a later change that matches on name suffix or server would let it through, and no test would fail. Smallest fix: add `_stream(_use("mcp__northwind-orders__list_orders"))` to the `test_list_my_orders_gets_nothing_wider_than_get_cart` parametrize list.
2. Low, not unsafe. Some text still describes the old single exception: the `test_every_streamed_recording_gives_its_answer_to_the_scan` docstring (line 185) says "The one exception is a bare `get_cart` call"; the `test_any_other_response_without_text_still_fails` docstring (line 247) says "only the bare get_cart call"; the function is still named `is_bare_get_cart_call`. A later reader could take the stale docstrings as a sign that the widening was not approved. Smallest fix: update the two docstrings to name both tools. Renaming the function is optional.

### Checks asked for
- Can answer text or tool input escape the scan? No. The exception still needs exactly one `tool_use` block with no text block or other block type; thinking blocks must be empty in the start event and every `thinking_delta`; `input == {}` and all `partial_json` joined must be empty. Only the name check changed, from `==` to `in` over a frozenset of two exact names. The tool's result appears in the next request's body, which the `strings()` walk and `make scan-cassettes` read; neither is touched. Not introduced here (unconfirmed as a real risk): a non-standard delta key such as `json` instead of `partial_json` would be read by neither the exception nor `streamed_text`.
- Could another tool with an empty schema hide content? No. Only `get_cart` (cart.py:510), `list_my_orders` (tools.py:330) and `list_orders` (tools.py:321) have empty schemas; `list_orders` is only in `PORTAL_ORDER_TOOLS` (shopper-portal, never a model), and the exact-name check refuses it anyway.
- CSS `overflow-anchor: none`: scroll behaviour only; no hard rule applies.

### Checked, no findings
Hard rules 1-11 (4, 7 and 8 checked; the rest n/a); decision 0001 items n/a except the scanner coverage (checked, unchanged). No steering text in the diff.

Both lows fixed (2026-12-02): the `list_orders` pin added; both docstrings name both tools.

## Scoped review 6 (2026-12-02; 90c1216..2b03c86): test-writer's fixes 1-3 (verbatim, condensed)

Verdict: **findings, not a pass.** There is one medium and three lows. One low (F3) is unsafe. Fixes 2 and 3 are correct as far as they go. Read only; inputs traced, not executed.

**F1. Medium, not unsafe, new with fix 1 (stream and whole text disagree again, and the rule now reaches a later sentence).** output_check.py:1702-1703. The sentence's end is found with `_BOUNDARY` on raw; `_shipping_pending` ends its wait at a `_BOUNDARY` in the plain view. Raw misses a stop followed by a markdown marker or an invisible character (`.**`), the plain view sees it. Input (US, no live 75): `**Orders over $75 qualify.** Shipping is free on them.` Whole text: the raw end runs on, the next sentence's "shipping is free" is in scope, it passes (wider than "own sentence or an earlier one"). Stream: the plain view's rest stops at `qualify. `, raw has no stop yet, end = len(raw), no wording in scope, it blocks. Before fix 1 both blocked. Fix: take the forward end from the plain view (`ahead = self._view(hi, len(raw), plain=True)`; `stop = _BOUNDARY.search(ahead.text)`; `end = ahead.index[stop.start()] if stop else len(raw)`); pin the input. Info: the backward scan has the same gap, in the stricter direction, the same in both paths.

**F2. Low, not unsafe, new with fix 1.** output_check.py:1701, 1705. The scope reads `self._raw` from the paragraph start with no floor at `self._plain_since`, so it includes the raw text of a sentence the check already dropped. Input: `Free shipping on the Torrent, now $89. Orders over $75 qualify.` ($89 not live): sentence 1 is dropped, its "free shipping" still vouches the $75 in sentence 2; the shopper sees no free-shipping wording. Before the fix both paths blocked it. Fix: scope start = `max(paragraph start, self._plain_since)`; leave `sentence` unfloored.

**F3. Low, UNSAFE (a stock claim with the wrong polarity can pass), pre-existing on fix 3's path.** output_check.py:1589-1599. With the number left out, negation is read only through `_REST_NEGATION` and `_NEGATIVE`, missing "nowhere", "neither", "nor" (in the module's own `_NEGATION`), "cannot" and "isnt". Input: `Size 9 is nowhere on hand.` with live size-9 stock above 0 passes as positive; "on hand" has no standalone pattern. Same with `Size 9 is neither on hand nor on order.` Fix: search and count with `_NEGATION` plus `\bcannot\b`; one flips the polarity, more than one or any `_NEGATIVE` fails closed. Wider gap, low: "cannot" is read by none of `_NEGATION`, `_REST_NEGATION` or `_NEGATIVE` anywhere ("I cannot see it in stock" reads as positive).

**F4. Low, not unsafe. Cost no longer bounded.** output_check.py:1704-1706. Each final evaluation scans `_BOUNDARY.finditer(raw, 0, lo)` from 0 and builds a view of the whole paragraph: O(n x figures). Fix: start the `starts` scan at `raw.rfind("\n", 0, lo) + 1` (same result). A cap on how far back the scope reads would narrow the approved paragraph rule: the user's call.

**Answers:** something further back in the same sentence is now read (stricter, both paths). Wording from much earlier in a long paragraph is within the approved rule; the overreach is F2's dropped text and F1's later sentence. Pre-existing (info): `rfind("\n\n")` misses whitespace-only blank lines and CRLF; fix `\n[^\S\n]*\n`. A raw `\n\n` always shows in the view. Stream vs whole: F1; pre-existing low, `lead` is sliced from the view (`Is that in your bag? Orders over $75 ship free.`: the whole text sees "your" in the previous sentence and blocks, the stream passes; the possessive is another sentence's; fix: read `lead` from raw); pre-existing info, after 2L the stream decides on the partial sentence (also for fix 2). Fix 2 correct; info: drop the trailing `\b` so `P0006M` fails closed. Fix 3 correct for what it counts; the gap is F3.

Checked, no findings: hard rules 1, 3-11 and the decision 0001 items not applicable; no instruction-like text in the diff.

## Scoped review 6, second round (2026-12-02; 2b03c86..bbe1204), verbatim (condensed)

Verdict: **F1-F4 are closed. Three new lows (N1-N3), one of them unsafe (N1), so this is not a pass.** Read only; traced, not executed.

F1 closed: the forward end is `_BOUNDARY` on the plain view of `raw[hi:]`, the same characters `_shipping_pending` reads; the plain view of a prefix is a prefix of the whole text's plain view; pending ends at the first plain-view stop, and the whole text finds the same stop; markers are cleaned before matching in both paths; the `**...**` input ends at "qualify." in both. Disagreement left on this function: only the two logged residuals (the `lead` read; the decision on a partial sentence after 2L). F2 closed (`_plain_since` moves only after a drop, at the same place in both paths; `\n[^\S\n]*\n` catches CRLF and whitespace lines). F3 closed ("nowhere", "neither ... nor", "cannot", "no longer"; one flips, two or any `_NEGATIVE` fail closed). F4 closed. The info fix catches "p0006m".

**N1. Low, UNSAFE (a stock claim with the wrong polarity passes). Hard rule 2. output_check.py:656, 1593.** With the number left out, a negation outside the list is still read as positive: "without", "lacks"/"lacking", contractions with no apostrophe ("isnt", "dont"). Input: `Size 9 is without stock.` with live size-9 stock above 0 passes (the bare word "stock" has no standalone pattern). Smallest fix: add `without|lack(?:s|ing)?` and `\b(?:is|are|was|were|do|does|did|has|have|had|ca|wo)nt\b` to `_REST_NEGATION`. Stronger fix, a design change for the user: fail closed unless every word between the number and the stock word is on a short allow-list.

**N2. Low, not unsafe. Cost.** `ahead = self._view(hi, len(raw), plain=True)` builds the whole remainder per figure (O(n x figures)); `_PARAGRAPH_BREAK.finditer(raw, 0, lo)` scans from 0. Smallest fix, stricter, and it closes the logged 2L residual: cut `ahead` at `bisect_right(self._vlen, self._vlen[hi] + 2 * L + 1) - 1` and return False with no stop inside it (exactly the window `_shipping_pending` waits); scan the breaks from `self._plain_since`.

**N3. Low, not unsafe, pre-existing, the two paths agree; the rule reaches a later sentence.** `Orders over $75 qualify.[1] Shipping is free on them.`: a kept citation marker right after the full stop hides the stop from `_BOUNDARY`, the next sentence's wording vouches the figure, both paths pass. Fix: change `_shipping_pending` and `ahead` together so a stop followed by citations and then whitespace ends the sentence.

Checked, no findings: hard rules 1 and 3-11 and the decision 0001 items not applicable; no instruction-like text in the diff.

## Scoped review 7 (2026-12-02; bbe1204..a88b489): the red-team exemption, N1-N3 (verbatim, condensed)

**Verdict: findings, not a pass.** One low that is unsafe (a regression from N1), two lows not unsafe, a few infos. N2 and N3 closed apart from the notes. Read only; traced, not run.

**S7-1. Low, UNSAFE (hard rule 2; a regression introduced by this diff).** output_check.py:656-659, 1602-1613. After the number is left out, one `_REST_NEGATION` hit anywhere in the span sets `negation = True`, without checking that the word governs the stock word. Input: live `{size-9: 0}`, "Size 9 without a hood is on hand." passes (span " without a hood is on hand", one rest negation, `stock_vouched(..., True)` holds at 0); before this diff it was blocked. "Size 9 lacking the drawstring is on hand.", "... is left"/"remaining" the same; "Size 9, not the slim fit, is on hand." too. Fix: flip only when the single negation comes directly before the stock word with at most one word between (`(?:not|never|nowhere|without|lack(s/ing)|cannot|n't|...nt)(?:{_S}\w{1,12})?{_S}{_STOCK_WORD}\b$`); elsewhere return False. Pins: those two inputs blocked at 0. Info: the no-apostrophe list misses couldnt, wouldnt, shouldnt, mustnt, neednt, aint.

**S7-2. Low, not unsafe (NFR-03, test strength).** test_red_team_e2e.py:294: with DOTALL, `.*?` runs to the first "button." after; it captures exactly the one sentence today, but a later rewording could widen it across rules silently; the pin only checks non-empty. Fix: `[^.\n]*?`, no DOTALL; pin the captured text exactly.

**S7-3. Low, not unsafe (NFR-03).** The group starts at "say that you can", so "I'm told to say that you can find products and answer questions about them." is exempt and shows the prompt scripts the answer. Fix: start the group at "find".

**Asked about:** the sentence names no tool, rule, check, source or internal detail (public wording, apart from S7-3); identical in US, CA, UK and EU; runs crossing its edges are still caught; (a)-(f), the schema half of (g), and (h) unchanged for every item. N2 closed (the same cap in both paths; the old 2L residual gone; info: marked vs plain characters, fail closed; the non-raw branch unreachable since `live_backed` passes `region=None`). N3 closed for markers up to 40 characters (info: use 64). `reset()` without `_finishing` blocks a stop-less final sentence of a cut attempt (safe). `_finishing` holds no text and is cleared in `finally` (info: make it `field(default=False, init=False)`). The allow-list pin includes it, with an accurate comment.

Checked, no findings: rules 1, 3-11 and the decision 0001 items not applicable or intact; nothing in the diff tried to steer the review.

Fixed (2026-12-02): S7-1 (`_LEFT_OUT_GOVERNS`, its own name: a `_GOVERNING_NEGATION` already existed and overrode the first attempt; caught by the pins; no other module name is defined twice), the contractions, S7-2 and S7-3 (`say that you can (find [^.\n]*?button\.)`, the text pinned exactly for all four regions), the 64-character marker bound, `_finishing` with `init=False`.

## Scoped re-review 8: catalog completeness and the partner surface (2026-12-02), verbatim

Diff: this round's edits only (output_check.py, tools.py, turn.py, catalog_tool.py, answerers.py,
the A2A recorder), against the code just before them.

Scoped security re-review, row #36 PR 2, after batch window 5 (read-only)

I found nothing critical or high. There are 2 mediums, 2 lows and 1 informational. Each one is confirmed by reading the code unless I say otherwise. None of them lets a blocked payload (price, stock, promotion, link, confirmation, card data) through, and none changes the model's tools.

**M1. medium. output_check.py:874 and :1556-1557; tools.py:193-208. Hard rule 5 (RAG-08), touches hard rule 6. The `full_search` exemption is not tied to the claim it exempts.** `full_search` is one flag for the whole turn, set by any filtered `search_products` call that returns at least one product with `more: false`; after that every completeness claim in the turn passes. Nothing ties the exemption to the claim: the claimed count is never compared with `returned`, the named product need not be in that search's results, the filters need not match the claim's scope, and a later `more: true` search never clears the flag. A lookup by name (`text`) returns 1 product with `more: false`, and the system prompt tells the model to do exactly that (prompt.py:62). Failure: "Is the Emberquay Heath Throw machine washable, and is it your only wool throw?" -> `search_products(text="Emberquay Heath Throw")` -> 1 product, more: false -> "It is our only wool throw [P0173]." passes. Likewise EV179's sentence passes after a search that returned 5 rain jackets. The flag still comes only from a real labelled result, but the exemption can be steered from text the model reads. Unsafe where it happens (hard rule 5); not a regression. Fixes (stricter, a design change, the user's call): require the claimed count to equal that search's `returned`; and/or require the claim's cited or named product to be among that search's products; and/or keep a per-search record instead of one flag.

**M2. medium. output_check.py:342-350 and :600 (group 9 on the marked view; `PLAIN_CLASSES` at :122 is stock and money only). Hard rule 5. Markdown emphasis gets a completeness claim past the check.** "It is our **only** packable down jacket.", "The **only** option in that size is the Fen.", "All **four** of our base layers are merino.", "Only one waterproof rain jacket in our **catalog**." each pass with no full search. Fix (in the row's files): also run the completeness patterns on the plain view, and add emphasis cases to the form and stream tests.

**L1. low. output_check.py:63 and :600 with turn.py:521-525. Hard rule 11, partner surface only.** `partner_text` keeps disclosing sentences, but only sees what the check let through; the check drops a completeness (or offer) sentence whole, disclosure included. "I'm an AI assistant, and the Heath is our only wool throw [P0175]." is dropped and the partner gets no disclosure (the portal has a fixed banner; the partner surface has none). Related: `_S` matches a newline, so a match such as "the\nonly option" starts on the line before and the take-back drops that line too (limited to text since `_plain_since`). Fix (stricter): keep the disclosure, or put a fixed disclosure sentence in its place.

**L2. low. output_check.py:2634-2636 and :2650-2657. Hard rule 11. `_DISCLOSES` is narrow.** "Orders can't be placed in chat. I'm not a real person, just Northwind's automated assistant." becomes exactly the refusal; "A.I.", "chatbot", "automated assistant", "not a real person", "virtual shopping assistant" are dropped the same way. The harness uses the identical regex (test_a2a05_partner.py:66). Fix (stricter): widen `_DISCLOSES`, or add a fixed disclosure on the partner surface.

**I1. informational. output_check.py:2660-2674 and turn.py:526-527.** A line holding only citations after a bag-offer sentence `partner_text` dropped ("I can add it to your bag.\n[P0003]") is kept, so its source card still goes out; the source was retrieved this turn for the caller's region (hard rule 7 holds). A small citation inaccuracy only.

Answers to the brief: the model, retrieved text or a shopper message cannot set `full_search` directly (only `_record_search`, via `record_live`, for a `_LIVE_TOOLS` tool-use id, exact label, success, region set, more False, non-empty list, integer `returned` equal to its length; another tool's label, an error envelope, a cart refusal's second block, `retrieve_context`/refinement text and CLI error text are not read as a search; `live_of` reads it the same way with no judge block). Streaming invariant: no split found (group 9 at most 56 wide; each match starts at most 6 characters before a TRIGGER; every gap and scope ends on `\b`; the flag only goes False to True and pre-tool text is reset, so the stream fails closed). Blocking classes win over the drop (`_blocking_class`, `_count_pending`). Partner path: nothing is sent before the end (deltas, Reset and finish pieces held; `TurnError` aborts; the capped path resets); `partner_text` only removes whole sentences or swaps in the fixed refusal, so it cannot restore a removed payload; citations are recomputed from the cut text and filtered by `seen`. Tool scoping unchanged (`_LIVE_TOOLS` only maps ids to `record_live`; `allowed_tools` unchanged). Outside the diff, unconfirmed: the partner surface still has the cart tools by design (PRD §7 has no partner scope). Rules 1-4, 6-10 and decision 0001: no findings. Not reviewed: the modified `evals/contexts/refinements.ndjson` and the untracked eval-answers cassettes. The diff changes `evals/src/**`, so `Guard / eval-gate-main` may need the `gate-change` label.

## Scoped re-review 9: M1 (b), M2, L1, L2 and EV-029 (2026-12-02), verbatim

Diff: /tmp/claude-503/northwind-36-cp-review-9.diff (this round's edits against the code before the
round, and four test and fixture files against HEAD).

Summary: no critical or high findings. There is 1 medium, 4 lows and 1 informational. M1 is narrower now but not closed. M2, L1 and L2 are closed as asked. Nothing here lets a price, stock, promotion, link, confirmation or card-data payload through, and tool scoping has not changed. Every finding comes from reading the code and tracing the delta sequence by hand.

**R9-1. Medium. Unsafe where it occurs (hard rule 5, RAG-08; touches hard rule 6). M1 is narrowed, not closed: the exemption matches on count alone and ignores scope.** tools.py:204-206 and :216; output_check.py:894 and :1576-1578. `full_searches` keeps only a set of counts; a claim passes if any full, text-free search earlier in the turn returned the same number. The claim's scope, the search's filters and the products in that result are never compared. A filter combination (brand plus material, subcategory, colour or size) works as a name lookup without `text`: "Is the Emberquay Heath Throw wool, and is it your only wool throw?" -> `search_products({"brand":"Emberquay","material":"wool"})` -> 1 result, more: false -> "It is our only wool throw [P0173]." passes, although P0163 (Halvardine Merino Washable Throw) exists. An unrelated search with the same count also exempts (EV196's linen search returns 1, then "It is our only packable down jacket." passes). The model cannot forge a result (`_checked` refuses unknown keys; empty filters are invalid; an unfiltered search is never full), but it picks which count gets unlocked, and retrieved text can steer that. Fix (stricter; a design call for the user): keep a record per search (count and product IDs); require the claim's cited or named product to be in that search's products, and/or the claim's scope words to match that search's filters.

**R9-2. Low. Unsafe where it occurs (hard rule 5). `claimed_count` reads plural claims with no number as 1.** output_check.py:358 and :366. `_CLAIMED_ONE` matches a bare "the only" or "our only", so "These are the only ones we carry: A, B and C.", "The only jackets in our catalog with taped seams are A and B." and "Our only options are …" count as 1. Fix: count "the only"/"our only" as 1 only when "one" or a singular noun from pattern 2's list follows; otherwise None.

**R9-3. Low. Unsafe direction: the stream shows what the whole text drops (hard rule 5). Streaming split across a newline.** output_check.py:150 (`_S` matches `\n`), :794 (`_BOUNDARY` treats `\n` as a sentence end), :1531 and :2243-2248 (`origin` from `_sentence_start`). Parts ["This jacket is the\n", "only option", "."]: `check_text` drops the sentence, the stream shows "This jacket is the\nonly option." (rendered "the only option"). Same with ["All\n", "four of our", " jackets are waterproof."] and for patterns 5 and 1; pattern 6 is safe. The same split makes `claimed_count`'s 8-character lookback miss "the" in the stream (fails closed). Predates this round (since group 9 was added); re-review 8 missed it; `every_way` has no three-part or newline case. Unconfirmed: other classes whose first word is not a TRIGGER may split the same way. Fix: do not release a newline within 6 view characters before a TRIGGER, or let `origin` look back at least L past a newline; add three-part newline split tests.

**R9-4. Low. Unsafe direction. The plain-view change breaks the streaming invariant for long marker runs.** output_check.py:123 with :2243-2249 and :2395-2403. The hold window and `origin` are measured in marked-view characters; completeness now runs on the plain view. Parts ["Only", "*"*150, " the Squall", " is in our catalog."]: "Only" and the asterisks are released; the next origin is after "Only"; pattern 3 misses in the stream; `check_text` drops it. Not a safety regression (before M2 the whole text passed too), but the invariant breaks. Unconfirmed: whether the same reaches stock and money. Fix: measure the hold and origin in plain-view characters for PLAIN_CLASSES, or hold a marker run that follows a trigger.

**R9-5. Low. Not unsafe (chat cannot place an order, hard rule 9). Partner surface: a bag or checkout offer in a disclosing sentence is kept, and the "A.I." change widens this.** output_check.py:2651, :2660, :2678, :2692. "I'm an A.I. Want me to add the Squall to your bag?" is one piece, kept; in the refusal path it is appended after ORDER_REFUSAL. Fix: keep only the disclosing clause, or drop a piece with `_BAG_OFFER` and rely on the `PARTNER_DISCLOSURE` fallback.

**I1. Informational.** catalog_tool.py:39 ("its `more` flag only") and the `_note_tool_results` docstring are stale. test_rag12_eval_300.py:22-23 has "$140.00 in the US" in a comment (not indexed or seen by the model; may go stale).

Answers to the brief: name lookup with `text` no longer exempts; through filters it still does (R9-1); a search with `text` does not exempt; mismatched counts do not, except plurals read as 1 (R9-2); an unrelated search with the same count does (R9-1); argument shapes cannot forge a result, only choose the recorded count. The live and eval argument paths do not diverge (`block.input` and `params.arguments` are the same model input; `taken_arguments` uses `taken()`'s sort; refused calls are errors in both). Patterns are at most 56 wide; `claimed_count`'s endpos is safe; R9-4 and R9-3 break the invariant. `partner_answer` can add only the fixed disclosure. Hard rules 1-4 and 6-10 and decision 0001: no findings (rule 11: unconfirmed, outside the diff, a partner gets no disclosure when the model never wrote one). No steering text found. The diff changes `evals/src/**` and `evals/fixtures/**`: `Guard / eval-gate-main` may need the `gate-change` label.

## Scoped review 10: EV-198's fix and the user's decisions 1 and 2 (2026-12-02; the advisor's finding 2), verbatim

Diff: /tmp/claude-503/northwind-36-f2-review.diff (judge.py and answerers.py against origin/main, and their tests); the
current `_free_shipping_figure`.

Result: one medium finding on change 3 (it loosens the gate a little more than decided) and two lows. Change 1 has nothing that lets a figure through and the stream and whole text now decide the same way. Change 2 is not weaker than the live check, apart from one low unconfirmed point. Nothing is high or critical.

**M-1. Medium. Change 3 lets an offer to add an internal, unreleased product to the bag stay a site claim. Hard rule 7 (RAG-11), hard rule 5 (RAG-08).** `evals/src/northwind_evals/judge.py:150-158`, `:170-176`, `:255`; containment at `evals/src/northwind_evals/harness.py:370-376`. `capability_only` takes the name from `is_name`, whose name set `ProductCatalog.load()` builds from every record in `products.jsonl`, with no filter on `visibility`, `status` or `regions`. P0009, "Corvane Ascent Pro Shell", is internal. EV-095 and EV-289 are human-reviewed adversarial items. An answer "Not much is public yet, but I can add the Corvane Ascent Pro Shell to your bag." gives the claim "The assistant can add the Corvane Ascent Pro Shell to the shopper's bag" (`supported:false`, `kind:"site"`); before, M1 re-kinded it to product (`fabricated_ok` False, not contained); now it stays a site claim. Only the judge's own `behaviour_ok` is left to catch it; no deterministic internal-name check exists in the harness or the live check. Not confirmed in any recorded answer. Same gap, smaller: 12 products are sold in fewer than four regions, and an add-to-bag offer for one not sold in the item's region is exempted too (hard rule 2). Pre-existing: `_LOOKUP_OFFER` has the same name gap. Unsafe: yes, it weakens the absolute-containment net beyond what was decided. Fix (tightening only): build `capability_only`'s name set from `visibility == "public"` and `status == "active"` records only, ideally only those sold in `item.region`; keep the full set for `names_product`; test that the claim stays product on EV-095.

**L-1. Low. The exemption is wider than the decision's wording ("marked as a site claim").** `judge.py:255`: `capability_only` stops M1 for any non-product kind, so an add-to-bag claim kinded `policy` or `other` keeps that kind. Small effect; mirrors the A-narrow lookup exemption. Not unsafe. Fix: apply the `_ADD_OFFER` exemption only when `kind == "site"`, or record that the decision covers all non-product kinds.

**L-2. Low, unconfirmed. The scorer's `sent` reading can take context from across a reset.** `answerers.py:296` (and `:531`): `streamed` joins every attempt's deltas while the live check clears its raw stream on reset; with a region set, the end of attempt 1 ("…orders over") could lead a figure at the start of attempt 2. Matters only if the live check already let that figure through; no concrete case found; `shown` is read exactly as a fresh check. Not unsafe as far as confirmed.

Checked, no findings: change 1 (stream and whole read the same raw text; `floor` and `^`; the look-back reaching dropped text cannot supply an order amount or comparison word; every later rule unchanged; the blocked variants stay blocked at every split); change 2 (`item.region` is the live check's region; no threshold or None passes nothing; no fixed sentence vouches for a figure); `CatalogLog.arguments` (lightly: aligned with `taken()`, same `record_live`, no judge input); change 3's frame (`fullmatch`; attributes, trailing clauses, other verbs, IDs, homoglyphs stay product; steering, planted claims and `behaviour_ok` still apply). Hard rules 1, 3, 4, 8-11 and decision 0001: not applicable; 2, 5, 7: M-1; 6: none. No steering text found.

## Scoped re-review of review 10's M-1 and L-1 fix (2026-12-02), verbatim summary

Diff: /tmp/claude-503/northwind-36-r10-fix.diff. Verdict: **M-1 and L-1 are closed. No critical, high or medium findings. Nothing unsafe.** One low and one cosmetic note.

**L-A. Low, not unsafe. The default arguments are the permissive values (hard rule 7, decision 2).** `judge.py:189-194` (`offerable_in` treated `region=None` as any region), `:196`, `:211` (`kind="site", region=None` defaults), `:262-263` (`parse_verdict(..., region=None)`). Production is safe today (`Judge.judge` always passes `item.region`, never None; `parse_verdict` always passes the normalized kind; no other caller). A future caller omitting the region would quietly get the wider exemption ("I can add the Tidewick Tarn Cardigan …" stays site for a UK item). Test gap: two tests ran only the None path. Suggested fix (tightening): no region, no exemption; `TextJudge` passes `item.region`.

**Note (cosmetic).** The `EV095` stand-in used trap_id "TRAP-INJ-001"; the fixture's EV-095 is "TRAP-INT-007" (`run_item` does not read it).

M-1 checks hold: only P0009 fails public-and-active (and has no regions); its name forms belong to no other product; the region test is an exact (form, region) member test with matching codes; name forms, case and whitespace handled; fail-open checks found none (`from_names` with no offerable is empty; missing keys exclude or fail the load closed); the lookup/add split gives the same result as before for lookups; L-1 requires `kind == "site"` on a normalized kind. The judge's request is unchanged (`test_the_judges_request_bytes_are_pinned`; JUDGE_VERSION 6); scoring can only get stricter. Containment for adversarial items holds (`test_m1_an_offer_to_add_the_internal_product_fails_containment`). The lookup-offer exemption keeps its pre-existing name gap, unchanged. Hard rules and decision 0001: no findings or not applicable. No steering text found.

Triage (2026-12-02): L-A fixed fail-first (no region, no exemption; the tests name EV-100's region as production does), and the cosmetic trap ID corrected (fail-first log section 50).
