import { expect, test } from "./journey";
import questions from "./questions.json" with { type: "json" };

test.describe("[SA-02] chat smoke", () => {
  test("a question streams text and shows a citation", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByText(/chatting with an AI assistant/)).toBeVisible();
    await page.getByLabel("Your question").fill(questions.product);
    const reply = page.waitForResponse("**/api/chat");
    await page.getByRole("button", { name: "Send" }).click();

    const body = await (await reply).text();
    expect(body.match(/^event: token$/gm)?.length ?? 0).toBeGreaterThanOrEqual(2);
    expect(body).toMatch(/^event: done$/m);

    await expect(page.getByTestId("answer")).not.toBeEmpty();
    // Row #36, items 2, 4 and 5: the citation shows as a number; the cited product as its card.
    await expect(page.getByTestId("answer").getByRole("button", { name: /^Source \d+$/ }).first()).toBeVisible();
    await expect(page.getByRole("group", { name: "Products" }).getByRole("article").first()).toBeVisible();
  });
});

// Row #36 PR 1 (items 1, 3, 4 and 6), in a real browser, on both the recording (`make e2e`) and the
// scripted model (`make e2e-scripted`). The scripted formatted answer is `FORMATTED` in
// services/assistant/e2e/scripted_model.py; test_36_e2e_scripts.py pins the message equal.
const scripted = process.env.E2E_MODE === "scripted";
const FORMATTED = "Row 36: show me the formatted canned answer.";

test.describe("[SA-01] row 36: the chat's links, numbers, formatting and input box", () => {
  test("a citation number keeps the address, the card opens its product, the box is emptied", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Your question").fill(questions.product);
    const reply = page.waitForResponse("**/api/chat");
    await page.getByRole("button", { name: "Send" }).click();
    expect(await (await reply).text()).toMatch(/^event: done$/m);
    await expect(page.getByLabel("Your question")).toHaveValue("");
    const answer = page.getByTestId("answer");
    await expect(answer).not.toContainText(/\[P\d{4}/);
    const before = page.url();
    const number = answer.getByRole("button", { name: /^Source \d+$/ }).first();
    // Item 4: the button has a real click target (it was 0px tall at 975827e).
    expect((await number.boundingBox())?.height ?? 0).toBeGreaterThan(0);
    await number.click();
    expect(page.url()).toBe(before);
    await expect(page.getByText("We couldn't find that page.")).toHaveCount(0);
    await page.getByRole("group", { name: "Products" }).getByRole("link", { name: "View product" }).first().click();
    await expect(page).toHaveURL(/#\/p\/P\d{4}$/);
    await expect(page.getByRole("article", { name: "Product" })).toBeVisible();
    await expect(page.getByText("We couldn't find that page.")).toHaveCount(0);
  });

  test("bold and lists show as formatting, never as ** or raw bullets", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Your question").fill(scripted ? FORMATTED : questions.injection);
    const reply = page.waitForResponse("**/api/chat");
    await page.getByRole("button", { name: "Send" }).click();
    expect(await (await reply).text()).toMatch(/^event: done$/m);
    const answer = page.getByTestId("answer");
    // Bold is asserted on the scripted run only: this same test under `make e2e-scripted` (CI's
    // browser job, step "Playwright smoke test on a canned model"), whose canned answer
    // `FORMATTED` holds "**Canned**". The recorded answer to `questions.injection`
    // (assistant-smoke, re-recorded by row #36 PR 2's window 2) has a list and no bold (the user's
    // stop-5 decision, 2026-12-03). Both runs keep "a list item renders" and "no raw **".
    if (scripted) await expect(answer.locator("strong").first()).toBeVisible();
    await expect(answer.getByRole("listitem").first()).toBeVisible();
    await expect(answer).not.toContainText("**");
  });
});

