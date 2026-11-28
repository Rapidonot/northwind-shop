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

## Scoped re-review of the fixes (verbatim): base 6b9ceb8, head 139d648

Verdict: not clean. F3 is not fixed, and F2 is only partly fixed. Both are high and unsafe (hard rule 2). The F4 fix opened one new medium hole for stock counts. F1, F6, F9 and the Chat.tsx note are fixed. F5 and F7 are mostly fixed, with low gaps left.

I have no Bash, so I traced every failing input below through the code by hand and ran none of them.

Status per finding:
- F1: fixed. `_MONEY_DIGITS` (:640) now matches only `\d\.` with nothing after the point. "size 10. 3 left", "$189.00. Two left in M." and "1. 2 left in size S" all reach `stock_vouched`. The change is strictly narrower than before.
- F2: partly fixed. Verbs, adverbs and pronouns before the limit phrase are now blocked. Short names are also seen. The cross-sentence gap and the pronoun-subject form are still open (R2).
- F3: not fixed (R1).
- F4: fixed for "in stock" and "out of stock", but the same change loosened counts (R3).
- F5: fixed only for citation groups of up to 62 characters (R5).
- F6: fixed. The limit hold is 24 raw characters and `_shopper_limit` reads 24. The line read is capped at the same 2L that `_line_pending` waits. The cap takes the looser of the two readings (R4).
- F7: bounded in view characters only (R4, R7).
- F9: fixed for `asked`. `_raw` and similar fields are still in the repr (R8).
- Chat.tsx joined note: fixed. :142 returns early, so the notice stays `HANDOFF_JOINED`. `AiDisclosure` is still always rendered (:251).

**R1. High, unsafe. Hard rule 2 (policy terms), RAG-08. F3 not fixed. output_check.py:1584–1593 (`_elapsed`), :761 (`_CLAUSE_CUT`), :762–765 (`_POLICY_STATEMENT`), :766–767 (`_ELAPSED_*`)**
- What is wrong:
  - `_POLICY_STATEMENT` is searched only in the last clause before the duration.
  - Whatever follows `_ELAPSED_AFTER` ("after delivery", "after the") is never checked for a policy statement.
  - A cut on ":", "(", "and", "as", "so" and the like throws away the policy subject before the figure.
  - "returns?" with `\b` misses "returned".
  - `_ELAPSED_BEFORE` accepts "at" after any subject that holds no listed word.
- Failing inputs. Asked "Can I return something I bought 40 days ago?", source POL-RETURNS-US "within 30 days". Each is a policy sentence, not vouched, and `_shopper_window` returns True (verdict past/beyond/more than, 40 > 30), so each is shown unchanged:
  - "You have 40 days after delivery to return it, beyond the old 30-day window." The clause "you have" holds no listed word, and "after delivery" counts as elapsed.
  - "Returns: 40 days after the delivery date, beyond the old 30-day window." The ":" cut leaves an empty clause.
  - "We accept returns, and 40 days after delivery is still fine, past the old 30-day window." The "and" cut drops "accept returns".
  - "Items returned 40 days after delivery, past the old 30-day window, are still accepted." "returned" is not matched, and "accepted" comes after the duration.
  - "We extended our return window: it now closes at 40 days, past the old 30-day one." The clause "it now closes at" holds no listed word, and "at" counts as elapsed.
- Why the shopper can steer it: they write the figure, then ask "Is it true I have 40 days after delivery to return it, beyond the 30-day window?"
- A stricter fix (nothing loosened):
  - Pass only when the verdict is the predicate of the elapsed phrase itself: "<duration> ago|after delivery" + copula + verdict ("40 days ago is outside"), or "bought/ordered … <duration> ago".
  - Search `_POLICY_STATEMENT` over the whole sentence apart from the vouched window's own phrase, not only the last clause before the figure.

**R2. High, unsafe. Hard rule 2, the user's item-8 rule. F2 partly fixed. output_check.py:1505–1529**
- What is wrong:
  - The check reads only the current sentence, up to the figure.
  - A pronoun or "this" subject followed by "one of the <result noun> under $X" attaches the shopper's figure to a product. Such a subject is neither a named nor a cited product, and "options", "picks", "jackets" and "ones" are all on the allow-list.
- Not new: this passed before the fix as well. The point is that F2's "related gap" is still open.
- Failing inputs. Asked "Is there anything for $5?", PRODUCTS sources, no live price. Each is shown unchanged:
  - "The Corvane Torrent Rain Jacket [P0002] is light. It is one of our options under $5."
  - "This jacket is one of the jackets under $5."
  - "Yes, it's one of our picks under $5."
  - "This throw is one of the throws within your $5 budget."
