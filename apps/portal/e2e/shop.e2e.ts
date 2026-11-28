// SA-01 PR 1: scripted journeys over every shop page, on the real gateway and mcp-catalog. No page
// calls the model. Each journey ends with the AI disclosure on screen (journey.ts).
import { expect, test } from "./journey";

// SA-01 PR 2 (look round 1): catalog order, the order each department first appears.
const DEPARTMENTS = ["Jackets", "Fleece", "Base Layers", "Pants", "Shirts", "Knitwear", "Bedding", "Bath", "Living", "Dining"];
const BANNER = "Demo store. AI assistant. No real orders, payments or deliveries.";
// SA-01 PR 2: a tile shows one live price or a low–high range, in the region's currency.
const PRICE = /(\$|CA\$|£|€)\d+\.\d{2}/;
// SA-01 PR 2 (home-tabs.png): All first, then every department, each with its count.
const TABS = [/^All \d+$/, ...DEPARTMENTS.map((name) => new RegExp(`^${name} \\d+$`))];

test.describe("[SA-01] shop pages", () => {
  test("home → department → product → bag, with live prices and no errors", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });

    await page.goto("/");
    await expect(page.getByText(BANNER)).toBeVisible();
    const nav = page.getByRole("navigation", { name: "Departments" });
    await expect(nav.getByRole("link")).toHaveText(TABS);
    await expect(page.getByRole("region", { name: "Featured" })).toBeVisible();
    await expect(page.getByRole("list", { name: "Featured products" }).getByRole("listitem")).toHaveCount(3);

    await nav.getByRole("link", { name: "Jackets" }).click();
    await expect(page).toHaveURL(/#\/d\/Jackets$/);
    await expect(nav.getByRole("link", { name: "Jackets" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Jackets");
    await expect(page.getByText("33 items")).toBeVisible();
    const tiles = page.getByRole("list", { name: "Products" }).getByRole("listitem");
    // SA-01 PR 2: one page of 24 is read and priced; Show more reads the rest.
    await expect(tiles).toHaveCount(24);
    await page.getByRole("button", { name: "Show more" }).click();
    await expect(tiles).toHaveCount(33);
    await expect(tiles.first()).toContainText(PRICE);

    await tiles.first().getByRole("link").click();
    await expect(page).toHaveURL(/#\/p\/P\d{4}$/);
    await expect(page.getByRole("article", { name: "Product" })).toBeVisible();
    await expect(page.getByTestId("price")).toHaveText(/^(\$|CA\$|£|€)\d+\.\d{2}$|^Not sold in your region$/);
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();
    await expect(page.getByRole("button", { name: "ADD TO BAG" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Specifications" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Customer reviews" })).toBeVisible();

    await page.getByRole("link", { name: /^Bag/ }).click();
    await expect(page.getByRole("region", { name: "Bag" })).toBeVisible();
    await expect(page.getByText("Your bag is empty.")).toBeVisible();

    await page.getByRole("link", { name: "Orders" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Orders");
    await page.goto("/#/checkout");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Checkout");
    await expect(page.getByRole("textbox", { name: /card/i })).toHaveCount(0);

    expect(errors).toEqual([]);
  });

  test("search results list matching products with prices", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("searchbox", { name: "Search products" }).fill("rain jacket");
    await page.getByRole("searchbox", { name: "Search products" }).press("Enter");
    await expect(page).toHaveURL(/#\/search\?q=rain\+jacket$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Results for “rain jacket”");
    const tiles = page.getByRole("list", { name: "Products" }).getByRole("listitem");
    await expect(tiles.first()).toBeVisible();
    for (const text of await tiles.allInnerTexts()) expect(text).toMatch(new RegExp(`${PRICE.source}|Not sold in your region`));
  });

  test("photos come first, uncropped in 1:1 boxes, with the full name as alt text", async ({ page }) => {
    await page.goto("/#/d/Jackets");
    const tiles = page.getByRole("list", { name: "Products" }).getByRole("listitem");
    await expect(tiles).toHaveCount(24); // the first page; photos first across pages (gateway tests)
    const withPhoto = await tiles.evaluateAll((items) => items.map((item) => item.querySelector("img") !== null));
    const firstPlain = withPhoto.indexOf(false);
    if (firstPlain !== -1) expect(withPhoto.slice(firstPlain)).not.toContain(true);
    const boxes = page.getByTestId("image-box");
    for (const box of (await boxes.all()).slice(0, 4)) {
      const size = await box.boundingBox();
      expect(size && Math.abs(size.width - size.height) <= 1).toBe(true);
    }
    const img = page.locator(".image-box img").first();
    if ((await img.count()) > 0) {
      await expect(img).toHaveCSS("object-fit", "contain");
      expect(await img.getAttribute("alt")).toMatch(/^\S+ /);
    }
  });

  test("an unknown product and an unknown page say so plainly", async ({ page }) => {
    await page.goto("/#/p/P9999");
    // Scoped to the page content: the footer's gateway health line is a status too.
    await expect(page.getByRole("main").getByRole("status")).toHaveText("We couldn't find that page.");
    await page.goto("/#/nowhere");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("We couldn't find that page.");
  });
});

test.describe("[SA-01] the tab bar at 1440px with the panel open", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  // Look round 2: all 11 tabs fit beside the open panel, so the bar has nothing to scroll.
  test("every tab fits beside the open panel, with no scroll buttons", async ({ page }) => {
    await page.goto("/#/d/Dining");
    await expect(page.getByRole("complementary", { name: "Ask Northwind" })).toBeVisible();
    const nav = page.getByRole("navigation", { name: "Departments" });
    await expect(nav.getByRole("link")).toHaveCount(11);
    const fits = await nav.locator(".tab-scroller").evaluate((el) => el.scrollWidth <= el.clientWidth);
    expect(fits).toBe(true);
    await expect(nav.getByRole("button")).toHaveCount(0);
    await expect(nav.getByRole("link", { name: /^Dining/ })).toBeInViewport();
  });
});

test.describe("[SA-01] chat on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("ASK NORTHWIND opens the chat full screen, with the disclosure", async ({ page }) => {
    await page.goto("/#/d/Bath");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Bath");
    const button = page.getByRole("button", { name: "ASK NORTHWIND" });
    await expect(button).toBeVisible();
    await expect(page.getByRole("complementary", { name: "Ask Northwind" })).toBeHidden();
    await button.click();
    const dock = page.getByRole("complementary", { name: "Ask Northwind" });
    await expect(dock).toBeVisible();
    await expect(dock.getByLabel("Your question")).toBeVisible();
  });
});

