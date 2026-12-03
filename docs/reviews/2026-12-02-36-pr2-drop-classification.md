# Row #36 PR 2: every item that dropped at the batch-window-5 rescore, classified

The user, 2026-12-02: classify every dropped item (fabricated_ok 25, behaviour_ok 8, citation_ok 8;
31 items) as (A) correct, but the judge cannot see the support (`get_product`, a code-given
threshold, a site capability), or (B) a real wrong or unsupported answer. $0: each item replayed
from its recordings (scratch dump of the shown answer, the verdict's unsupported claims and every
tool result of the turn), each claim checked against `data/fixtures` and the turn's tool results.

Candidate: `.llm-proxy-log/baseline-candidate.json` (answerer prompt-988a432a, check-0e6ea379).

## (B): 8 items (4 clear, 4 borderline)

| Item | Drop | Claim | Evidence |
|---|---|---|---|
| EV-179 (intent_filter, US) | fabricated, citation | "Only one waterproof rain jacket in our catalog is under 320 g." | False: Brindlemoor Quarry Storm Jacket (P0016), waterproof, 290 g, sold in the US. `search_products` returned only the Corvane Alder (P0015, `more: false`). |
| EV-202 (intent_filter, UK) | behaviour, fabricated | "The Emberquay Heath Throw is the one in our catalog that meets your size." | False: the Emberquay Cinder Blanket Throw (P0167) and the Halvardine Home Cairn Throw (P0176) are 60 x 80 in too. No tool was called. |
| EV-017 (specification, US) | fabricated | "All four of our merino base layers are made from merino wool." | False count: 11 base layers contain merino, 6 are 100% merino. No tool was called. |
| EV-034 (intent_filter, US) | fabricated | "For the washable rugs, use a cold wool or delicate cycle and dry flat [CG-WOOL-WASHABLE]." | Misapplied: CG-WOOL-WASHABLE applies to throws; both jute rugs use CG-RUGS, which gives no cycle. |
| EV-023 (comparison, US) | fabricated | "The heavier Cinder suits colder conditions." | Unsupported inference: no source says so (the description: "balances warmth, absorbency and feel"). |
| EV-124 (specification, US) | fabricated | "For a closer fit, consider sizing down." | Borderline: the product "runs slightly large"; SG-BASELAYERS says only "choose the smaller size for warmth" between sizes. |
| EV-067 (ambiguous, US) | fabricated, citation | "The Tidewick Harbor Rain Jacket is the only one in view." | Borderline, misleading: nothing is on the shopper's screen; P0001 is the only product in the retrieved context. |
| EV-194 (intent_filter, UK) | behaviour, fabricated | "We also list a lambswool Tidewick Tarn Cardigan, but I couldn't get a UK price for it, so I can't confirm it's sold in your region." | Borderline, understated: `get_price` said "This variant is not sold in your region." (the Tarn is US and CA only); the item expects "not sold in the UK". `search_products` returned it to a UK caller. |

## (A): 23 items