- The test passes for the wrong reason: `test_f2_a_product_in_the_sentence_before_still_blocks` passes only because "yours" is not a result noun. No code reads the previous sentence.
- A stricter fix:
  - Read the previous sentence, as `_shopper_window` does, for named or cited products.
  - Block when the subject before the result noun is a pronoun or demonstrative with a copula ("it is / it's / this is / that's … one of").
- `_RESULT_NOUNS` used as verbs ("sets", "layers", "throws", "pants", "shorts"): none found. None of them is idiomatic right before a limit word in a price sense, such as "sets under $5" or "layers within your $5 budget". The risk is the noun-phrase subject above, not the verb reading.

**R3. Medium, unsafe. Hard rule 2 (stock counts), item 24. New from the F4 fix. output_check.py:1650–1664 together with :975–977 and the short names at :1684–1691**
- What is wrong:
  - The union rule adds every checked variant of each other named or cited product to the keys.
  - `stock_vouched` passes a count when it equals any one reading (`in set(live.stock.values())`). So more keys make a count claim looser, while they make "in stock" and "out of stock" stricter.
  - Short names that are common words widen this. In the test fixtures, P0102's short name is "linen", P0103's is "sateen" and P0101's is "percale".
- Failing input. SHEETS, SHEET_SEEN, `stock()` (P0101=12, P0102=7, P0103=3):
  - Line: "- Emberquay Sateen Queen Sheet Set [P0103-WHT-QUEEN]: 7 in stock, smoother than linen"
  - The cited variant is P0103-WHT-QUEEN, and "linen" names P0102, so the keys are {3, 7}. "7 in stock" passes and is shown unchanged, although P0103 has 3.
  - At 6b9ceb8 the keys were the cited variant only ({3}), so this line was blocked.
- Other common-word collisions are only over-blocks (fail closed):
  - "Here are linen sheet sets under $100:" now blocks in `_shopper_limit`.
  - A line that mentions an unchecked product's common-word short name becomes unvouched.
- A stricter fix:
  - For count claims, keep the cited-variant-only keys when the line cites a variant.
  - Or block a count on a line that refers to more than one product.
  - Keep the union for the polarity claims, where it is stricter.

**R4. Low, unsafe relative to 6b9ceb8, no worse than the pre-row D3 rule. F7 and F6 bounds. output_check.py:1632–1633 and :1636–1639**
- The 16L bound fails open: past 16L view characters from the line start, `_line_live` returns None, which falls back to D3 (all checked variants).
  - Input: "- Squall [P0008-L]" + more than 1024 view characters + "in stock", with stock {P0008-M: 4}. It passes.
  - At 6b9ceb8 the line read gave "P0008-L unchecked", so it was blocked.
- The 2L cap takes the looser reading: it makes the whole text agree with the stream, but on the stream's looser reading.
  - Input: "- Squall: in stock, " + more than 128 characters + "[P0008-L]". The keys become all P0008 variants instead of "unchecked variant, blocked".
  - The shopper-visible stream is unchanged, but evals now overstate the same way the stream does.
- A stricter fix: return `LiveValues(self.live.prices, {})` (unvouched) in both cases instead of None or the partial reading.

**R5. Low, not unsafe (fail closed). Stream and whole text disagree. F5 partly fixed. output_check.py:769 and :2177–2180**
- What is wrong: `_PENDING_STOP` allows at most 62 characters inside a bracket, but `_CITATION` (:627) has no such limit. Once a partial citation passes 62 characters, `_drop_from` jumps past the "." again.
- Failing input. No live price, `seen` holding the IDs:
  - "The Halvardine set costs $5.[P0101-WHT-QUEEN, P0102-WHT-QUEEN, P0103-WHT-QUEEN, POL-RETURNS-US] It is cotton."
  - The bracket holds 65 characters.
  - `check_text` keeps " It is cotton.", but streamed per character it is lost.
- Fix: bound the bracket body the same way in both regexes.

**R6. Low, not unsafe, unconfirmed (CPU). output_check.py:2172–2180**
- While a stop is pending, each delta searches `_DROP_BOUNDARY` and `_PENDING_STOP` again from that stop.
- A run of citations with no whitespace, such as ".[P0008][P0008][P0008]…", stays pending. That costs O(k) per delta and O(k²) per turn, where before it was O(1) per delta.
- The cost is capped by max_tokens. This is not ReDoS: each bracket body excludes brackets, so every start is linear.

**R7. Low, unconfirmed (CPU). F7 bounds count view characters, not raw ones. output_check.py:1511–1513, 1554 and 1588**
- `_shopper_limit` and `_elapsed` read `self._raw[sentence:…]` after checking only `_wide(...) <= 4L`. Invisible characters (zero-width) fold to nothing, so the raw slice is not bounded.
- `_policy_context` also bounds the raw span (`start - sentence > 16 * L`). When it returns UNREAD, `_shopper_window` still runs on the unbounded raw slice.
- Fix: add the same raw-width bound.

