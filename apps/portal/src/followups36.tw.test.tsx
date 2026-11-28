import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AI_DISCLOSURE } from "./AiDisclosure";
import { numbering } from "./answerText";
import { Cart } from "./Cart";
import type { CartState } from "./cartApi";
import { Chat } from "./Chat";
import { parseFrames } from "./chatStream";
import { HANDOFF_ALREADY } from "./HandoffNotice";
import { ProductPage, SearchPage } from "./pages";
import { parseHash } from "./router";
import { App } from "./App";

// Row #36 PR 1, test-writer pass: edge and adversarial cases for portal items 1-7, 18-22 and 27,
// written from the criteria (docs/reviews/2026-11-28-sa01-followups-input.md) and the public
// interface. Hostile text stays text; a click never moves the address.

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

function streamOf(...frames: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(frames.join("")));
      controller.close();
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

function respondWith(...responses: (() => Response)[]) {
  const queue = [...responses];
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>((url) => {
    if (url.startsWith("/api/products")) return Promise.resolve(Response.json({ region: "US", total: 0, products: [] }));
    const next = queue.shift();
    return next ? Promise.resolve(next()) : Promise.reject(new Error("no response queued"));
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function ask(text: string, ended: ReturnType<typeof vi.fn>) {
  const calls = ended.mock.calls.length;
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(ended.mock.calls.length).toBe(calls + 1));
}

const SHELL = { id: "P0004", type: "product", title: "Brindlemoor Gale Rain Jacket", brand: "Brindlemoor", department: "Jackets" };
const SHELL_M = { ...SHELL, id: "P0004-RST-REL-M", type: "variant" };
const FAQ = { id: "FAQ-019", type: "document", title: "Returns (United States)" };

function answer(text: string, sources: object[]) {
  return () =>
    streamOf(
      frame("token", { text }),
      frame("citations", { source_ids: sources.map((s) => (s as { id: string }).id), sources }),
      frame("done", {}),
    );
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  window.location.hash = "#/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function shownAnswer(text: string, sources: object[] = []) {
  respondWith(answer(text, sources));
  const ended = vi.fn();
  render(<Chat onTurnEnd={ended} />);
  await ask("question", ended);
  return screen.getByTestId("answer");
}

describe("[SA-01] hostile answer text stays text", () => {
  it.each([
    "<script>alert(1)</script> and <a href='http://evil.example'>click</a>",
    "[click here](javascript:alert(1))",
    "[click here](http://evil.example)",
    "<img src=x onerror=alert(1)><b>bold</b><iframe src='http://evil.example'></iframe>",
    "- <a href=\"javascript:alert(1)\">item</a>\n- **<img src=x onerror=alert(1)>**",
    "**<a href='javascript:alert(1)'>x</a>**",
  ])("builds no element from %j", async (text) => {
    const shown = await shownAnswer(text);
    expect(shown.querySelector("a, img, script, iframe, style, svg, object, embed, b")).toBeNull();
    expect(shown.querySelectorAll("[href], [src], [onerror], [onclick], [style]")).toHaveLength(0);
    // The words the model wrote are all still there.
    expect(shown.textContent).toContain(text.includes("evil.example") ? "evil.example" : "alert(1)");
  });

  it("gives no element of the answer an href, even with a cited product marker beside a link", async () => {
    const shown = await shownAnswer("See [P0004] and [x](http://evil.example) and <a href='#/p/P0004'>this</a>", [SHELL]);
    expect(shown.querySelectorAll("[href]")).toHaveLength(0);
    expect(shown.querySelector("a")).toBeNull();
  });

  it("treats a javascript: marker as text, and as an inert button even if the gateway cited it", async () => {
    const hostile = { id: "javascript:alert(1)", type: "document", title: "Odd" };
    const shown = await shownAnswer("Odd [javascript:alert(1)] claim and [FAQ-019].", [hostile, FAQ]);
    expect(shown.querySelectorAll("[href]")).toHaveLength(0);
    for (const button of within(shown).getAllByRole("button")) {
      fireEvent.click(button);
    }
    expect(window.location.hash).toBe("#/");
  });

  it("does not crash on nested or unbalanced ** and keeps every word", async () => {
    for (const text of ["**a **b** c**", "****", "** **", "**a\n\nb**", "*** x ***", "**" + "*".repeat(50)]) {
      const view = render(<Chat />);
      expect(view.container).toBeTruthy();
      view.unmount();
      vi.unstubAllGlobals();
      const shown = await shownAnswer(text);
      for (const word of text.split(/[^A-Za-z]+/).filter(Boolean)) {
        expect(shown.textContent).toContain(word);
      }
      document.body.innerHTML = "";
    }
  });

  it("keeps ** around a citation: bold stays one element, the marker is one button", async () => {
    const shown = await shownAnswer("This is **very warm [FAQ-019] indeed** today.", [FAQ]);
    expect(shown.textContent).not.toContain("**");
    expect(within(shown).getAllByRole("button")).toHaveLength(1);
    expect(shown.querySelectorAll("strong")).toHaveLength(1);
    expect(shown.querySelector("strong")?.textContent).toContain("very warm");
  });

  it("renders a very long list without losing an item", async () => {
    const lines = Array.from({ length: 1500 }, (_, i) => `- item ${i}`).join("\n");
    const shown = await shownAnswer(lines);
    expect(within(shown).getAllByRole("listitem")).toHaveLength(1500);
  });

  it("shows list lines that carry markers as items with numbers, never raw IDs", async () => {
    const text = "- Gale [P0004-RST-REL-M], light\n- Returns [FAQ-019]\n1. numbered [P0004-RST-REL-M]";
    const shown = await shownAnswer(text, [SHELL_M, FAQ]);
    expect(shown.textContent).not.toMatch(/P0004|FAQ-019/);
    const items = within(shown).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]?.querySelector("button")?.textContent).toBe("1");
    expect(items[1]?.querySelector("button")?.textContent).toBe("2");
    expect(items[2]?.querySelector("button")?.textContent).toBe("1");
  });

  it("shows nothing from a bold or list marker inside the card text", async () => {
    const odd = { id: "P0004", type: "product", title: "<b>Gale</b> **x**" };
    respondWith(answer("Gale [P0004].", [odd]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Gale?", ended);
    const card = screen.getByRole("article");
    expect(card.querySelector("b")).toBeNull();
    expect(card).toHaveTextContent("<b>Gale</b> **x**");
  });
});

describe("[SA-01] item 4: numbering is stable", () => {
  const key = (id: string) => /^P\d{4}/.exec(id)?.[0] ?? id;

  it("gives one number per source whichever variant or repeat, in order of first use", () => {
    const cited = new Set(["P0004", "P0004-RST-REL-M", "P0004-RST-REL-L", "FAQ-019", "P0006"]);
    const text = "a [FAQ-019] b [P0004-RST-REL-M] c [P0004] d [P0006] e [FAQ-019] f [P0004-RST-REL-L]";
    const n = numbering(text, cited, key);
    expect([n("FAQ-019"), n("P0004"), n("P0004-RST-REL-M"), n("P0004-RST-REL-L"), n("P0006")]).toEqual([1, 2, 2, 2, 3]);
    // Calling again, or with the answer streamed longer, never renumbers what was numbered.
    expect(numbering(text, cited, key)("P0006")).toBe(3);
    const longer = numbering(`${text} [FAQ-019] more [P0009]`, new Set([...cited, "P0009"]), key);
    expect([longer("FAQ-019"), longer("P0004"), longer("P0006"), longer("P0009")]).toEqual([1, 2, 3, 4]);
  });

  it("numbers the parts of a group, with commas and semicolons, in the order written", () => {
    const cited = new Set(["P0004", "FAQ-019", "P0006"]);
    const n = numbering("x [P0006, FAQ-019] y [P0004; P0006]", cited, key);
    expect([n("P0006"), n("FAQ-019"), n("P0004")]).toEqual([1, 2, 3]);
  });

  it("gives an uncited or never-used source number 0, and hides nothing it did not cite", () => {
    const n = numbering("claim [P9999] and [P0004]", new Set(["P0004", "FAQ-019"]), key);
    expect(n("P9999")).toBe(0);
    expect(n("FAQ-019")).toBe(0);
    expect(n("P0004")).toBe(1);
  });

  it("holds when the answer has thousands of markers", () => {
    const text = Array.from({ length: 3000 }, (_, i) => `[P${String(1000 + (i % 7)).padStart(4, "0")}]`).join(" ");
    const cited = new Set(Array.from({ length: 7 }, (_, i) => `P${1000 + i}`));
    const n = numbering(text, cited, key);
    expect([...cited].map(n)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  });
});

describe("[SA-01] item 1: a citation click never changes the address", () => {
  it("keeps location.hash for every click, on markers in groups, lists and bold", async () => {
    const shown = await shownAnswer(
      "Returns **[FAQ-019]** and [FAQ-019, P0004]\n\n- Gale [P0004-RST-REL-M]",
      [SHELL_M, FAQ],
    );
    const before = window.location.href;
    for (const button of within(shown).getAllByRole("button")) {
      fireEvent.click(button);
      expect(window.location.hash).toBe("#/");
    }
    expect(window.location.href).toBe(before);
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });

  it("links a product card to #/p/<id> from either a product or a variant id, never #source-", async () => {
    respondWith(answer("A [P0004-RST-REL-M] B [P0004].", [SHELL_M, SHELL]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Gale?", ended);
    const links = screen.getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["#/p/P0004"]);
  });

  it("makes no link at all for a card with a hostile product-looking id", async () => {
    const odd = { id: "P0004/../../evil", type: "product", title: "Odd" };
    respondWith(answer("x [P0004/../../evil]", [odd]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("x", ended);
    for (const a of screen.queryAllByRole("link")) {
      expect(a.getAttribute("href") ?? "").toMatch(/^#\/p\/P\d{4}$/);
    }
  });
});

describe("[SA-01] item 2: the photo flag", () => {
  it.each([["true"], [1], ["yes"], [{}], [[true]], [null]])("makes no image for photo=%j", async (flag) => {
    respondWith(answer("Gale [P0004].", [{ ...SHELL, photo: flag }]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Gale?", ended);
    const card = screen.getByRole("article");
    expect(within(card).queryByRole("img")).toBeNull();
  });

  it("makes an image only for boolean true, and one card per product still", async () => {
    respondWith(answer("A [P0004-RST-REL-M] B [P0004].", [{ ...SHELL_M, photo: true }, { ...SHELL, photo: true }]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Gale?", ended);
    expect(screen.getAllByRole("article")).toHaveLength(1);
    expect(screen.getAllByRole("img")).toHaveLength(1);
  });

  it("never lets the photo flag on a non-product card draw an image", async () => {
    respondWith(answer("Returns [FAQ-019].", [{ ...FAQ, photo: true }]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Returns?", ended);
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("parses a photo flag only when it is a boolean", () => {
    for (const bad of ["true", 1, null, [], {}]) {
      const { events } = parseFrames(frame("citations", { source_ids: ["P0004"], sources: [{ ...SHELL, photo: bad }] }));
      expect(events).toHaveLength(1);
      const first = events[0];
      expect(first?.type === "citations" && first.sources[0]?.photo).not.toBe(true);
    }
  });
});

describe("[SA-01] item 6: the input box", () => {
  it.each(["4111 1111 1111 1111", "4111-1111-1111-1111", "my card: 4111111111111111 ok", "4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1"])(
    "clears for %j and never shows it back",
    async (text) => {
      respondWith(() =>
        Response.json({ isError: true, errorCategory: "validation", isRetryable: false, message: "Please don't share card details in chat." }, { status: 422 }),
      );
      const ended = vi.fn();
      render(<Chat onTurnEnd={ended} />);
      await ask(text, ended);
      expect(screen.getByLabelText("Your question")).toHaveValue("");
      expect(document.body.textContent).not.toMatch(/4111|4 1 1 1/);
      expect(screen.queryByLabelText("Your message")).toBeNull();
    },
  );

  it("clears once a message is sent, and stays clear while a turn fails", async () => {
    respondWith(() => new Response("", { status: 500 }));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("hello", ended);
    expect(screen.getByLabelText("Your question")).toHaveValue("");
  });

  it("does not send an empty or blank message", async () => {
    const fetchMock = respondWith(answer("x", []));
    render(<Chat />);
    const send = screen.getByRole("button", { name: "Send" });
    expect(send).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "   " } });
    expect(send).toBeDisabled();
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/chat")).toHaveLength(0);
  });

  it("never puts a card-like message into a later handoff's turns", async () => {
    const bodies: string[] = [];
    const fetchMock = vi.fn((url: string, init?: RequestInit) => {
      if (url === "/api/chat") {
        return Promise.resolve(
          Response.json({ isError: true, errorCategory: "validation", isRetryable: false, message: "No card details." }, { status: 422 }),
        );
      }
      if (url === "/api/handoff") {
        bodies.push(String(init?.body));
        return Promise.resolve(Response.json({ status: "queued", reference: "H000001", notice: "n", repeat: false }, { status: 202 }));
      }
      return Promise.resolve(Response.json({}));
    });
    vi.stubGlobal("fetch", fetchMock);
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("4111 1111 1111 1111", ended);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).not.toContain("4111");
  });
});

describe("[SA-01] item 7: money format", () => {
  const line = (currency: string) => ({
    variant_id: "P0035-NAV-REG-M",
    product_id: "P0035",
    name: "Merino Washable Throw",
    colour: "Navy",
    size: "M",
    fit: "regular",
    quantity: 1,
    unit_price: "72.00",
    line_total: "72.00",
    currency,
    on_hand: 9,
    in_stock: true,
  });
  it.each([
    ["USD", "$72.00"],
    ["GBP", "£72.00"],
    ["EUR", "€72.00"],
    ["CAD", "CA$72.00"],
  ])("shows %s as %s", (currency, shown) => {
    const state: CartState = {
      kind: "ready",
      cart: { region: "US", lines: [line(currency)], item_count: 1, subtotal: "72.00", currency },
    };
    render(<Cart state={state} />);
    expect(screen.getByRole("region", { name: "Cart" })).toHaveTextContent(shown);
    expect(screen.getByTestId("cart-subtotal")).toHaveTextContent(`Subtotal: ${shown}`);
  });

  it("keeps an unknown currency readable and a null subtotal as 'unavailable'", () => {
    const state: CartState = {
      kind: "ready",
      cart: { region: "US", lines: [line("JPY")], item_count: 1, subtotal: null, currency: null },
    };
    render(<Cart state={state} />);
    expect(screen.getByRole("region", { name: "Cart" })).toHaveTextContent("72.00 JPY");
    expect(screen.getByTestId("cart-subtotal")).toHaveTextContent("Subtotal: unavailable");
  });
});

describe("[SA-06] [NFR-08] item 27: the already state keeps the AI disclosure", () => {
  const queued = (repeat: boolean) => () =>
    Response.json({ status: "queued", reference: "H000001", notice: "server", repeat }, { status: 202 });
  const handoffFrames = () => streamOf(frame("handoff", {}), frame("done", {}));

  it("shows the disclosure in the page and in the already notice after a repeat", async () => {
    respondWith(queued(false), handoffFrames, queued(true));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    await screen.findByRole("status", { name: "Handoff" });
    await ask("talk to a real person", ended);
    await waitFor(() => expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent(HANDOFF_ALREADY));
    expect(screen.getByRole("note", { name: "AI disclosure" })).toHaveTextContent(AI_DISCLOSURE);
    expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent("AI assistant");
  });

  it("never announces a second request as new, across several typed requests", async () => {
    respondWith(queued(false), handoffFrames, handoffFrames, handoffFrames);
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    await screen.findByRole("status", { name: "Handoff" });
    for (let i = 0; i < 3; i++) {
      await ask("talk to a real person", ended);
      await waitFor(() => expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent(HANDOFF_ALREADY));
    }
    expect(screen.getAllByRole("status", { name: "Handoff" })).toHaveLength(1);
    expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent("H000001");
  });

  it("disables the button while a request is open, so a second click cannot repeat it", async () => {
    respondWith(queued(false));
    render(<Chat />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    await screen.findByRole("status", { name: "Handoff" });
    expect(screen.getByRole("button", { name: "Talk to a person" })).toBeDisabled();
  });

  it("treats a missing or non-boolean repeat as a new request, not a repeat", async () => {
    respondWith(() =>
      Response.json({ status: "queued", reference: "H000009", notice: "n", repeat: "true" }, { status: 202 }),
    );
    render(<Chat />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    const status = await screen.findByRole("status", { name: "Handoff" });
    await waitFor(() => expect(status).toHaveTextContent("H000009"));
    expect(status).not.toHaveTextContent(HANDOFF_ALREADY);
  });
});

// -- shop pages ----------------------------------------------------------------------------------

const price = { amount: "89.00", currency: "USD" };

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

type Variant = { variant_id: string; colour: string; size: string; fit: string; price: typeof price };
const product = (sizes: string[], variants: Variant[]) => ({
  product_id: "P0035",
  name: "Ridge Fleece",
  brand: "Northwind Trail",
  department: "Fleece",
  subcategory: "fleece",
  gender: "unisex",
  fits: ["regular"],
  description: "A midweight fleece.",
  attributes: {},
  colours: [...new Set(variants.map((v) => v.colour))],
  sizes,
  region: "US",
  photo: false,
  variants,
});
const v = (colour: string, size: string): Variant => ({
  variant_id: `P0035-${colour.slice(0, 3).toUpperCase()}-REG-${size}`,
  colour,
  size,
  fit: "regular",
  price,
});

function page(p: ReturnType<typeof product>) {
  serve({
    "/api/product": () => Response.json({ product: p }),
    "/api/reviews": () => Response.json({ product_id: p.product_id, total: 0, reviews: [] }),
  });
}

const labels = (group: HTMLElement) => within(group).getAllByRole("button").map((b) => b.textContent);
const pressed = (group: HTMLElement) =>
  within(group)
    .getAllByRole("button")
    .filter((b) => b.getAttribute("aria-pressed") === "true")
    .map((b) => b.textContent);

describe("[SA-01] items 18 and 19: size order and the kept size", () => {
  const ALL = ["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL"];

  it("orders all eight sizes XS to 4XL whatever order the variants arrive in", async () => {
    const shuffled = ["3XL", "XS", "L", "4XL", "M", "2XL", "S", "XL"].map((s) => v("Navy", s));
    page(product(ALL, shuffled));
    render(<ProductPage id="P0035" />);
    expect(labels(await screen.findByRole("group", { name: "Size" }))).toEqual(ALL);
  });

  it("keeps unknown size labels after the known ones, in a stable order, on every render", async () => {
    const sizes = ["S", "M", "L"];
    const variants = ["Q", "L", "A", "S", "ONESIZE", "M"].map((s) => v("Navy", s));
    page(product(sizes, variants));
    const first = render(<ProductPage id="P0035" />);
    const one = labels(await screen.findByRole("group", { name: "Size" }));
    expect(one.slice(0, 3)).toEqual(["S", "M", "L"]);
    expect([...one.slice(3)].sort()).toEqual(["A", "ONESIZE", "Q"]);
    first.unmount();
    page(product(sizes, variants));
    render(<ProductPage id="P0035" />);
    expect(labels(await screen.findByRole("group", { name: "Size" }))).toEqual(one);
  });

  it("opens on the first size in order when only unknown labels exist, never an empty selection", async () => {
    page(product(["S", "M"], [v("Navy", "Q"), v("Navy", "A")]));
    render(<ProductPage id="P0035" />);
    const size = await screen.findByRole("group", { name: "Size" });
    expect(pressed(size)).toHaveLength(1);
  });

  it("handles a one-size product", async () => {
    page(product(["ONESIZE"], [v("Navy", "ONESIZE"), v("Olive", "ONESIZE")]));
    render(<ProductPage id="P0035" />);
    const size = await screen.findByRole("group", { name: "Size" });
    expect(pressed(size)).toEqual(["ONESIZE"]);
    fireEvent.click(within(screen.getByRole("group", { name: "Colour" })).getByRole("button", { name: "Olive" }));
    expect(pressed(screen.getByRole("group", { name: "Size" }))).toEqual(["ONESIZE"]);
  });

  it("falls to the first size of the new colour when it lacks the chosen size, then keeps going", async () => {
    page(product(ALL, [v("Navy", "S"), v("Navy", "M"), v("Navy", "XL"), v("Olive", "XS"), v("Olive", "L")]));
    render(<ProductPage id="P0035" />);
    const size = await screen.findByRole("group", { name: "Size" });
    fireEvent.click(within(size).getByRole("button", { name: "XL" }));
    fireEvent.click(within(screen.getByRole("group", { name: "Colour" })).getByRole("button", { name: "Olive" }));
    expect(pressed(screen.getByRole("group", { name: "Size" }))).toEqual(["XS"]);
    fireEvent.click(within(screen.getByRole("group", { name: "Colour" })).getByRole("button", { name: "Navy" }));
    // The size now chosen is XS, which Navy lacks: first in order.
    expect(pressed(screen.getByRole("group", { name: "Size" }))).toEqual(["S"]);
  });

  it("keeps a chosen size across a round trip of colours when every colour has it", async () => {
    page(product(ALL, [v("Navy", "M"), v("Navy", "L"), v("Olive", "M"), v("Olive", "L")]));
    render(<ProductPage id="P0035" />);
    const size = await screen.findByRole("group", { name: "Size" });
    fireEvent.click(within(size).getByRole("button", { name: "L" }));
    for (const colour of ["Olive", "Navy", "Olive"]) {
      fireEvent.click(within(screen.getByRole("group", { name: "Colour" })).getByRole("button", { name: colour }));
      expect(pressed(screen.getByRole("group", { name: "Size" }))).toEqual(["L"]);
    }
  });
});

describe("[SA-01] item 21: an empty search", () => {
  const tile = { product_id: "P0001", name: "Tidewick Harbor Rain Jacket", brand: "Tidewick", department: "Jackets", from_price: price, to_price: price, photo: false };

  it.each(["", " ", "\t", "  \n "])("never navigates for the query %j", (value) => {
    serve({
      "/api/cart": () => Response.json({ cart: { region: "US", lines: [], item_count: 0, subtotal: null, currency: null } }),
      "/api/departments": () => Response.json({ departments: [] }),
      "/api/products": () => Response.json({ region: "US", total: 0, products: [] }),
    });
    window.location.hash = "#/orders";
    render(<App />);
    const box = screen.getByRole("searchbox", { name: "Search products" });
    fireEvent.change(box, { target: { value } });
    fireEvent.submit(box.closest("form") as HTMLFormElement);
    expect(window.location.hash).toBe("#/orders");
  });

  it("reads '#/search?q=' and '#/search' as an empty query and shows every product", async () => {
    expect(parseHash("#/search?q=")).toEqual({ page: "search", q: "" });
    expect(parseHash("#/search")).toEqual({ page: "search", q: "" });
    expect(parseHash("#/search?q=%20%20")).toEqual({ page: "search", q: "" });
    const urls = serve({ "/api/products": () => Response.json({ region: "US", total: 1, products: [tile] }) });
    render(<SearchPage q="" />);
    expect(await screen.findByRole("heading", { name: "All products" })).toBeInTheDocument();
    expect(urls.some((u) => /[?&]q=[^&]/.test(u))).toBe(false);
  });

  it("still searches for a real query and shows the results heading", async () => {
    serve({ "/api/products": () => Response.json({ region: "US", total: 1, products: [tile] }) });
    render(<SearchPage q="jacket" />);
    expect(await screen.findByRole("heading", { name: /Results for/ })).toBeInTheDocument();
  });

  it("does not send a card-like search anywhere", () => {
    const urls = serve({
      "/api/cart": () => Response.json({ cart: { region: "US", lines: [], item_count: 0, subtotal: null, currency: null } }),
      "/api/departments": () => Response.json({ departments: [] }),
      "/api/products": () => Response.json({ region: "US", total: 0, products: [] }),
    });
    render(<App />);
    const box = screen.getByRole("searchbox", { name: "Search products" });
    fireEvent.change(box, { target: { value: "4111 1111 1111 1111" } });
    fireEvent.submit(box.closest("form") as HTMLFormElement);
    expect(window.location.hash).not.toContain("4111");
    expect(urls.join(" ")).not.toContain("4111");
  });
});