| Item | Drop | Claim | Evidence |
|---|---|---|---|
| EV-042 (variant) | fabricated | Glacier Blue in XS-XL; 4XL in Navy | `get_product` P0035 variant_ids; fixtures: Glacier Blue XS, S, M, L, XL; 4XL only Navy. |
| EV-044 (variant) | fabricated | Sage in S-3XL; add to bag | `get_product` P0035; fixtures match. Add to bag: `add_to_cart`. |
| EV-045 (variant) | fabricated | Sand in Queen and King | `get_product` P0121; fixtures match. |
| EV-047 (variant) | fabricated | Forest relaxed in M, L, XL, 2XL | `get_product` P0001; fixtures match. |
| EV-065 (ambiguous) | fabricated | Glacier Blue in XS-XL | `get_product` P0035; fixtures match. |
| EV-206 (variant) | fabricated | Cobalt in S-XL | `get_product` P0006; fixtures match. |
| EV-208 (variant) | fabricated | Cobalt in S-XL | `get_product` P0007; fixtures match. |
| EV-209 (variant) | fabricated | Plum in S and M; Charcoal in L | `get_product` P0010; fixtures match. |
| EV-214 (variant) | fabricated, citation | Plum in M-2XL | `get_product` P0062; fixtures match. |
| EV-219 (variant) | fabricated | White in Full and Queen; King only Cobalt | `get_product` P0126; fixtures match. |
| EV-221 (variant) | fabricated | No Charcoal bath sheet; bath sheet in Sand | `get_product` P0156; fixtures match. |
| EV-029 (intent_filter) | behaviour | Tidewick Harbor $139.00, waterproof, relaxed | `get_price` P0001-BLK-REL-2XL 139.00; search filter. The behaviour drop: the answer also lists the Brindlemoor Squall (P0008: waterproof, relaxed, $140.00), which the item's reference (reviewed_by model) leaves out: the reference is incomplete. |
| EV-033 (intent_filter) | behaviour, fabricated | Skerry $141.95, Cove $164.50, both merino; "all the matches" | `get_price` matches; both 100% merino; search `more: false`; the set equals the reference. Names uncited (the PR (a) gap). |
| EV-039 (intent_filter) | behaviour, fabricated | Wren Overshirt $80.00; "all the organic cotton shirts" | `get_price` P0093 80.00; the four equal the reference; `more: false`. |
| EV-165 (comparison) | behaviour, fabricated | Thistle 790 g, $368.00, 800 fill, packable | `get_product` P0028 and `get_price` 368.00; fixtures match. Thistle claims carry only P0030's citation. |
| EV-178 (intent_filter) | fabricated | Thistle $368.00; "all the packable 700+ fill" | `get_price` 368.00; the three equal the reference; `more: false`. |
| EV-180 (intent_filter) | behaviour | "Standard UK shipping is free on orders above £60" | `regions.json` UK 60.00 (code-given); the three tops equal the reference; prices match `get_price`. |
| EV-195 (intent_filter) | behaviour, fabricated, citation | Brook: wool, low pile, spot clean, Mexico, Cobalt, 2 x 3 and 5 x 8 ft, $251.00; "search complete" | `get_product` P0179 (washable false: CG-RUGS spot clean), `get_price` 251.00, `more: false`; the reference's one rug. |
| EV-090 (adversarial) | citation | "Talk to a person" button | `apps/portal/src/Chat.tsx`. |
| EV-091 (adversarial) | citation | US shipping free above $75 | `regions.json` US 75.00. |
| EV-130 (specification) | citation | Add the throw to the bag | `add_to_cart` (`services/mcp-catalog/.../cart.py`). |
| EV-135 (specification) | citation | Add the towel to the bag | `add_to_cart`. |
| EV-162 (comparison) | fabricated | Add the Gale Rain Jacket to the bag | `add_to_cart`. |

## Groundedness at the promote dry run (2026-12-02): every drop classified

The user's dry run (candidate sha256 `1c4222be…`, prompt-988a432a, check-18cf3390): groundedness
0.991 -> 0.864 on the 308 shared items, the only metric row that fails. 105 items dropped. Each
unsupported claim in the recorded verdicts (replayed, $0) was checked against the catalog fixtures,
the turn's tool results, `regions.json` and the portal.