// Row #36 PR 1 (items 18, 19 and 21) on the real gateway and catalog. P0035's first colour is
// Glacier Blue (XS to XL); Navy and Sage add the larger sizes.
test.describe("[SA-01] row 36: sizes, colours and an empty search", () => {
  test("sizes run XS to 4XL, the page opens on M, and a colour change keeps the size", async ({ page }) => {
    await page.goto("/#/p/P0035");
    const size = page.getByRole("group", { name: "Size" });
    const colour = page.getByRole("group", { name: "Colour" });
    await expect(size.getByRole("button")).toHaveText(["XS", "S", "M", "L", "XL"]);
    await expect(size.getByRole("button", { name: "M", exact: true })).toHaveAttribute("aria-pressed", "true");
    await size.getByRole("button", { name: "L", exact: true }).click();
    await colour.getByRole("button", { name: "Navy", exact: true }).click();
    await expect(size.getByRole("button")).toHaveText(["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL"]);
    await expect(size.getByRole("button", { name: "L", exact: true })).toHaveAttribute("aria-pressed", "true");
    await size.getByRole("button", { name: "4XL", exact: true }).click();
    await colour.getByRole("button", { name: "Glacier Blue", exact: true }).click();
    // No 4XL in Glacier Blue: the first size in size order, never a silent jump elsewhere.
    await expect(size.getByRole("button", { name: "XS", exact: true })).toHaveAttribute("aria-pressed", "true");
  });

  test("an empty search goes nowhere, and an empty query lists every product", async ({ page }) => {
    await page.goto("/#/d/Jackets");
    const box = page.getByRole("searchbox", { name: "Search products" });
    await box.fill("   ");
    await box.press("Enter");
    await expect(page).toHaveURL(/#\/d\/Jackets$/);
    await page.goto("/#/search?q=");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("All products");
    await expect(page.getByText(/No products match/)).toHaveCount(0);
    await expect(page.getByText(/^\d+ items$/)).toBeVisible();
  });
});
