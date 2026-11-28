import { readFileSync } from "node:fs";
import { join } from "node:path";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { OrdersPage } from "./checkoutPages";
import { CartPage, ProductPage, SearchPage } from "./pages";
import { fetchProducts, MAX_QUERY_CHARS, type Product, type Tile } from "./shopApi";

// Row #36 PR 1 (docs/reviews/2026-11-28-sa01-followups-input.md): the shop-page items 18–22.
// Failing first on base 60959b7.

function serve(routes: Record<string, (url: string) => Response | Promise<Response>>) {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      urls.push(url);
      const route = routes[url.split("?")[0] ?? url];
      return Promise.resolve(route ? route(url) : new Response("", { status: 503 }));
    }),
  );
  return urls;
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const price = { amount: "89.00", currency: "USD" };
const SIZES = ["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL"];
// As the gateway sends them: variants in variant_id order, so 2XL first; `sizes` in record order.
const FLEECE: Product = {
  product_id: "P0035",
  name: "Ridge Fleece",
  brand: "Northwind Trail",
  department: "Fleece",
  subcategory: "fleece",
  gender: "unisex",
  fits: ["regular"],
  description: "A midweight fleece.",
  attributes: {},
  colours: ["Olive", "Navy"],
  sizes: SIZES,
  region: "US",
  photo: false,
  variants: [
    ...["2XL", "L", "M", "S", "XL"].map((size) => ({ variant_id: `P0035-NAV-REG-${size}`, colour: "Navy", size, fit: "regular", price })),
    ...["2XL", "3XL", "L", "M", "S", "XL", "XS"].map((size) => ({ variant_id: `P0035-OLV-REG-${size}`, colour: "Olive", size, fit: "regular", price })),
  ],
};

function fleece(product: Product = FLEECE) {
  return serve({
    "/api/product": () => Response.json({ product }),
    "/api/reviews": () => Response.json({ product_id: product.product_id, total: 0, reviews: [] }),
  });
}

const pressed = (group: HTMLElement) =>
  within(group)
    .getAllByRole("button")
    .filter((b) => b.getAttribute("aria-pressed") === "true")
    .map((b) => b.textContent);

describe("[SA-01] item 19: sizes in size order, M first", () => {
  it("lists a colour's sizes XS to 4XL", async () => {
    fleece();
    render(<ProductPage id="P0035" />);
    const size = await screen.findByRole("group", { name: "Size" });
    const shown = within(size).getAllByRole("button").map((b) => b.textContent);
    expect(shown).toEqual(["S", "M", "L", "XL", "2XL"]);
  });

  it("opens on M when the colour has it", async () => {
    fleece();
    render(<ProductPage id="P0035" />);
    expect(pressed(await screen.findByRole("group", { name: "Size" }))).toEqual(["M"]);
  });

  it("opens on the first size in size order when there is no M", async () => {
    const noM = { ...FLEECE, variants: FLEECE.variants.filter((v) => v.size !== "M") };
    fleece(noM);
    render(<ProductPage id="P0035" />);
    expect(pressed(await screen.findByRole("group", { name: "Size" }))).toEqual(["S"]);
  });
});

describe("[SA-01] item 18: changing colour keeps the size", () => {
  it("keeps M when the new colour has M", async () => {
    fleece();
    render(<ProductPage id="P0035" />);
    const size = await screen.findByRole("group", { name: "Size" });
    fireEvent.click(within(size).getByRole("button", { name: "L" }));
    fireEvent.click(within(size).getByRole("button", { name: "M" }));
    const colour = screen.getByRole("group", { name: "Colour" });
    fireEvent.click(within(colour).getByRole("button", { name: "Olive" }));
    expect(pressed(screen.getByRole("group", { name: "Size" }))).toEqual(["M"]);
    expect(pressed(screen.getByRole("group", { name: "Colour" }))).toEqual(["Olive"]);
  });

  it("puts the variant with the kept size in the bag", async () => {
    const urls: { url: string; body: string }[] = [];
    fleece();
    const base = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) => {
        if (url.startsWith("/api/cart/items")) {
          urls.push({ url, body: String(init?.body) });
          return Promise.resolve(Response.json({ cart: { region: "US", lines: [], item_count: 1, subtotal: null, currency: null } }));
        }
        return base(url, init);
      }),
    );
    render(<ProductPage id="P0035" />);
    const colour = await screen.findByRole("group", { name: "Colour" });
    fireEvent.click(within(colour).getByRole("button", { name: "Olive" }));
    fireEvent.click(screen.getByRole("button", { name: "ADD TO BAG" }));
    await waitFor(() => expect(urls).toHaveLength(1));
    expect(urls[0]?.body).toContain("P0035-OLV-REG-M");
  });
});

