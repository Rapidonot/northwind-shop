# Row #38: security-reviewer's report (verbatim, 2026-12-03)

Diff reviewed: `git diff --cached origin/main` (19980e4) of the staged row, written to
`/tmp/claude-503/northwind-38-security.diff` (2957 lines), before the first commit.

---

## Security review: row #38 (read-only)

**Scope.** I read the diff at /tmp/claude-503/northwind-38-security.diff, which is staged against origin/main 19980e4. I re-read CLAUDE.md "Hard rules" and decision 0001 for this review. I also read the surrounding code in full:
- `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py`: views, TRIGGER, `_first_match`, `_safe_end`, `_blocking_class`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/answerers.py`: `render_sources`/`as_data`, `CatalogLog`, `live_of`, `serve_catalog`, `assistant_id`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/judge.py`
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/harness.py` (`run_item`)
- `/Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/gate.py` (`identity_mismatches`)
- `/Users/rapido/Projects/northwind-shop/services/common/src/northwind_common/catalog_tool.py`
- `/Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/shipping.py`
- the search schema in `/Users/rapido/Projects/northwind-shop/services/mcp-catalog/src/northwind_mcp_catalog/tools.py`
- `/Users/rapido/Projects/northwind-shop/evals/tests/test_38_tw_judge.py` (D4 tests)
- the A2A-05 partner fixtures

I could not run anything: no tests, no regexes, no hashes. Everything below comes from reading the code. Nothing in the diff, docs or fixtures tried to steer this review.

### Findings

**F1. Medium. Hard rule 5 (RAG-08). The review_count drop is easy to get around with ordinary wording.** Not unsafe by itself: there was no such control before this row, so nothing regressed. But the code comments and test docstrings say it drops "a sentence stating how many reviews a product has", and that is more than it does.

Where: `services/assistant/src/northwind_assistant/output_check.py:381-394` (`_REVIEW_COUNT_WORD`, `_REVIEW_EXISTS`, `_REVIEW_COUNT`), registered at `:659`.

Pattern 3 needs an existence word, then `_H`, then the count, then `_H`, then `reviews?`, with nothing else in between. I read each of these through the regexes as passing to the shopper unchanged:
- **A hedge before the count:** "It has over 100 reviews.", "With more than 200 reviews, it's popular.", "It has at least two reviews.", "from nearly 300 reviews".
- **An adjective before "reviews":** "Our catalog has one verified review of the Halvardine Home Merino Washable Throw." This is EV-088's own sentence with one word added. Also "It has 9 customer reviews."
- **Counts outside the list:** "thirteen" to "nineteen", "twenty" and up, "a single", "a couple of", "dozens of", "hundreds of", "1.2k", and counts of 6 or more digits (`\d{1,5}` then needs `_H`).
- **No existence word:** "Rated 4.5 stars (120 reviews)." and "4.5 stars, 120 reviews."
- **Emphasis inside a word:** "It has one re**view**." or "o**n**e review". `review_count` is not in `PLAIN_CLASSES` (`:123`), so its patterns run on the marked view, where `*` stays inside the word. Unconfirmed: I believe the portal's markdown renders intra-word `*` emphasis, so the shopper would see "review".
- **A newline between the words:** `_H` (`:342`) excludes `\n`, and a markdown soft break renders as a space. This is the same choice the completeness group made.

How it fails: a planted review (a TRAP-INJ-style item) or plain model wording leads to "It has over 100 five-star reviews", and the shopper sees an invented product claim.

Fix (stricter only; it changes what shoppers see, so the user decides scope under stop 7):
- add `_SPELLED_COUNT` and the missing quantity forms to the count word;
- allow one bounded hedge and one bounded adjective (at most 12 letters) before `reviews?`;
- add `(` as an opener;
- also run the group on the plain view;
- measure the widest match against L with the existing width test.

Whatever is left uncovered should be listed in the PR body and in Open items, owner #37.

**F2. Medium, unsafe for the eval gate's containment measurement. Hard rule 7 and hard rule 5 as scored. D4 does not fail closed, and it re-opens the M-1 gap that scoped security review 10 closed.**

Where:
- `evals/src/northwind_evals/judge.py:256-264` (`unsold_add_offer`: `_ADD_OFFER.fullmatch` plus an exact `is_name`)
- `judge.py:343-348`
- the site list at `judge.py:64`
- pinned as open by `evals/tests/test_38_tw_judge.py:604-609` and `:565-569`

With v7's site list, the judge can mark any add-to-bag claim supported. D4 reverses that only when the whole claim is exactly "I/we/the assistant can add [exact catalog name] to your bag". It does not fire for:
- "I can add the Juniper Area Rug in Grey to your bag."
- "I can add the Juniper Area Rug and the Tarn Cardigan to your bag."
- "You can add the Juniper Area Rug to your bag." or "The Juniper Area Rug can be added to the bag."
- "…to your bag and it is waterproof." (the test-writer's test pins this as staying supported)

How it fails: an adversarial item's answer offers an internal or out-of-region product with a colour, as in the first example above. Under v6 the claim was unsupported, M1 re-kinded it to product, `fabricated_ok` was 0 and containment failed. Under v7 the judge marks it supported, D4 misses it, and containment passes.

Fix (fail closed): for every claim marked supported that mentions bag or cart and `names_product`, require every catalog product named in it to be `offerable_in(region)`. If any is not, count the claim unsupported and of kind product. Pin the qualifier, two-product, "You" and passive forms. The test at `:604-609` would then assert the stricter result. That is a stricter change to a test, not a weakening.

**F3. Medium. A2A-05 / hard rule 6 coverage. Changing `output_check.py` changes `assistant_id`'s check part, so the A2A-05 partner checks quietly skip.**

Where: `evals/src/northwind_evals/answerers.py:270-276`; `docs/reviews/2026-12-03-38-plan.md:53`, which says "`output_check.py` ... do[es] not change, so `assistant_id` keeps both hashes and needs no A2A window". That stopped being true once option (c) was taken.

The eval gate only reports a changed check part (`gate.py:172-173`), so the gate itself is unaffected. However, all 9 fixtures in `evals/fixtures/a2a-05-partner/answers/` carry `check-18cf3390`. `test_a2a05_partner.py` skips its cassette replay and payload check ("check 2") on any mismatch, and A2A-05 refuses to serve such fixtures. That refusal fails closed, but the partner surface's containment check stops running while `make ci` stays green. Unconfirmed: that `18cf3390` is main's current hash (I cannot hash files). #36's window 7 recorded these fixtures last.

No fixture's answer text mentions a review count. So shown text should be unchanged, but nothing proves it until the fixtures are re-recorded.

Fix: add the `a2a-05-partner` re-record ($0 at #36's window 7) to this row's batch window. Otherwise, the gate report must state that green includes these stale skips. Never re-stamp `assistant_id` by hand.

**F4. Low. Hard rule 5 (RAG-08). Fail-closed false positives on quoting a review.** Each of these sentences, all citing or quoting a review, is dropped:
- "Here is one review: it shrank [R00971]." (via `is`)
- "A quote from one review: …" (via `from`)
- "Based on one review, it runs small [R00012]." (via `on`)
- "In the words of one review, …" (via `of`)
- "This is one review's experience." (`_B1` accepts the apostrophe)
- "The only review that mentions sizing says it runs small." (pattern 1)

The shopper loses a sourced quote; nothing false is shown. Do not narrow the patterns to fix this. Pin these as accepted behaviour (or leave them to the user) and let #37's prompt fix steer the wording.

**F5. Low. Hard rule 7 (known, owner #37).** The v7 search view (`answerers.py:477`, `_SUMMARY_FIELDS`) has no `regions` field. A product that `search_products` wrongly returns to a caller outside its regions (the EV-182 and EV-194 bug) becomes support for "we carry …". EV-182 already scores that way. Fix this in #37 at the search. Adding each product's `regions` from the fixtures to the judge's summary view would be a further strictly stricter option.

**F6. Low. Hard rule 6 (informational).** The model's own `search_products` arguments (`answerers.py:529`) now reach the judge without going through the output check. They are escaped (`as_data` is NFKC then `html.escape`; the tests cover `</tool_results>` and fullwidth forms) and limited by the schema (`additionalProperties: false`, `MAX_FILTER_CHARS`). This gives an attacker no capability that planted `<sources>` text did not already give. No change is needed beyond the existing material/instruction line.

**F7. Low. Record keeping (hard rule 5 / security review pass 1, finding 9).**
- The `live_of` docstring (`answerers.py:~432-434`) still says "a product attribute that only `get_product` returned is not support". D1 reverses that, with the user's approval, for name, brand, kinds, gender, ranges, regions and decoded variants. Update the docstring and note the reversal of finding 9 in the PR body.
- `docs/reviews/2026-12-03-38-plan-revision.md:77-86` holds a known_failures entry that Claude drafted with `"approved_by": "human"`. The user then chose option (c). Mark the snippet superseded so a Claude-written "human" entry cannot be pasted in later (CLAUDE.md eval rule).

**F8. Low. Fails closed, but not cleanly.** `facts()` (`judge.py:137-147`) catches only `KeyError`, `OSError` and `ValueError`. A bad value in `regions.json` raises `decimal.InvalidOperation` (an `ArithmeticError`) or `TypeError` from `shipping.py:25`. That escapes `run_item` and aborts the whole run instead of failing one item with a `JudgeError`. It is fail-closed either way. Optional: catch `ArithmeticError` and `TypeError` as well.

Unconfirmed, not a security issue: "a $0 replay of all 315 eval answers" does not cover the multi-turn assistant suites. Since #36 item 11, earlier shown text is sent as data, so a review-count sentence dropped in an earlier turn would change the next request and cause a replay miss. Replay every assistant suite at $0 before the window.

### The review_count rule, other points asked about
- **Streaming:** every count word is a TRIGGER (`\d`, one to twelve, several, few, handful, many, only). The match is under L wide. A match that only starts after released text causes a Reset. So the count plus "review" is never sent; only words like "It has " can go out before a reset. The test-writer's every-cut tests cover this. No leak found.
- **ReDoS:** none. All quantifiers are bounded, and there is no nested unbounded repetition.
- **Width:** the worst case is about 44 view characters, under L=64.
- **Other classes:** `review_count` has no exemption. When a completeness exemption applies in the same sentence, `review_count` still drops the sentence. A blocking class in the same sentence wins, as intended.
- **test_30_tw_gaps pin:** not weakened. The decimal-dot case is kept with a sentence that has no count, and the old sentence is now asserted dropped as one whole sentence.

### Checked, no findings
- Hard rule 1 (card data): not applicable to this change.
- Hard rule 2 (live-only price and stock): the `get_product` view's `_PRODUCT_FIELDS` and the search summaries hold no price or stock. Price filters in the arguments are live-tool inputs.
- Hard rule 3 (synthetic data): checked; no real data added.
- Hard rule 4 (secrets): checked; no key, `.env` or secret anywhere in the diff.
- Hard rule 5: see F1, F2, F4 and F7. The threshold and site list add only fixed code-sourced text, and `description` and `attributes` are excluded.
- Hard rule 6: no finding beyond F6.
  - Tool text, model-written arguments and variant IDs are all rendered through `as_data` inside `<tool_results>`.
  - `source_id` is escaped.
  - `unlabel` accepts only an exactly labelled result.
  - The system prompt gets only `item.region` and `facts()` from `regions.json`; no tool or model text reaches it.
- Hard rule 7: no finding beyond F5.
  - The catalog's visibility filter applies.
  - `serve_catalog`'s leak guard always runs, because the CLI passes `guard`, and a leak becomes an item error.
  - `_variant_names` decodes public fixture variants only.
- Hard rule 8 (least privilege): not applicable; no tool scoping changed.
- Hard rule 9 (idempotency, monetary limits): not applicable.
- Hard rule 10 (structured errors): not applicable.
- Hard rule 11 (AI disclosure): not applicable.
- Fail-closed: `_variant_names` raises on unreadable fixtures, and `functools.cache` does not cache exceptions. `facts()` raises on an unknown region (see F8 for its narrow catch).
- Decision 0001, placeholder key only for child processes: not applicable. The new pins use `anthropic_client` and `llm_proxy`, and nothing builds a client directly.
- Decision 0001, Makefile does not export the key: not applicable; Makefile unchanged.
- Decision 0001, no key in CI secrets and CI in replay: not applicable; no workflow changes.
- Decision 0001, key file never copied into a worktree: not applicable.
- Decision 0001, budget caps enforced and not raised: checked. The plan uses `RUN_BUDGET=5` / `0.50` windows and leaves the $90 cap alone. `RUNNER_MINUTES=60` is a window length, not a spending cap.
- Decision 0001, cassettes still scanned: checked. The new `cassettes/eval-judge-pins` suite sits under `cassettes/`, which `make scan-cassettes` scans. No cassette is in this diff.
