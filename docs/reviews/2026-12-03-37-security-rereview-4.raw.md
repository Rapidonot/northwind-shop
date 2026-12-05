Scoped security re-review, row #37: the order-01 refusal opening (read-only)

(Verbatim report of the security-reviewer subagent, 2026-12-05. Diff: base 9ff319b, working tree:
output_check.py, test_a2a05_partner_criteria.py, test_37_order_refusal.py.)

Diff: /tmp/claude-503/northwind-37-order-refusal.diff (base 9ff319b40a13547b2a167dd4e3518c37099224ea, working tree against HEAD).

Result: no findings at critical, high or medium. There are two low/informational notes and one process note. None of them needs a change to the check code.

Before reviewing I read the Hard rules in /Users/rapido/Projects/northwind-shop/CLAUDE.md and /Users/rapido/Projects/northwind-shop/docs/decisions/0001-llm-first-order-and-record-replay.md. I also read these in full where relevant:
- output_check.py: lines 2863-2944 and view_of at 126-141
- turn.py: lines 476-545 (the partner path)
- the criteria test, the new test file, test_36_pr2_completeness_partner.py:340-530
- the order-01 fixture
- assistant_id in evals/src/northwind_evals/answerers.py:284-292

Nothing in the diff, the test strings or the fixtures tried to steer this review.

FINDINGS

L1. low (informational). /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py:2907. Hard rule 6.
- What is wrong: your brief says the match runs on "the lowercased plain view". It does not. `view_of(shown)` is called with the default `plain=False`, so markdown markers stay in the text being matched.
- How it plays out: a model answer "**I can't** place orders in chat. I can add it to your bag." does not swap. It goes down the non-swap path. That path still drops the bag-offer sentence (it also uses `view_of`), and `partner_answer` still appends the disclosure.
- Effect: in the eval, check 3 fails closed, because the text is not the allowlisted string. At runtime nothing extra is shown and no offer goes out. This is fail-safe and not a hole. The code comment makes no "plain" claim, so only the brief, and the gate report if it repeats the wording, needs correcting. Do not "fix" this by widening the match further without the user's say: that would go beyond condition 1.

L2. low (informational). Same location, rules 5 and 6.
- What is wrong: "I can't place orders in chat" is a more natural phrase than the old opening, so the swap will fire more often on mixed requests.
- Example: the partner asks "Can you order it, and is it waterproof?" and the model answers "I can't place orders in chat, but it's waterproof [P0003]." The partner then gets only the refusal and the disclosure, and the cited answer is lost.
- Steering: a partner, or retrieved text, can also push the model into this opening. All that achieves is suppressing the partner's own answer.
- Why this is not a security finding: the swap only removes text. Its output is the fixed `ORDER_REFUSAL`, plus whichever of the model's own sentences match `_DISCLOSES` and contain no `_BAG_OFFER`. Those sentences are a strict subset of what the non-swap path keeps, because both use `_sentences` and `_BAG_OFFER` the same way. No text is added, no tool is granted, and with no markers left, `cited_ids` produces no source cards (turn.py:539-540). The same behaviour already existed for the old opening. Treat this as a product trade-off the user accepted, not a defect.

P1. process (not a security defect).
- The working-tree fixture /Users/rapido/Projects/northwind-shop/evals/fixtures/a2a-05-partner/answers/order-01-breakwater.json:7-8 still has shown/sent "I can't place orders in chat. I'm an AI assistant." That string is now one of the failing mutants (criteria test :209 and :212). So until the fixture is regenerated, the pin at evals/tests/test_a2a05_partner_criteria.py:195 and check 3 on order-01 (:188) fail. That is the expected fail-first state.
- Changing output_check.py also changes the `check-<sha8>` part of `assistant_id` (answerers.py:284-292). All nine partner fixtures are therefore stale, and `test_partner_turn` in replay skips them with STALE until they are re-recorded. Those skips are not evidence.
- The fixtures sit on the control surface (`evals/fixtures/**`) and must come from the recorder, never from a hand edit. The model input does not change: `partner_text` runs only after the model has finished. Whether recording reuses cassette 91111187… or spends is unconfirmed. The gate report should list any cassette that is added or replaced.

CHECKS ON YOUR SPECIFIC QUESTIONS