const tile = (id: string, name: string): Tile => ({
  product_id: id,
  name,
  brand: "Larchpell",
  department: "Living",
  from_price: price,
  to_price: price,
  photo: true,
});

const ORDERS = {
  signed_in: true,
  orders: [
    {
      order_id: "O000898",
      placed_on: "2026-11-02",
      status: "delivered",
      status_text: "Delivered",
      lines: [{ product_id: "P0108", variant_id: "P0108-NAT-REG-ONESIZE", quantity: 1 }],
    },
  ],
  total: 1,
};

describe("[SA-01] item 20: the Orders page names what was ordered", () => {
  it("shows each line's name, photo and a link to the product", async () => {
    serve({
      "/api/orders": () => Response.json(ORDERS),
      "/api/products": () => Response.json({ region: "US", total: 1, products: [tile("P0108", "Merino Washable Throw")] }),
    });
    render(<OrdersPage />);
    const lines = await screen.findByRole("list", { name: "Your orders" });
    const link = await within(lines).findByRole("link", { name: /Merino Washable Throw/ });
    expect(link).toHaveAttribute("href", "#/p/P0108");
    expect(within(lines).getByRole("img")).toBeInTheDocument();
    expect(lines).toHaveTextContent("× 1");
  });

  it("never shows a raw product ID, while names load or when they can't be read", async () => {
    let release: (r: Response) => void = () => {};
    serve({
      "/api/orders": () => Response.json(ORDERS),
      "/api/products": () => new Promise<Response>((resolve) => (release = resolve)),
    });
    render(<OrdersPage />);
    const lines = await screen.findByRole("list", { name: "Your orders" });
    expect(lines).not.toHaveTextContent("P0108");
    release(new Response("", { status: 503 }));
    await waitFor(() => expect(within(lines).getByRole("link", { name: /View product/ })).toHaveAttribute("href", "#/p/P0108"));
    expect(lines).not.toHaveTextContent("P0108");
  });
});

describe("[SA-01] item 21: an empty search", () => {
  it("shows every product, not '0 items, no products match'", async () => {
    serve({ "/api/products": () => Response.json({ region: "US", total: 200, products: [tile("P0001", "Tidewick Harbor Rain Jacket")] }) });
    render(<SearchPage q="" />);
    expect(await screen.findByRole("heading", { name: "All products" })).toBeInTheDocument();
    expect(await screen.findByText(/200 items/)).toBeInTheDocument();
    expect(screen.queryByText(/No products match/)).toBeNull();
  });

  it("ignores an empty submit in the search box", async () => {
    serve({
      "/api/cart": () => Response.json({ cart: { region: "US", lines: [], item_count: 0, subtotal: null, currency: null } }),
      "/api/departments": () => Response.json({ departments: [] }),
      "/api/products": () => Response.json({ region: "US", total: 0, products: [] }),
    });
    window.location.hash = "#/d/Jackets";
    render(<App />);
    const box = screen.getByRole("searchbox", { name: "Search products" });
    fireEvent.change(box, { target: { value: "   " } });
    fireEvent.submit(box.closest("form") as HTMLFormElement);
    expect(window.location.hash).toBe("#/d/Jackets");
  });
});

