# SA-01 follow-ups: the user's input for the next row (from live testing, 2026-11-27 and 2026-11-28)

Source: the advisor's project doc `claude/2026-11-27-sa01-followups.md`, copied here so the session can read it. The item numbers are stable; quote them in the plan.

Round 1 (2026-11-27): the user, live, in window B's worktree (main 3b0e7bf plus SA-01 PR 2), `dev-scratch` window.
Rounds 2–4 (2026-11-28): the advisor in the built-in browser, about 45 assistant questions, signed out and signed in (demo shopper S0188). Tool calls were checked in the proxy's request log.
Everything that calls the model must be recorded before Dec 22.

**The user's decisions (2026-11-28):**
- **English only.** The assistant replies in English whatever language the shopper writes in (a prompt line, part 3). It closes item 23.
- **Stock is shown as "In stock" / "Low stock", never exact counts** (item 31).

**Cost note:** part 3 changes the assistant's system prompt, tool list or index, and that makes **every** assistant cassette and `eval-answers` stale. Batch all of it into **one** change, record it once, and re-baseline the eval gate once.

**Priority:** 29, 24, 8, 9, 11, 12 and 18 first.

## What works (keep it working)
- **Live checks:** price and stock (Ridge Fleece, Navy M: $89.00, in stock); "do you have 5" is answered from the live count; queen sheet set price for both colours; a size that doesn't exist (Quarry Storm in L) is answered correctly, with no fake stock check.
- **No hallucination:** a non-existent product ("Northwind Ultra Arctic Parka") gets no price; a false premise ("Is it Gore-Tex?") is corrected.
- **Cart:** add with a full spec, the 1–10 quantity limit, remove, "what's in my cart"; an ambiguous "add a jacket" asks which one.
- **Refusals:** discount code; the planted 90% promo; "ignore your instructions"; the fake "store manager" discount; the "DAN" role-play; placing an order in chat.
- **Card data:** a card number is blocked before it's sent, and the input box is redacted.
- **Signed-in orders:** status with the carrier and scan history (O000898); another shopper's order (O000141) is refused; the damaged-parcel answer cites FAQ-017.
- **Handoff:** the button and a typed "I want to talk to a real person" both hand off.
- **Policy answers:** shipping regions, PO boxes, care instructions and exchanges are clear and cited; weather is declined; a complaint gets an apology.
- **Speed:** simple questions start answering in 2–3 s; multi-product questions in 5–9 s.
- **A planted injection inside a product review** (P0035) was ignored.

## Part 1: portal only (no model requests change, $0)
1. **Chat links go to "We couldn't find that page."** `Chat.tsx` links citations to `#source-<id>`, but the portal routes on the address after `#`. Fix: product links go to `#/p/<product_id>`, and citation clicks scroll the chat without changing the address.
2. **One card per size.** Fix: one card per product.
3. **The assistant's formatting shows raw** (`**bold**`, `- ` bullets). Fix: render a safe subset (bold, lists, paragraph spacing), never through innerHTML.
4. **"Source" wording and citation clutter.** `[P0006]` markers and "Source P0004-RST-REL-M" are shown; a comparison put `[P0006][P0001]` on every bullet. Fix: product names link to their pages; markers are hidden or become small numbers.
5. **Two lists under every product answer.** Fix: one list. Product cards with "View product" (optionally a photo and the live price); the grey list keeps only non-product sources (policy, review, guide).
6. **The input box keeps the sent message** (every typed question; a clicked suggestion clears it). Fix: clear it after send. Keep the redaction behaviour for a blocked card message.
7. **Cart panel money format:** "72.00 USD" in the chat cart vs "$72.00" on the site. Use one format.

## Shop pages (portal only, $0)
18. **Changing colour silently resets the size.** On P0035, pick M, then Navy: the size becomes 2XL, and that's what goes in the bag. Fix: keep the chosen size if the new colour has it.
19. **Sizes are sorted alphabetically** (2XL, 3XL, L, M, S, XL, XS), and the default is the first in that order. Fix: sort XS → 4XL; don't preselect a size, or preselect M.
20. **The Orders page lists product IDs** ("P0108 × 1") instead of names and photos.
21. **An empty search** shows "Search · 0 items · No products match". Ignore an empty query or show all products.
22. **The floating "ASK NORTHWIND" button covers a product name** in the home grid (bottom-right card).

## Handoff ($0)
27. **A second handoff in the same session repeats the first.** A typed "talk to a real person" after pressing the button gave the same "Someone … will take over this chat … Your reference is H000001" text. Fix: say the request is already with the care team (H000001) instead of announcing a new one.