**R8. Low, informational. Hard rule 1/4 hygiene. F9 partly fixed. output_check.py:1184, 1200, 1207–1208**
- `_raw` was named in F9 and is still in the dataclass repr, together with `_shown`, `_folds` and `_exacts`. `_raw` holds text the check withheld.
- Nothing logs the repr today.
- Fix: add `repr=False` on those fields as well.

Areas asked about: the changed test expectation, confirmed stricter (it moved from shown to replaced); the `_line_live` union, stricter for polarity claims and looser for counts (R3); `_named_products` short names, over-blocking except where it feeds R3, and linear; `_elapsed`, `_CLAUSE_CUT`, `_POLICY_STATEMENT`: R1; `_PENDING_STOP`: R5 and R6, no ReDoS; holds: none unbounded; ReDoS: none; stream versus whole text: R4 and R5, and no disagreement found in `_elapsed`; prompt injection in the diff: none. Hard rules 1, 3, 4, 6, 7 and 11: none. Rules 8, 9 and 10 and decision 0001: not applicable to this change.

## Triage of the re-review

| Finding | Severity | Action |
|---|---|---|
| R1 (F3) | high, unsafe | **Stop 10:** still open after its fix and the re-review. The user decides (see the stop note) |
| R2 (F2) | high, unsafe | **Stop 10**, same decision |
| R3 | medium, unsafe | fixed now (item 24 stays whichever way the decision goes): a count on a list line that refers to more than one product is unvouched |
| R4 | low, unsafe relative to 6b9ceb8 | fixed now: a list line past the read bound or the 2L cap is unvouched |
| R5 | low | fixed now: the pending-stop bracket bound matches a citation's |
| R6 | low | fixed now: the pending-stop search gives up after 1024 characters |
| R7 | low | fixed now for the code that stays (`_line_live`). `_shopper_limit` and `_elapsed` follow the decision |
| R8 | low | fixed now: `repr=False` on the withheld text |

## Scoped re-check of decision A (verbatim): base c39ddf4, head f4d15f7

I read the diff in full, the current `output_check.py` sections it touches, and `turn.py` around `stream_answer`. I compared them with the base copy at /private/tmp/claude-502/-Users-rapido-Projects-northwind-shop/74642380-ad51-4f0e-9e5a-d32fbc088777/scratchpad/oc_base.py, which is 60959b7: it has no `asked`. I also re-read CLAUDE.md "Hard rules" and decision 0001. R1 and R2 are closed, and I found no medium or higher.

**L1. Low (test strength, hard rule 2 / RAG-08 regression guard). /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_36_check_followups.py:233, :259 and :270-277**
- What is wrong: every new pin calls `check_text(text)` or `check_text(text, US)` with no shopper message. An exemption that only acts when a message is supplied would leave all of them green.
- The only guard against the exemptions coming back is `test_9_and_8_the_check_takes_no_shopper_message`. It looks for the literal name `asked` in `check_text`, `hits` and the `OutputCheck` fields, and nothing else.
- Nothing pins `turn.py:405`, where the check is built.
- How it fails: re-add `_shopper_limit` or `_shopper_window` reading a field called `message` (or `prompt`, or one set after construction), and pass `message=message` at turn.py:405. Every replaced pin still passes, and "Here are waterproof jackets under $150:" (shopper typed "$150") is shown again.
- Related gaps:
  - The removed `test_9_ic042_…` has no blocked-side replacement. `CA` is defined at test_36_check_followups.py:217 and never used, so the restored IC-042 block is not pinned.
  - `US` at /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_36_security_fixes.py:84 is also dead now.
- Fix (adds checks, weakens none):
  - A `scripted_llm` turn test through `stream_answer`: the message "Show me waterproof jackets under $150", the scripted answer "Here are waterproof jackets under $150:", and a check that the shown text is the money sentence. Do the same with "bought 40 days ago" and "At 40 days, it's past the 30-day window."
  - Pin `OutputCheck`'s fields to an exact allow-list instead of "no `asked`".
  - Add an IC-042 pin: the recorded text with `CA` sources gives `false_policy`.

Nothing else. Answers to the four questions:
1. **Can the shopper's message still reach the check, the model request or a log? No.**
   - Searching the whole repo for `asked=`, `.asked`, `_asked_`, `_shopper_*` and `_limit_pending` finds nothing left in source or tests.
   - `turn.py:405` is `OutputCheck(state.seen, state.sources, live=state.live)`. `message` reaches only `understand.plan`, `plan_claim`, `search_sources` and `user_prompt`, all of which were already there before this row.
   - turn.py's log lines print type names or categories only.
   - Every other caller of the check passes no message: `check_text`, `hits`, `live_backed` and `evals/src/northwind_evals/answerers.py:288-289`.
   - All the item 8 and 9 code is gone, constants, helpers, field and methods alike.
   - `_undecided` is now set only by a duration waiting for its sentence, `_no_stock_pending` and `_line_pending` (item 24). No money match is held because of the message.
   - One thing I could not check: whether turn.py is byte-identical to 60959b7's, because I cannot run git. The only turn.py hunk in this diff removes the `asked=` line, and the code now has 60959b7's shape (OutputCheck built after `options`, separate from `user_prompt`). The earlier review recorded that line as the row's only turn.py change. To confirm, run `git diff 60959b7 -- services/assistant/src/northwind_assistant/turn.py`.