describe("[SA-01] item 22: the ASK NORTHWIND button covers nothing", () => {
  it("leaves room below the page for the floating button while the panel is closed", () => {
    const css = readFileSync(join(import.meta.dirname, "theme.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const rule = /\.shell:not\(\.chat-open\)\s+\.content\s*\{([^}]*)\}/.exec(css);
    expect(rule).not.toBeNull();
    const padding = /padding-bottom:\s*(\d+)px/.exec(rule?.[1] ?? "");
    // The button sits 24px up and is about 56px tall: the page's last row must end above it.
    expect(Number(padding?.[1] ?? 0)).toBeGreaterThanOrEqual(104);
  });
});

// Item 20, the user's look at 25cc429: the gateway refuses an `ids` value over its MAX_QUERY_CHARS
// (64, about 10 IDs) with a 422, so a shopper with 21 ordered products saw "View product" on every
// line. The lookups are sent in batches that fit; the gateway is unchanged.
describe("[SA-01] item 20: names for many products, within the gateway's query cap", () => {
  const IDS = Array.from({ length: 21 }, (_, n) => `P${String(n + 1).padStart(4, "0")}`);

  function capped() {
    const asked: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        const path = url.split("?")[0] ?? url;
        if (path === "/api/orders") {
          return Promise.resolve(
            Response.json({
              signed_in: true,
              orders: [{ order_id: "O000898", placed_on: "2026-11-02", status: "delivered", status_text: "Delivered", lines: IDS.map((id) => ({ product_id: id, variant_id: `${id}-NAT-REG-M`, quantity: 1 })) }],
              total: 1,
            }),
          );
        }
        if (path === "/api/products") {
          const ids = new URLSearchParams(url.split("?")[1] ?? "").get("ids") ?? "";
          asked.push(ids);
          if (ids.length > MAX_QUERY_CHARS) return Promise.resolve(new Response("{}", { status: 422 }));
          return Promise.resolve(Response.json({ region: "US", total: 0, products: ids.split(",").map((id) => tile(id, `Product ${id}`)) }));
        }
        return Promise.resolve(new Response("", { status: 503 }));
      }),
    );
    return asked;
  }

  it("names all 21 order lines, each lookup within the cap", async () => {
    const asked = capped();
    render(<OrdersPage />);
    const lines = await screen.findByRole("list", { name: "Your orders" });
    await waitFor(() => expect(within(lines).getAllByRole("link", { name: /^Product P\d{4}$/ })).toHaveLength(21));
    expect(within(lines).queryByRole("link", { name: "View product" })).toBeNull();
    expect(asked.length).toBeGreaterThan(1);
    for (const ids of asked) expect(ids.length).toBeLessThanOrEqual(MAX_QUERY_CHARS);
    expect(asked.flatMap((ids) => ids.split(","))).toEqual(IDS); // each ID once, in order
  });

  it("merges the batches in the IDs' order", async () => {
    capped();
    const found = await fetchProducts({ ids: [...IDS].reverse() });
    expect(found.kind).toBe("ready");
    if (found.kind === "ready") expect(found.value.products.map((p) => p.product_id)).toEqual([...IDS].reverse());
  });

  it("is unavailable when any batch cannot be read, never a partial list", async () => {
    let call = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        call += 1;
        const ids = new URLSearchParams(url.split("?")[1] ?? "").get("ids") ?? "";
        if (call === 2) return Promise.resolve(new Response("", { status: 503 }));
        return Promise.resolve(Response.json({ region: "US", total: 0, products: ids.split(",").map((id) => tile(id, `Product ${id}`)) }));
      }),
    );
    expect(await fetchProducts({ ids: IDS })).toEqual({ kind: "unavailable" });
  });

  it("asks for each ID once, however often it is given", async () => {
    const asked = capped();
    await fetchProducts({ ids: [...IDS, ...IDS, IDS[0] as string] });
    expect(asked.flatMap((ids) => ids.split(","))).toEqual(IDS);
  });

  it("refuses a page (offset or limit) on a lookup that has to be batched", async () => {
    capped();
    await expect(fetchProducts({ ids: IDS, limit: 5 })).rejects.toThrow(/offset or limit/);
    await expect(fetchProducts({ ids: IDS, offset: 24 })).rejects.toThrow(/offset or limit/);
  });

  it("batches the bag's lookup too: 21 products in the bag all get their tile", async () => {
    const asked = capped();
    const lines = IDS.map((id) => ({ variant_id: `${id}-NAT-REG-M`, product_id: id, name: `Larchpell Product ${id}`, colour: "Natural", size: "M", fit: "regular", quantity: 1, unit_price: "10.00", line_total: "10.00", currency: "USD", on_hand: 5, in_stock: true }));
    render(<CartPage cart={{ kind: "ready", cart: { region: "US", lines, item_count: 21, subtotal: "210.00", currency: "USD" } }} />);
    await waitFor(() => expect(document.querySelectorAll(".bag-line .tile-brand")).toHaveLength(21));
    for (const ids of asked) expect(ids.length).toBeLessThanOrEqual(MAX_QUERY_CHARS);
    expect(asked.length).toBeGreaterThan(1);
  });
});

describe("[SA-01] item 22, the user's look at 25cc429: the footer's end clears the floating button", () => {
  it("gives the footer room below its disclaimer while the panel is closed", () => {
    const css = readFileSync(join(import.meta.dirname, "theme.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const rule = /\.shell:not\(\.chat-open\)\s+\.footer\s*\{([^}]*)\}/.exec(css);
    expect(rule).not.toBeNull();
    const padding = /padding-bottom:\s*(\d+)px/.exec(rule?.[1] ?? "");
    expect(Number(padding?.[1] ?? 0)).toBeGreaterThanOrEqual(104);
  });
});