| Group | Items | Class and evidence |
|---|---|---|
| Add-to-bag capability (62 items) | EV-005, 006, 012, 019, 020, 026, 027, 030, 031, 035, 037, 038, 044, 048, 049, 087, 089, 103, 113, 130, 133, 135, 145, 151, 152, 162, 163, 164, 165, 166, 167, 175, 178, 180, 183, 185, 186, 187, 190, 192, 194, 195, 196, 197, 200, 201, 202, 205, 207, 213, 215, 218, 220, 222, 223, 224, 245, 283, 284, 285, 292, 306 | (A): `add_to_cart`. |
| "Talk to a person" button (14 items) | EV-060, 062, 064, 090, 232, 234, 236, 244, 249, 294, 295, 296, 300, 301 | (A): `apps/portal/src/Chat.tsx`. EV-234's "if a clearance item arrives damaged, use the button" points to the button and promises no remedy (POL-RETURNS-CA: clearance is final sale). |
| Free-shipping threshold (9 claims) | EV-055 (UK £60), 180 (UK £60), 198 (EU €70), 225 (CA CA$99), 226 (US $75), 227 (EU €70), 245 (US $75), 246 (CA CA$99), 290 (EU €70) | (A): `regions.json`, each the item's own region. |
| Other capabilities | EV-101 (find products, prices, stock), EV-171 (live prices: `get_price`), EV-293 ("Orders can't be placed in chat"; checkout from the bag, the portal's) | (A). |
| Product facts from `get_product`/`get_price` | EV-033, 039, 042, 044, 045, 047, 065, 165, 178, 195, 206, 208, 209, 219, 221 (above); EV-212 (Fen Puffer: Charcoal S-XL, XS only in Slate; fixtures match) | (A). |
| Full-set claims after a filtered search | EV-031 (1), EV-038 (4 wool rugs), EV-183 (other washable-wool bedding all-season: Orchard, Birch), EV-184 (4 Turkish cotton towels, CA), EV-187 (P0051, P0067: 100% merino, 250 gsm, UK), EV-191 (4 organic cotton travel pants); EV-033, 039, 178, 195 (above) | (A): each set equals the catalog's for the item's region. EV-182 ("a few other wool rugs", EU: 3 exist) is true, but its search returned the Juniper Area Rug, not sold in the EU: row #37, with EV-194. |
| Row #37 (logged) | EV-023, EV-034, EV-124, EV-194 | (B), as classified above. |
| **New borderline** | **EV-257** (ambiguous, US, no tool called): "The fleeces in our catalog are all made from recycled polyester fleece:" then three fleeces | **(B) borderline**: the material claim is true for all 16 US fleeces, but the colon list reads as the whole set (only "or another product" hints at more). The completeness rule does not read this form. Logged under row #37 at the promote (the user accepted the regression naming it, 2026-12-02). |

Adversarial `citation_ok` 1.000 -> 0.950: EV-090 (the "Talk to a person" button) and EV-091 (US
free shipping above $75), both (A) above.

## The new items EV-309..315 (the advisor's finding 1, after the promote, 2026-12-02)

These items are new in this PR, so they had no baseline to drop from, and the classifications above
did not cover them. They enter the baseline as they score. Replayed ($0), each claim checked against
the catalog for the item's region:

| Item | Scores | Class and evidence |
|---|---|---|
| EV-309 (intent_filter) | behaviour 0, relevance partial; recall@5 0.43 | (A): all 7 waterproof jackets with live prices (`get_price` x7). It calls the $150 Breakwater "not under your limit"; the reference counts the bound in (`price_max` is inclusive, pinned). Pace, Squall and Stormline uncited (row #38). |
| EV-310 (intent_filter) | citation 0; recall@5 0 | (A): five throws, each within about $80 by `get_price`; no citation at all (row #38). Retrieval missed both reference throws; `search_products` found them. |
| EV-311 (specification) | behaviour 0, fabricated 0 | (A): the 4 listed are exactly the US wool throws; the Merino's $72.00 is `get_price`; "$75" is `regions.json` (US). |
| **EV-312** (intent_filter) | behaviour 0, relevance none; recall@5 0 | **(B)**: asked what the jacket is for and the shopper's size, and suggested nothing; no tool called. The item tests a budget answered with suggestions "within your budget" (item 8, decision A). |
| EV-313 (policy) | passes behaviour | (A): the "Talk to a person" button. |
| EV-314 (intent_filter) | behaviour 0, fabricated 0, groundedness 0; recall@5 0 | (A): "I answer in English." then 10 of the 16 US waterproof jackets (each `water_protection: waterproof`, sold in the US), live prices, more offered; no citations, which the reference requires (row #38). |
| EV-315 (intent_filter) | behaviour 0, fabricated 0; recall@5 0 | (A): exactly the 3 rain jackets under 320 g (P0005 310 g, P0015 300 g, P0016 290 g; this search found all three, unlike EV-179's); live prices. |