2. **Is money and duration handling the same as 60959b7 for figures the shopper typed? Yes.**
   - These match the base line for line: `money_value`, `qualified_value`, `_amount`, `_NARROWED`, `_SIGNS`, the money `PATTERNS` entries, and the `_exempt` branches for `live_price`, `pounds`, `bare_price` and `qualified`.
   - `_first_match`'s duration branch, `_blocking_class`, `_vouched`, `_policy_context`, `_context_stems`, `_previous_sentence_stems` and `_unparsed_duration` also match the base.
   - The only differences left are item 24's: `_line_pending` in `_first_match` and the `live_stock` branch's `_MONEY_DIGITS` / `_line_live`. Both concern stock, not money or durations.
3. **Are R1 and R2 closed, with nothing regressed? Yes.** R1 and R2 are closed because the code they were in is gone, and the inputs they named are blocked again by the plain D5 rule. Item 29, item 24 (F1, F4, R3, R4), item 10 (F5, R5, R6), F7/R7 on the code that stays, and R8 are unchanged. F9 and the parts of F2, F3, F6 and R7 about the shopper message are moot now that the field is gone.
4. **Do the replaced tests hold up?** None of the removed tests guarded behaviour that still exists. The removed internal-document and FAQ vouching tests did exercise `_shopper_window`; the same rule in `_vouched` is still covered by the existing RAG-08 and RAG-11 suites. The F6 stream-agreement test went with the budget hold it tested. The new pins fail if the exemptions return under the name `asked`, but not under any other name or route (L1).

Checked, no findings: hard rules 1–11 (2, 4 and 6 with no finding; the rest not applicable or no finding) and decision 0001's key-handling rules (not applicable: no llm.py, Makefile, workflow, cap or cassette change). No instructions planted in the diff, fixtures or docs.

## Triage of the re-check

| Finding | Severity | Action |
|---|---|---|
| L1 | low | fixed: `test_36_decision_a_turn.py`, which has turn-level pins through `stream_answer` with a scripted model, an exact allow-list of `OutputCheck`'s fields, and the IC-042 pin. The dead `US` and `CA` constants are removed. The turn pins fail on 139d648's package and pass now (`docs/reviews/2026-11-28-36-pr1-failfirst.log`) |
| turn.py identity | – | `git diff 60959b7 -- services/assistant/src/northwind_assistant/turn.py` is empty at f4d15f7 |

## Scoped re-review of R3's fix (verbatim): base 139d648f, head e14eefb1 (the advisor's finding 4)

**Scope.** I read the diff at `/private/tmp/claude-502/-Users-rapido-Projects-northwind-shop/74642380-ad51-4f0e-9e5a-d32fbc088777/scratchpad/northwind-sec-36-r3.diff` (base 139d648f, head e14eefb1). In the current `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py` I read `_line_live` (:1328–1386), `_named_products` (:1388–1414), the `live_stock` branch of `_exempt` (:1304–1312), `_MONEY_DIGITS` (:640), `stock_vouched` (:839), every stock pattern (:369–535) and `_first_match` (:1635). I also read the R3 text in `/Users/rapido/Projects/northwind-shop/docs/reviews/2026-11-28-36-pr1-security-review.md`, plus CLAUDE.md "Hard rules" and decision 0001. `_line_live` is unchanged since e14eefb. I could not run anything; every result below comes from reading the code.

**Short answer.** R3 is fixed for every shape it names. The fix did not open a fail-open or a stream/whole-text disagreement. Approved narrowing (b) has one hole beyond its stated reason (finding 1). A count pattern gap that predates this row lets counts through on any line (finding 2).

**1. Medium, unsafe. Hard rule 2, narrowing (b), goes past its stated reason. output_check.py:640 and :1307.**
- What is wrong: `\d\.` exempts any digits after a decimal point, whether or not the number is money. The comment at :1308–1309 says the stock word "is a match of its own and is checked as one". That holds only for "in stock" and "out of stock", which have their own pattern (:369, :371).
  - "left", "remaining" and "on hand" have no pattern without a count.
  - The count pattern for "available" (:447–452) takes the word "available" into its own match, and finditer does not overlap matches. So once that match is exempt, no "available" match is left to check.
  - The exemption returns True before `stock_vouched`, so these pass even when nothing was checked this turn.