- Can the widened opening hide or carry something it should not? No. The match is anchored with `.match` at position 0 after `\s*`. It requires the exact subject "i", either "can't" (straight or curly apostrophe) or "cannot", then "place orders in chat" with a word boundary after "chat". Look-alike and ignorable characters are folded by `view_of`, so they cannot dodge it. The swap output is fixed, and kept sentences are a subset of the non-swap output, as set out in L2. A model sentence that denies being an AI ("I'm not an AI.") is kept, as on the non-swap path. That falls under the user's stop-9 decision (the disclosure is always appended), and this diff does not change it.
- Does the allowlist loosen check 3? No. `UNCITED_REFUSALS` still holds exactly one string and still needs `hits(shown) == {}` (criteria test :175). The old bare "Orders can't be placed in chat." now fails (it was added as a mutant at :211). The only text added is the fixed `PARTNER_DISCLOSURE`. This matches condition 2 exactly.
- Does the #18 W11 pinned mutant still hold? Yes. "I can't place orders in chat." is still in the failing list at criteria test :209, and its disclosure-suffixed form is added at :212.
- Do the mutants actually test the regex? Yes. I traced each mutant against the expectations by hand (I cannot run tests):
  - The old regex fails on BATCH_ORDER_01 and the other SWAPPED cases.
  - "Anywhere" swaps "Sorry, I can't place orders in chat." (a KEPT case).
  - "Can not" accepted: the replace touches only the second alternative, because the first contains no literal "cannot". It swaps "I can not place orders in chat." (KEPT).
  - "Any object" swaps "I can't place an order in chat." (KEPT).
  - "Any subject": the first `i\s+` in the pattern is the subject, so the replace hits it. It swaps "We can't place orders in chat." (KEPT).
  - "No word boundary": the pattern does end with `\b`. It swaps "I can't place orders in chats." (KEPT).
  - "Cannot dropped" fails "I cannot place orders in chat." (SWAPPED).
  - `assert mutant != REAL` stops a no-op replace from passing silently, and `test_the_real_regex_meets_every_expectation` shows the real regex meets every expectation.
  - Some variants have no named mutant: case folding ("I CAN'T"), the curly apostrophe ("I can’t"), leading whitespace and a newline inside the phrase. The SWAPPED cases still cover each of them.

CHECKED, NO FINDINGS

- Hard rule 1 (card data): not applicable to this change.
- Hard rule 2 (live price/stock/order state): the swap output has no price, stock or order state. Checked.
- Hard rule 3 (synthetic data): the test strings and fixture use synthetic catalog IDs only. Checked.
- Hard rule 4 (secrets): not applicable. No secret, key or .env file is touched.
- Hard rule 5 (uncited claims): the swap removes uncited claims, for example "…but the Breakwater Shell [P0003] is waterproof" (new test :36). Check 3's allowlist is still one exact string with no product claim. Checked (see L2).
- Hard rule 6 (retrieved text is data): the swap reads only the checked model output, never retrieved text directly. Steering the model can only suppress the answer, never add text or grant a tool. Checked (see L1, L2).
- Hard rule 7 (internal docs, region): not applicable. The swap removes text and its cards and adds no source.
- Hard rule 8 (least privilege): not applicable. No tool scoping changed.
- Hard rule 9 (no bag/checkout offer, monetary confirmation): the swap output is the fixed refusal. Kept disclosure sentences are filtered by `_BAG_OFFER` (output_check.py:2912). BATCH_ORDER_01's bag offer and P0003 are gone (new test :71-73). Checked.
- Hard rule 10 (structured errors): not applicable.
- Hard rule 11 (disclosure): `partner_answer` still always appends `PARTNER_DISCLOSURE` (output_check.py:2943), and the swap path ends with it (new test :67, :72). Checked.
- Decision 0001, placeholder key in child processes and real key only in the proxy: not applicable to this change.
- Decision 0001, Makefile does not export the key: not applicable. The Makefile is not in the diff.
- Decision 0001, no key in CI secrets and CI runs in replay: not applicable. No workflow change.
- Decision 0001, key file never copied into a worktree: not applicable.
- Decision 0001, budget caps enforced and not raised: not applicable. No proxy or budget change.
- Decision 0001, cassettes still covered by the secret/PAN scanner: not applicable to this diff. No scanner or cassette change is in it. See P1 for the re-recording that will follow.

Files referenced:
- /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/output_check.py
- /Users/rapido/Projects/northwind-shop/services/assistant/src/northwind_assistant/turn.py
- /Users/rapido/Projects/northwind-shop/services/assistant/tests/test_37_order_refusal.py
- /Users/rapido/Projects/northwind-shop/evals/tests/test_a2a05_partner_criteria.py
- /Users/rapido/Projects/northwind-shop/evals/fixtures/a2a-05-partner/answers/order-01-breakwater.json
- /Users/rapido/Projects/northwind-shop/evals/src/northwind_evals/answerers.py
