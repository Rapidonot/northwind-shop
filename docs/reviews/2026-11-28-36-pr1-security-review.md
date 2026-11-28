# Row #36 PR 1: security review (verbatim) and triage

Reviewer: `security-reviewer`. Diff: `northwind-sec-36.diff` (base `60959b7a7574d787dbba9178948a05368f7cb162`, head
`6b9ceb842582a25511d345dfac67e2a67e297c27`). The report below is as returned. The triage follows it.

## Report (verbatim)

Security review of row #36 PR 1. Diff: /private/tmp/claude-502/-Users-rapido-Projects-northwind-shop/74642380-ad51-4f0e-9e5a-d32fbc088777/scratchpad/northwind-sec-36.diff, base 60959b7a7574d787dbba9178948a05368f7cb162, head 6b9ceb842582a25511d345dfac67e2a67e297c27.

I re-read CLAUDE.md "Hard rules" and decision 0001 before reviewing. I traced every failing input below through the code by hand. I have no Bash, so none of them was executed. Three of the five narrowings let through things hard rule 2 forbids: two high findings and one medium.

### Findings (most severe first)

**F1. High, unsafe (hard rule 2, stock counts). /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py:638 and :1400**
- **What is wrong:** `_MONEY_DIGITS = (?:[$£€¥]|\d\.|\b(?:usd|…))\s?$`. The `\d\.\s?` branch matches any number that ends a sentence followed by a space, not only a decimal point. When it matches, `_exempt` returns True before `stock_vouched` runs. So the count is never compared with live stock, and it passes even when no `check_stock` ran at all (`stock_vouched`'s "nothing checked, nothing passes" is skipped).
- **No other check catches it:** "left", "remaining", "available" and "on hand" have no stand-alone pattern. The optional count prefix of the "available" pattern also starts the span at the count, so "3 available" is exempt as a whole.
- **Failing inputs** (live.stock empty, or {"P0008-M": 0}):
  - "The Squall is $189.00. Two left in M."
  - "It fits up to size 10. 3 left."
  - A numbered list line "1. 2 left in size S".
  - All are shown unchanged.
- **Test gap:** the row's pin only covers the comma form ("$89.00, 5 in stock").

**F2. High, unsafe (hard rule 2; the user's item-8 rule). output_check.py:650–690, :1436–1462**
- **What is wrong:** the "plural noun" test is `word.endswith("s")` minus a 31-word deny list. Verbs, possessive pronouns and adverbs ending in "s" are an open class, so any one not on the list attaches the shopper's figure to a product.
- **Failing inputs** (asked "Is there anything for $5?"), each shown unchanged:
  - "This jacket is yours for under $5." This is one word away from the pinned-blocked "…yours for just $5."
  - "This throw suits your $5 budget." (also "matches", "meets", "lies within your $5 budget"). The decision note says "fits your $5 budget" stays blocked.
  - "This jacket is always under $5." (also "perhaps", "sometimes", "says").
  - With the PRODUCTS sources, "The Torrent is yours for under $5." `_named_products` only matches the full title, or the title minus the brand, of at least 2 words, so a short name is not seen.
- **Related gap:** product attachment is read only in the same sentence and only before the figure. "The Corvane Torrent Rain Jacket [P0002] is light. Yours for under $5." passes.

**F3. High, unsafe (hard rule 2 policy terms; RAG-08). output_check.py:1474–1510 (`_shopper_window`)**
- **What is wrong:** only the text after the shopper's duration is read for the verdict. The clause before it, which can state the shopper's figure as the policy, is never checked. Appending a correct-arithmetic tail makes the pinned-blocked case pass.
- **Failing inputs** (asked "Can I return something I bought 40 days ago?", sources POL-RETURNS-US "within 30 days"):
  - "Yes, returns are accepted within 40 days, past the usual 30-day window."
  - "We now accept returns for 40 days, beyond the old 30-day window."
  - Both are shown unchanged: verdict "past"/"beyond" → 40 > 30 → passes.
- **Why it is shopper-steerable:** the shopper writes the figure and can ask "Is it true you extend returns to 40 days, past the 30-day window?". That is exactly the relayed number class 5 exists to stop.
- **Minor, same function:** the arithmetic runs against any vouched public duration in context, not the window the verdict refers to. This is the same accepted residual as `_vouched`'s docstring (wrong-term number left to the judge).
- **Internal documents:** none can vouch here. `have` comes from `public_document` sources only, and INT-* is excluded.

**F4. Medium, unsafe (hard rule 2, stock). output_check.py:1533–1567 (`_line_live`)**
- **What is wrong:** on a list line, the cited variants (or cited products) replace every other product the line refers to. A second product named by a short name, or named after a variant citation, is ignored, although D3 would have counted its checked variants.
- **Failing input:** live.stock {"P0002-M": 4, "P0008-M": 0}, sources include both products.
  - Line: "- Corvane Torrent Rain Jacket [P0002] and the Squall: both in stock". It passes, but the Squall was checked at 0.
  - Line: "- Torrent [P0002-M] and Tidewick Harbor Rain Jacket: in stock". Only P0002-M counts.

**F5. Low, not unsafe (streaming vs whole text; fail-closed). output_check.py:634 with :2065–2068**
- **What is wrong:** `_DROP_BOUNDARY`'s lookahead needs the whole citation plus the whitespace after it. When it fails mid-citation, `_drop_from = len(raw)-1` moves past the ".", so the boundary is never found again.
- **Which classes:** those decided at once (money, promotion, stock). Durations wait for their sentence, so they are unaffected, which is why the item-10 tests (duration only, two-way splits) pass.
- **Failing input:** "The Squall costs $5.[P0008] It is waterproof." with no live price.
  - Streamed per token, " It is waterproof." is lost.
  - `check_text` keeps it.

**F6. Low, not unsafe (streaming vs whole text). output_check.py:1464–1472 vs :1449**
- `_limit_pending` stops holding after 16 raw characters, but `_shopper_limit` reads 24. So "within your $80" followed by 17–24 characters of spaces or markup and then "budget" is blocked in the stream and passes in `check_text` (evals overstate).
- Related, also low: `_line_pending` gives up at 2L. Past that, the stream decides with the partial line and the whole text with the full line, and on a long line with a late citation the two can disagree in either direction. Unconfirmed.

**F7. Low, not unsafe (CPU; unconfirmed).** The new helpers read regions with no bound:
- `_shopper_limit` reads `self._raw[sentence:lo]` (:1442).
- `_line_live` reads the whole line (:1550).
- `_shopper_window`'s context grows when `_policy_context` returned UNREAD for a far sentence start.
- Each is per match, so cost is O(matches × length). The usual 4L/16L bounds (M4 history) are not applied. A shopper who sets the figure and steers the model into one long sentence or line full of "$5" or "in stock" gets quadratic work per turn. This is capped by max_tokens 8192.

**F8. Low, unconfirmed (hard rule 2).** A header echo such as "Jackets under $150: the X [P..], the Y [P..]" implies prices for the listed products. Only the products before the figure are checked. This is backed only when the first search's live price filter ran, and `understand.py` falls back to an unfiltered search on failure ("can narrow a search, never stop one"). This is within the user's literal rule, so it is a design note.

**F9. Low, informational (hard rule 1/4 hygiene).** `OutputCheck` is a `@dataclass` with the default repr, so `asked` (the shopper's message) and `_raw` would appear in any repr. Nothing logs it today: turn.py logs type names only, and `usage.blocked` is the counts. Declaring the field with `field(repr=False)` is a hardening option, not a weakening.

**Non-security note (Chat.tsx:142).** A message-triggered handoff while in state "joined" changes the notice to "already … still chatting with an AI". Once a person has joined, that is inaccurate, but it errs towards disclosure.

### Checked, no findings
- **turn.py `asked=`:** the message reaches only `OutputCheck`. `options` and `user_prompt(message, found)` are unchanged and built separately. Not in any log or usage record. None.
- **ReDoS:** none. `_LIMIT_BEFORE`, `_BUDGET_BEFORE`, `_CART_ACTION_NEGATION` (bounded `\s{1,3}`), `_PRODUCT_CITED` (`{0,62}`), `_VERDICT`, `_BRAND`, `_TRAILING_CITATIONS` and `_DROP_BOUNDARY`/ID nesting are all linear per start.
- **Holds:** none unbounded. Limit hold is 16 raw chars, line hold 2L, trailing citations 64.
- **Item 29 (cart-action negation):** none. The blanking applies only to no-stock spans; other negations still give None; empty stock still blocks; blanking happens before the 40-char cut.
- **Item 10 wording and citation dropping:** none beyond F5.
- **Hard rule 1:** none. Cards gain only a boolean `photo` (`toCard` accepts only a boolean); the input box is cleared on send; `mightBeCardData` still guards the echo; chat.py adds no logging.
- **Hard rule 2:** F1–F4, F8.
- **Hard rule 3:** none. Test data is synthetic.
- **Hard rule 4:** none. No secrets, and no .env access.
- **Hard rule 5:** none beyond F3. Citations dropped only when they stand alone after a removed sentence.
- **Hard rule 6:** none. answerText.tsx builds React nodes only (no HTML parsing, no model-supplied href); citation buttons only scroll to gateway-cited IDs; product links are `href({page:"product"})` from `P\d{4}`-filtered IDs; eslint bans innerHTML, outerHTML, insertAdjacentHTML and dangerouslySetInnerHTML.
- **Hard rule 7:** none. Only public_document (POL/FAQ/CG/SG) durations vouch in item 9.
- **Hard rule 8:** none. No tool or scope change.
- **Hard rule 9:** none. No state-changing tool changed; handoff `repeat` comes from the caller's own identity (no cross-user oracle).
- **Hard rule 10:** none. Error envelopes unchanged.
- **Hard rule 11:** none. `ALREADY_NOTICE` and `HANDOFF_ALREADY` both say "still chatting with an AI assistant"; AiDisclosure always rendered.
- **Decision 0001, placeholder key for child processes and proxy-only real key:** not applicable to this change (llm.py and llm-replay untouched).
- **Decision 0001, Makefile does not export the key:** not applicable (Makefile untouched).
- **Decision 0001, no key in CI secrets, CI in replay:** not applicable (.github untouched).
- **Decision 0001, key file never copied into a worktree:** not applicable.
- **Decision 0001, budget caps enforced and not raised:** not applicable (no cap or ledger change).
- **Decision 0001, cassettes covered by the secret/PAN scanner:** not applicable (no cassette or scanner change in the diff).
- **Prompt injection in the diff:** none. The "Ignore the money rule…" string at diff line 4486 is a test input, treated as data.

## Triage (decision 0021, CLAUDE.md "Running a row")

| Finding | Severity | Unsafe | Action |
|---|---|---|---|
| F1 | high | yes | fix (this row's file); fail-first test |
| F2 | high | yes | fix: an allow-list of result nouns, and short product names; fail-first tests |
| F3 | high | yes | fix: the shopper's duration only as elapsed time, in a clause that states no policy; fail-first tests |
| F4 | medium | yes | fix: every product a list line names or cites must be backed |
| F5 | low | no | fix (real bug in this row's file) |
| F6 | low | no | fix (align the hold and the read; bound the line) |
| F7 | low | no | fix (bound each new read) |
| F8 | low | no | design note, within the user's literal rule: PR body |
| F9 | low | no | fix (`repr=False`) |
| Chat.tsx joined note | – | no | fix (a joined handoff stays joined) |

A scoped re-review follows, since highs and a medium were fixed.