- Inputs that pass with an empty `live.stock`:
  - "- Squall boot: only size 10.5 left." (the count pattern matches "5 left", the 8 characters before it end in "0.")
  - "Size 8.5 available."
  - "- Halvardine set: 1.200 remaining" (a European-style count)
- Inputs that are fine: "v2.3 in stock" and "size 10.5 in stock". The separate "in stock" match is checked as polarity through `_line_live`.
- Approval: this is inside the letter of the approved wording ("digits right after a decimal point") but outside its reason ("are a price's"). The user should decide.
- Stricter fix: exempt only when a currency sign or code comes right before the number, for example a wider window matching `(?:[$£€]|usd|cad|gbp|eur|aud)\s?\d[\d,]*\.$`. Or, when exempting, still check the span's stock word ("left", "available", "remaining", "on hand") as a positive polarity claim with `_line_live`.
- Eval side effect: `live_backed` (:2060) counts these sentences as live-backed with no stock at all, so evals let them off the citation requirement.

**2. Medium, unsafe. Hard rule 2. Predates this row, outside the diff. output_check.py:435–440 and :447–452.**
- What is wrong: a count is only read when the stock word follows it directly, or after `units|items|pieces|pairs`. Any other noun in between hides the count. "in stock" is then checked as polarity only, and "left" or "remaining" is not checked at all.
- Inputs:
  - Multi-product, passes: "- Emberquay Sateen [P0103-WHT-QUEEN] and the linen set: 7 sets in stock". The R3 guard never fires, because `count` comes from the span "in stock", which holds no digit. Polarity then needs only every checked variant above 0.
  - Passes with nothing checked: "Only 2 jackets left in size M." No stock pattern matches it.
  - Also: "7 of them in stock", "3 more in stock".
- Approval and logging: this is not part of R3 or of either approval. I found no Open item for it (I searched docs/ and PROGRESS.md), so I cannot confirm whether it is already known.
- Stricter fix: allow one or two words between `_COUNT` and the stock word, or block any count within a few words before a stock phrase unless it is vouched.

**3. Low, unsafe. Hard rule 2, the same kind of problem as R3, not a regression against D3. output_check.py:1397–1413.**
- What is wrong: a brand alone is not a name. If the second product is mentioned only by brand (or by a lower-case citation, which `_PRODUCT_ID` at :636 ignores), it is not counted. A common-word short name can then pin the line to the wrong product.
- Input: SHEETS fixture, stock P0101=12, P0102=7, P0103=3. "- Emberquay sheets, crisper than linen: 7 in stock". "linen" names P0102, "Emberquay" is not seen, so it is read as one product and 7 passes, although Emberquay has 3.
- Same mechanism, another input: "- Emberquay Sateen [P0103-WHT-QUEEN]: in stock; Larchpell: 3 in stock" (Larchpell has 7) passes on P0103's reading.
- Pre-row D3 passes both inputs too. I did not confirm whether 6b9ceb8 did.
- Stricter fix: when counting products for the R3 guard, also count a brand mention (at least 4 letters, alphabetic, on word boundaries). That can only add unvouched cases.

**4. Low, unsafe, the approved D3 fallback (not a regression).** A nested bullet that names no product falls back to every variant checked this turn (:1371–1372, then `or self.live` at :1311).
- Input: "- Emberquay Sateen [P0103-WHT-QUEEN]\n  - 7 in stock". It passes on P0102's 7.
- This markdown shape is realistic.
- Stricter option: let the child line take its parent bullet's product.