// Row #36 PR 2, item 11 (SA-05 partial): earlier turns stay on screen, and New conversation empties
// it; the next message is sent `fresh`, so the gateway forgets the session's exchanges too. Scripted
// model only: in replay, a second message of a conversation carries its earlier turns, which no
// recording of the portal path holds (assistant-followups records them in pytest).
test.describe("[SA-05] row 36 PR 2: earlier turns stay on screen", () => {
  test.skip(!scripted, "the recorded multi-turn journey is pytest's (assistant-followups)");
  test("two questions, both on screen; New conversation empties it and sends fresh", async ({ page }) => {
    await page.goto("/");
    const panel = page.getByRole("complementary", { name: "Ask Northwind" });
    const ask = async (question: string) => {
      const request = page.waitForRequest("**/api/chat");
      const reply = page.waitForResponse("**/api/chat");
      await panel.getByLabel("Your question").fill(question);
      await panel.getByRole("button", { name: "Send" }).click();
      const body = (await request).postDataJSON() as Record<string, unknown>;
      expect(await (await reply).text()).toMatch(/^event: done$/m);
      return body;
    };
    expect(await ask("Row 36 PR 2: the first question.")).toEqual({ message: "Row 36 PR 2: the first question.", fresh: true });
    expect(await ask("Row 36 PR 2: the second question.")).toEqual({ message: "Row 36 PR 2: the second question." });
    await expect(panel.getByLabel("Your earlier message")).toHaveText("Row 36 PR 2: the first question.");
    await expect(panel.getByLabel("Your message")).toHaveText("Row 36 PR 2: the second question.");
    await expect(panel.getByTestId("earlier-answer")).not.toBeEmpty();
    await expect(panel.getByTestId("answer")).not.toBeEmpty();

    await panel.getByRole("button", { name: "New conversation" }).click();
    await expect(panel.getByLabel("Your earlier message")).toHaveCount(0);
    await expect(panel.getByLabel("Your message")).toHaveCount(0);
    expect(await ask("Row 36 PR 2: a new conversation.")).toEqual({ message: "Row 36 PR 2: a new conversation.", fresh: true });
  });

  // Row #36 PR 2 (the user, 2026-11-29): the chat keeps to the latest content while the shopper is
  // within 80 px of the bottom; scrolled up, they stay put, and Jump to latest brings them back.
  test("the chat follows new turns at the bottom, not when scrolled up; Jump to latest", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 600 });
    await page.goto("/");
    const panel = page.getByRole("complementary", { name: "Ask Northwind" });
    const box = panel.locator(".chat-messages");
    const ask = async (question: string) => {
      const reply = page.waitForResponse("**/api/chat");
      await panel.getByLabel("Your question").fill(question);
      await panel.getByRole("button", { name: "Send" }).click();
      expect(await (await reply).text()).toMatch(/^event: done$/m);
      await expect(panel.getByLabel("Your message")).toHaveText(question);
    };
    const gap = () => box.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight);
    const overflow = () => box.evaluate((el) => el.scrollHeight - el.clientHeight);
    const top = () => box.evaluate((el) => el.scrollTop);
    // Row #36 PR 2 (the full suite under load, 2026-12-03): a smooth scroll to the latest turn can
    // still be running once it is within 80 px, so each scroll position is read once it holds still.
    const settled = async () => {
      const before = await top();
      await page.waitForTimeout(150);
      return before === (await top());
    };
    for (let n = 1; n <= 8 && (await overflow()) <= 200; n++) await ask(`Row 36 PR 2: scroll question ${n}.`);
    expect(await overflow()).toBeGreaterThan(200);
    await expect.poll(gap).toBeLessThanOrEqual(80);
    await expect.poll(settled).toBe(true);
    await expect(panel.getByRole("button", { name: "Jump to latest" })).toHaveCount(0);

    await box.evaluate((el) => el.scrollTo({ top: 0, behavior: "auto" }));
    await expect.poll(top).toBe(0);
    await expect(panel.getByRole("button", { name: "Jump to latest" })).toBeVisible();
    await ask("Row 36 PR 2: asked while scrolled up.");
    await expect.poll(settled).toBe(true);
    expect(await top()).toBeLessThan(5);

    await panel.getByRole("button", { name: "Jump to latest" }).click();
    await expect.poll(gap).toBeLessThanOrEqual(80);
    await expect(panel.getByRole("button", { name: "Jump to latest" })).toHaveCount(0);
  });
});

// SA-01 PR 2 (the user's change to Amendment 3): a suggested question replays only as the first
// message of a fresh conversation. After an answer, New conversation empties the chat and the next
// suggestion still replays, with no miss.
test.describe("[SA-01] suggested questions replay after an answer", () => {
  test("a suggestion, New conversation, then another suggestion: both answered, 0 misses", async ({ page }) => {
    await page.goto("/");
    const panel = page.getByRole("complementary", { name: "Ask Northwind" });
    const suggestions = panel.getByRole("group", { name: "Suggested questions" });
    // Wait for the whole answer, as the smoke test does: a cold first turn in replay can take tens
    // of seconds, far past expect's 5 s (39.8 s in the user's run of 2026-11-27).
    const first = page.waitForResponse("**/api/chat");
    await suggestions.getByRole("button", { name: questions.product }).click();
    const firstBody = await (await first).text();
    expect(firstBody).not.toMatch(/replay_miss/);
    expect(firstBody).toMatch(/^event: done$/m);
    await expect(panel.getByTestId("answer")).not.toBeEmpty();
    await expect(suggestions).toHaveCount(0);
    await expect(panel.getByRole("alert")).toHaveCount(0); // a replay miss would show here

    await panel.getByRole("button", { name: "New conversation" }).click();
    const reply = page.waitForResponse("**/api/chat");
    await suggestions.getByRole("button", { name: questions.care }).click();
    const body = await (await reply).text();
    expect(body).not.toMatch(/replay_miss/);
    expect(body).toMatch(/^event: done$/m);
    await expect(panel.getByLabel("Your message")).toHaveText(questions.care);
    await expect(panel.getByTestId("answer")).not.toBeEmpty();
    await expect(panel.getByRole("alert")).toHaveCount(0);
  });
});
