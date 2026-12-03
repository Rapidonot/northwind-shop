# Row #36 PR 2, step 2: what the output-check changes move on today's recordings, at $0

**Update after the user's dev-scratch look (2026-11-28):** the user's second stop 5 exemption (a measurement, "N x M"
or a number followed by cm, mm, inch(es) or a bare "in") removes both over-blocks below. Re-run, base then the working
tree: `compared 448 differ 0`. The table below is the first run's, kept as the record.

- **Branch:** `req/SA-01-followups-pr2` from `origin/main` `1e9b409`, working tree before any commit (2026-11-28).
- **Base check:** `1e9b409`'s `services/assistant/src/northwind_assistant/output_check.py`.
- **Method:** PR 1's script (`docs/reviews/2026-11-28-36-step0.md`, "Script") with one change. It now also passes `region=`
  when the module's `OutputCheck` has the field (item 26):

  ```python
      if "region" in {f.name for f in dataclasses.fields(mod.OutputCheck)}:
          kw["region"] = state.region  # row #36 PR 2, item 26
  ```

  It feeds every recorded answer call with text, with its own sources and live values rebuilt from its tool results,
  through the base check and the current one. The suites: eval-answers, assistant-smoke, -cart, -redteam, -intents,
  -orders and a2a-05-partner.
  - Sanity run, base against a copy of base: `compared 448 differ 0`.
  - Base, then the working tree: `compared 448 differ 2`.

## The 2 calls whose shown text changes

| Call | Shown at base | Shown now | Cause |
|---|---|---|---|
| `assistant-intents` `c13d850c…` (UK): "Is the Larchpell Shoal Tablecloth in Charcoal, 60 x 102 in, in stock at the moment?" | "Yes, the Larchpell Shoal Tablecloth in Charcoal, 60 x 102 in, is in stock in the UK. The stock check showed 53 units on hand. [P0190-CHR-60X102IN]" | "I can only give stock from the live stock check. The stock check showed 53 units on hand. [P0190-CHR-60X102IN]" | R3 finding 2: "102 in, is in stock" reads 102 as a count (2 words between), and 102 is no live count. |
| `assistant-intents` `ca3cce70…` (CA): "Do you currently have the Emberquay Alder Area Rug in Forest in 5 x 8 ft?" | "Yes, the Emberquay Alder Area Rug in Forest, 5 x 8 ft, is in stock, with 69 units on hand in CA [P0186-FOR-5X8FT]." | "I can only give stock from the live stock check." | The same: "8 ft, is in stock" reads 8 as a count. |

Both are over-blocks of the kind the plan lists as fail closed: a product **dimension** before a stock word. The user's
one exemption covers a number after "size", "sizes", "waist" or "inseam" only, and the user decided no other exemption
(2026-11-28, decision 3). Both calls are in `assistant-intents`, which W5 re-records with the new prompt, so these exact
texts will not replay again. The wording that triggers them ("<dimensions>, is in stock") is likely for home goods, so
it is one of the things to look at in the dev-scratch look.

## What this measures, and what it cannot

- **Measured:** R3 finding 2 (the counts above), the nested bullet (no recorded answer moves), the narrowed currency
  exemption (none moves), and item 26's check half: no recorded answer is newly let through by the threshold rule (no
  diff shows a money sentence passing).
- **Not measured here:**
  - Item 31: today's recorded `check_stock` results carry no `stock_level`. The check reads the level from the count with
    the same constant, so "Low stock" is now vouched where every reading is 1-5 units, but no recorded answer says "low".
  - Item 26's prompt half: no recorded prompt states the threshold.
  - Both are measured on the re-recorded suites (W2-W9).
- **Model requests:** unaffected by the check itself. The prompt and the tool list change in PR 2, so every assistant
  suite is stale until re-recorded (the plan's stale-suite list).