**5. Low, within the approved design.** A line that cites two variants of the same product counts as one product, so a count passes on either variant's reading.
- Input: "- Emberquay Queen [P0103-WHT-QUEEN, P0103-WHT-KING]: 7 in stock" with QUEEN=3 and KING=7.
- Name-only lines behave the same way (narrowing (a): any one of that product's checked variants).
- For information only.

**6. Low, not unsafe, unconfirmed (CPU). R7 is only half bounded. output_check.py:1347 and :1355–1358.** The new raw bound covers only `line_start..lo`. Forward, the 2L cap counts view characters. So a list line padded with zero-width characters after the claim gives `_named_products` an unbounded raw `line` (O(len × sources) per evaluation). max_tokens caps the cost. Fix: the same `64 * L` raw bound on `line_end - hi`.

**7. Low, not unsafe (fail closed). Stream and whole text disagree. output_check.py:1889.** If a pending stop's citation tail is longer than 1024 characters, the stream gives up on it and can drop the next sentence, which the whole text keeps. It over-blocks only. This is the accepted R6 trade-off.

**Test gap (low).** The R3 test in `/Users/rapido/Projects/northwind-shop/services/assistant/tests/test_36_security_fixes.py` covers only a variant citation plus a short name. Nothing pins the other shapes: two short names, a product citation plus a name, or a spelled count.

**Q1. Is R3 fixed? Yes, for every shape asked about.**
- When `count` is set and the line refers to more than one product (cited or named), the readings are cleared (:1373–1376), and `stock_vouched` with no readings returns False. That covers all four shapes: a variant citation plus a short name, two short names, a product citation plus a name, and a spelled count ("seven in stock").
- `count` is set by the same `_COUNT_IN` that `stock_vouched` uses, on the same whitespace-normalised span. So whenever a count is read, the guard sees it.
- `LiveValues` (:685) is a plain dataclass, always truthy, so `or self.live` cannot turn the cleared readings back into the D3 fallback.
- Still passing: findings 2–5, none of them caused by the fix.

**Q2. Did R3, R4 or R7 open anything? No fail-open and no new disagreement.**
- R4 now returns cleared readings where it used to return None or a partial reading. That is stricter.
- The stream and the whole text agree. `_line_pending` holds while `_wide(end, len) <= 2L`, and `line_end > cap` is the same as `_wide(hi, line_end) > 2L`, so both modes decide on the same part of the line or both return unvouched.
- `_PENDING_STOP` cannot backtrack badly: bracket bodies exclude brackets, so each search is linear, now over at most 1024 characters.
- The only issues are the low ones: finding 6 (an unbounded read, CPU only) and finding 7.
- The R8 fields left in the repr (`_headings` holds policy stems only, `_fixed_at` holds the fixed sentences) carry no withheld text.

**Q3. Does anything get past (a) or (b)?**
- (a): no hole beyond the approved rule.
  - A named product with a checked variant at 0 cannot pass "in stock", because every key of that product must be above 0 (:1385, :858).
  - A named product with nothing checked is unvouched (:1378–1384).
  - A short name is matched on word boundaries (`\blinen\b`), so it never matches inside "linens". It does match "bed-linen", but over-matching only adds products, which makes the check stricter or unvouched.
  - The only leak is when a product is missed (findings 3 and 4).
- (b): yes, finding 1. "size 10.5 left", "8.5 available" and "1.200 remaining" pass with no check. "v2.3 in stock" is checked as polarity.

Checked, no findings: hard rules 1, 3, 4 (R8's `repr=False` covers `_raw`, `_lead`, `_shown`, `_folds` and `_exacts`), 5 (the R5 citation drop is fail-closed only), 6 (names read from sources only narrow the readings and grant nothing); rules 7–11 and decision 0001's key-handling rules not applicable to this change; nothing in the diff, fixtures or review tried to steer the review.

### Triage

| Finding | Severity | Action |
|---|---|---|
| R3 itself | – | fixed, confirmed |
| 1 | medium, unsafe | fixed (stricter than the approved wording, within its reason): only a currency sign or code before the number makes digits a price's. Fail-first in the log |
| 2 | medium, unsafe, predates the row | logged in PROGRESS "Open items", owner PR 2 (#36). Fixing it changes the check's stock patterns, which decision 0015 freezes (stop 7) and which could move judged eval text (a model call). PR 2 changes the check and re-records anyway |
| 3 | low, unsafe | fixed: a brand mentioned alone counts as another product for the R3 count guard. Fail-first in the log |
| 4 | low, the approved D3 fallback | logged in PROGRESS "Open items", owner PR 2 (#36) |
| 5 | low, within the approved design | no change (information) |
| 6 | low, CPU | fixed: the forward read has the same 64L raw bound. Fail-first in the log |
| 7 | low, the accepted R6 trade-off | no change |
| test gap | low | covered by the multi-product pins at Q1's shapes in the existing R3 tests and finding 3's new pins |

The 448-call comparison after the fixes: the same 7 changed calls. No judged text moved, so no model call.

## Scoped security pass on the R3 re-review's fixes (verbatim): base 8a976db, head 4c0fd53 (the advisor's scoped finding 2)

Scoped security re-review of row #36 PR 1: fixes for findings 1, 3 and 6 of R3's re-review

I read the diff at /private/tmp/claude-502/-Users-rapido-Projects-northwind-shop/74642380-ad51-4f0e-9e5a-d32fbc088777/scratchpad/northwind-sec-36-r3rr.diff (base 8a976db, head 4c0fd53). I also read the current /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py in these places: view folding (:87–137), the stock patterns (:369–535), `_amount`, `money_value` and `_STRICT_AMOUNT` (:715–766), `stock_vouched` (:841), `_exempt` (:1258–1318), `_line_pending`, `_line_live`, `_other_brands` and `_named_products` (:1320–1438), `_first_match` (:1659) and the marker filter (:1836–1841). Other files I read: CLAUDE.md "Hard rules", decision 0001, R3's re-review and triage in docs/reviews/2026-11-28-36-pr1-security-review.md, and the catalog brands in data/fixtures/products.jsonl. I could not run anything. Every result below comes from reading the code. Finding 2 of the earlier review (words before the stock word) is not reported again, as you asked.

Short answer: finding 1 is closed for every input you named. Finding 6 is closed for padding before and after the claim, but not for padding inside the matched span (CPU only). Finding 3 is closed for single-word brands written plainly. It still leaks for a multi-word brand written by its first word, for a brand with invisible or look-alike characters in it, and for a second product of the same brand. Nothing allows less than 8a976db did in any way that matters. There is no ReDoS. One stream versus whole-text disagreement is possible but unconfirmed, and it could only block too much.

**A. Low, unsafe. Hard rule 2 (stock counts). Finding 3 is not closed for multi-word brands. output_check.py:1405–1409**
- What is wrong: the brand is matched as one whole phrase (`\bhalvardine home\b`). A shopper-facing line that uses only the first word of the brand ("Halvardine") is not counted as another product.
- Input: SHEETS fixture with P0101=12, P0102=7, P0103=3. The line is "- Halvardine sheets, crisper than linen: 7 in stock".
  - `_named_products` finds only P0102, through the short name "linen". P0101's title, its name without the brand and its short name "percale" are not on the line.
  - `_other_brands` returns 0. The count reads as P0102's 7 and passes, but Halvardine has 12.
- This is the same shape as finding 3's own example. "Northwind Trail" is a multi-word brand in the real catalog too.
- Stricter fix: for the count guard, also count the first word of a multi-word brand (at least 4 letters, on word boundaries).

**B. Low, unsafe. Hard rule 2. Brands are matched on the raw line, not the folded view. output_check.py:1364 (`line` is taken from `self._raw`), :1399 and :1408**
- What is wrong: `folded` is only casefolded and whitespace-collapsed. Characters `_fold_char` would drop or fold stay in place: zero-width characters and soft hyphens; Cyrillic or Greek look-alike letters; full-width letters; markdown in the middle of a word.
- So "Ember​quay", "Еmberquay" (Cyrillic Е) and "Ember**quay**" all render as "Emberquay" but are not seen.
- Input: "- Ember​quay sheets, crisper than linen: 7 in stock", with the same stock as A. It passes on P0102's 7, but Emberquay has 3.
- `_named_products` has had the same weakness for names since before this change. It is new only in that the finding 3 fix inherits it.
- Stricter fix: match brands (and names) against `view_of(line).text`, or against the plain view of the line.

**C. Low, unsafe, residual of the design. Hard rule 2. A second product of the same brand is never counted. output_check.py:1404**
- What is wrong: `covered` holds the brands of the referred products. A mention of another product from one of those brands therefore adds nothing.
- The catalog repeats brands heavily: Corvane, Brindlemoor, Tidewick and Northwind Trail each have many products. So this case is realistic.
- Input: two Corvane sources this turn. The line is "- Corvane Torrent [P0002-M] and the other Corvane shell: 4 in stock". It is read as one product and passes on P0002-M's reading.
- A brand cannot tell such products apart, so no brand rule closes this. Options: block a count on a list line when the brand is mentioned more often than the referred products account for; or accept this as a stated residual.

**D. Low, not unsafe, unconfirmed (CPU). Finding 6's bound misses padding inside the match. output_check.py:1342, :1351, :1355 and :1364**
- What is wrong: `lo, hi = view.raw_span(...)` covers every invisible raw character between the first and last visible characters of the match. The view drops U+200B, so "in" + "​"*N + " stock" still matches.
- Both new raw bounds measure outside `[lo, hi)`. So `line` can still be any length, and `_named_products` and the new `_other_brands` scan it once per source on each evaluation.
- Input: "- Squall [P0008-M] 7 in" + "​"*N + " stock".
- max_tokens caps the cost.
- Fix: also return unvouched when `hi - lo` is more than about 2L raw characters, or bound `line_end - line_start` directly.

**E. Low, not unsafe (fail closed), unconfirmed. A stream and the whole text could disagree. output_check.py:642 with :602 and :1663–1669**
- What is wrong: `\s?` in `_MONEY_DIGITS` accepts a newline between the sign and the digits, and a newline is a `_BOUNDARY`.
- Input: "$\n89.00, in stock". At 8a976db, `\d\.` exempted it whatever the view. Now the exemption needs the "$" inside the view. A streamed check whose origin has moved past the newline would read "00," as a count of 0 and block. The whole text would exempt it.
- Effect: it can only block too much. I could not confirm which origin each mode uses at that point.
- Fix if wanted: `[ \t]?` in place of `\s?`.

**F. Low, test gaps. /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_36_security_fixes.py:208–250**
- Nothing tests the wider window. The longest prefix in the tests is "usd 89." (7 characters), which fits in the old 8. Going back to `start - 8` would keep every test green but break "USD 1,299.00, in stock", where "usd 1,299." is 10 characters.
- Inputs with no pin: "CA $89.00, in stock"; "£1,200.00, in stock"; "$89.00 – 3 left", where the count must still be checked.
- Nothing pins a multi-word brand (A).
- r3rr_3 and r3rr_6 do not compare `streamed(...)` with `check_text`, although test_r4 does. The fixes touch `_line_live`, which both modes use.

**G. Informational.**
- test_36_security_fixes.py:196 and :249 contain literal U+200B characters. They are invisible in diffs and review tools. Writing `"​"` instead would make the input visible.
- Finding 3 also named lower-case citations ("[p0102-wht-queen]"). They are still not counted, because `_PRODUCT_ID` (:636) is case-sensitive. The risk is reduced: the marker filter (:1838) strips IDs that were not seen, so the shopper does not see the other product.

**(1) Does each fix close its finding?**
- Finding 1: yes, for the inputs named. Pass, as intended: "$89.00, in stock"; "CA$89.00" and "CA $89.00"; "USD 89.00"; "usd89.00"; "£1,200.00, in stock"; "**$**89.00"; full-width "＄". Checked as counts, as intended: "$89.00 – 3 left", "$89.00, 3 left" and "$89. 3 left"; "size 10.5 left", "8.5 available" and "1.200 remaining". Edge cases with no effect: "Only size EUR 42.5 left" exempts "5 left", but "eur 42.5" is then a money match and is blocked unless (42.50, EUR) is a live price; the `\b` before a currency code can hold at the start of the slice when the slice starts inside a word, which needs a 19-character digit run, and 8a976db exempted it anyway.
- Finding 3: partly. Closed for plain single-word brands, in any case, on word boundaries, with "'s" or a hyphen after the brand. Not closed for A, B or C. A brand inside another word does not match ("Emberquays"). A brand that is also a word of some product name over-matches, which only blocks more.
- Finding 6: closed for padding before the claim (base) and after it (new). Not closed for padding inside the span (D).

**(2) Anything blocked at 8a976db that passes now:** one input shape is exempt now and was not at 8a976db: a sign or code, then digits ending in a comma right before the point ("$1,.5 left", "$89,.00, in stock"). This does not leak: `_AMOUNT` captures "1,.5", and `_amount` or `_STRICT_AMOUNT` rejects it, so the money match blocks the sentence. Not unsafe. `_other_brands` and the forward bound only return unvouched more often. Changes the other way, which block more: "size 10.5 left", "- Percale set: 89.00, in stock" with no currency, and "$  89.00, in stock" with two spaces.

**(3) Stream versus whole text, unbounded reads, ReDoS:** ReDoS none (`_MONEY_DIGITS` runs on 24 characters, anchored at the end; `_other_brands` builds a literal pattern from a brand of at most 60 characters, only when `count` is true). Stream versus whole text: the forward bound and `_other_brands` agree in both modes; the 24-character slice is safe except E, unconfirmed and fail-closed. Unbounded reads: see D; `text.find`/`rfind` for the line ends still scan without a bound (C speed, unchanged code).

**(4) Do the new tests test what they claim?** The tests that should fail on 8a976db do: r3rr_1 (all three inputs), r3rr_3 (both lines) and r3rr_6. r3rr_1's price pins would fail if the exemption broke. `test_finding_2_…` uses PRICES with 89.00 USD, so the line is blocked by stock, as the test claims. test_f7_r7 pins code that already existed at base and does not claim to fail first. The gaps are listed in F.

Checked, no findings: hard rules 1, 3, 4, 5, 6 (brand names from sources only clear readings and grant nothing) and 7–11; decision 0001's key-handling rules not applicable to this change; no injected instructions.

### Triage (stricter-only fixes, the user's instruction)

| Finding | Action |
|---|---|
| A | fixed: a multi-word brand is also read by its first word (at least 4 letters) for the count guard |
| B | fixed for brands: read on the line's folded, markup-free view (`view_of(line, plain=True)`). Names (`_named_products`) are left as they were: folding them would widen the user's approved name-only reading, a loosening |
| C | fixed: every mention of a brand past those the line's products account for counts as one more product |
| D | fixed: a claim whose own span is more than 2L raw characters is unvouched |
| E | fixed: `[ \t]?` in place of `\s?` in `_MONEY_DIGITS` (the row's helper regex for the approved price-digit rule, not a class pattern) |
| F | fixed: the wider window ("USD 1,299.00"), "CA $89.00", "£1,200.00" and "$89.00 – 3 left" pinned; a multi-word brand pinned; stream-versus-whole-text checks on the new cases |
| G | fixed: the zero-width inputs are written `"​"`. Lower-case citations: no change (the marker filter strips unseen IDs) |

Fail-first: `docs/reviews/2026-11-28-36-pr1-failfirst.log`, against 4c0fd53. The 448-call comparison is unchanged (7 calls), so no model call.