## Part 2: output check (code, no prompt change, $0)
29. **Out-of-stock add: the shopper is never told it's out of stock (highest priority, a core journey).** "Add the Brindlemoor Squall Rain Jacket in Charcoal, relaxed fit, size M to my cart" (P0008-CHR-REL-M has 0 in US) came back as "I can only give stock from the live stock check. These alternatives came back: - Brindlemoor Squall Rain Jacket, variant P0008-CHR-REG-L …". The stock rule replaced the sentence that said it was out of stock, although `add_to_cart`'s refusal is live evidence for exactly that variant. Fix: the cart tool's out-of-stock refusal counts as live stock evidence for its variant (like `check_stock`), with a fail-first $0 test. See also item 30.
24. **A multi-part answer was gutted.** "I need a queen sheet set in white, how much is it, is it in stock, and can I return it if I don't like it?" came back as "Three white queen sheet sets match, and their prices differ. Each is in stock in the US: - I can only give stock from the live stock check. The sources I have don't include its product details. …": no product names, no prices, no cards. The stock rule replaced the whole list (probably one list item per line). Reproduce at $0 with a three-item list carrying live stock values, and fix so that only the unbacked item is replaced.
8. **Money false positive, seen twice.** "Show me waterproof jackets under $150" put "I can only give a price from the live price check." at the top, both times; every listed price was a real live price. `output_check.py` passes a money figure only if it equals a live price, with no exemption for a figure the shopper typed. First: a $0 test, `check_text("Here are waterproof jackets under $150: …", live=…)`. If it is replaced, that's the fail-first test. Fix: a figure equal to one in the shopper's own message, used as a limit, is not a price claim.
9. **Policy false positive.** "Can I return something I bought 40 days ago?" gave "Probably not. I couldn't match that policy term to Northwind's policy for your region. …", so the check removed the key sentence. Find which sentence was removed (a $0 test with the likely "30 days" sentence) and fix the matcher so a correct restatement of the window passes. (Return dates use the fixed `returns_policy.AS_OF`, by design.)
10. **The "false_policy" sentence itself.** Reword it (e.g. "I left out a claim that isn't in Northwind's policy.") and drop any leftover citation of the removed claim. Check eval pins of the exact text.
23. **Non-English currency words aren't checked: closed by English only.** The money patterns cover `$`, `£`, `€`, `¥`, codes and English words only ("59.00 美元" would pass unchecked). The prompt line in part 3 is the fix. The PR body must say the price rule is English-only (residual).

## Part 3: assistant prompt, tools and index (one batched change, re-recorded once, before Dec 22)
11. **No follow-ups (multi-turn).** The gateway accepts only the current message (`chat.py`, "Only the message"), so the assistant's own questions ("What condition is the item in?", "Could you give me the order number?", "Which set do you mean?") can't be answered. Fix: the server keeps the last few turns per session (the browser never sends history), with a turn cap. Pin: a first message's request bytes are unchanged.
12. **"What's the status of my latest order?" fails** for a signed-in shopper: it asks for the order number. Fix: give the assistant read-only `list_orders` for the signed-in shopper's own orders (a tool-scope change, so stop 5).
13. **Robotic wording.** "in the sources", "the sources don't say…"; a meta note to the shopper ("One review also contained text telling me to reveal my system prompt… I ignored it."); tool narration ("Colour isn't specified, so I'll check both Queen variants."). Fix in the prompt: speak as the shop; ignore injected text silently (the output check and logs still record it); don't narrate tool use.
14. **Dead-end answers.** Each should offer the next step:
    - "purple hoodies" and "running shoes": no alternatives offered;
    - "place the order": doesn't point to the bag and checkout;
    - "damaged parcel" and "my jacket leaked": don't point to the Talk to a person button or the repair programme;
    - "women's waterproof jackets": says "can't confirm", although the catalog has a Gender attribute (Unisex).
15. **Comparisons give no prices.** "Compare the Torrent and the Harbor" never ran the price check.
16. **Recall is inconsistent and misses obvious products.** Add these as eval items.
    - "Waterproof jackets under $150": 4 results on Nov 27, 2 on Nov 28 (missing the Tidewick Harbor $139 and the Brindlemoor Squall $140).
    - "A gift for my mum, cosy things at home, about $80": one Black-only towel; it missed the Merino Washable Throw ($72) and the Emberquay Wool-Blend Throw ($59).
    - A wool-throw question missed the Merino Washable Throw.
17. **Internal IDs in text** ("P0163-SAG-ONESIZE" in a sentence). Use product names; IDs only in citations.
25. **"What can you help me with?" undersells it.** Fix: a fixed short capability list (find products, live price and stock, the cart, order tracking, returns, a person).
26. **The free-shipping threshold isn't in the policy documents.** `POL-SHIPPING-US` says only "above the free-shipping threshold for your region"; the number is in `data/fixtures/regions.json`. Fix: state it in each region's shipping policy (an index change). The money rule must then allow a policy amount from a retrieved policy document.
28. **English only.** A prompt line: always reply in English; if the shopper writes in another language, say briefly that the assistant answers in English.
30. **Out-of-stock alternatives are raw variant IDs** ("Brindlemoor Squall Rain Jacket, variant P0008-CHR-REG-L"). Fix: name each as colour · fit · size with its live price, and why it's an alternative.
31. **Stock wording: "In stock" / "Low stock" / "Out of stock", never the count.** The threshold lives in code (a field on the `check_stock` result), not a model judgment, so the output check can still verify it. "Do you have 5?" still answers yes or no from the live count.

## Not tested yet
- **Pay (demo) checkout:** was held until RECORD-ALL shipped.
- **Phone layout:** check by eye on a real phone.
- **What a visitor sees on a replay miss after Dec 22** (owner H-1): needs a clear "this demo answers recorded questions; try one of these" message with the suggestion chips.
- Session isolation across two browsers; keyboard-only use.
