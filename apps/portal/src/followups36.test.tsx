import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Cart } from "./Cart";
import type { CartState } from "./cartApi";
import { Chat } from "./Chat";
import { parseFrames } from "./chatStream";
import { HANDOFF_ALREADY, HANDOFF_JOINED, HANDOFF_QUEUED } from "./HandoffNotice";

// Row #36 PR 1 (docs/reviews/2026-11-28-sa01-followups-input.md): the chat items 1–7 and the
// portal half of item 27. Failing first on base 60959b7. Card text still comes only from the
// gateway's card fields: no price or stock on a card (hard rule 2).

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
const SHELL_M = { id: "P0004-RST-REL-M", type: "variant", title: "Brindlemoor Gale Rain Jacket", brand: "Brindlemoor", department: "Jackets" };
const SHELL_L = { id: "P0004-RST-REL-L", type: "variant", title: "Brindlemoor Gale Rain Jacket", brand: "Brindlemoor", department: "Jackets" };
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

describe("[SA-01] item 1: chat links go somewhere real", () => {
  it("links a cited product to its product page, a variant to its product's", async () => {
    respondWith(answer("The Gale in M [P0004-RST-REL-M] is light.", [SHELL_M]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Tell me about the Gale", ended);
    const card = screen.getByRole("article", { name: "Brindlemoor Gale Rain Jacket" });
    expect(within(card).getByRole("link", { name: /View product/ })).toHaveAttribute("href", "#/p/P0004");
    for (const link of screen.getAllByRole("link")) {
      expect(link.getAttribute("href") ?? "").not.toMatch(/^#source-/);
    }
  });

  it("scrolls to a citation's source without changing the address", async () => {
    respondWith(answer("Returns take 30 days [FAQ-019].", [FAQ]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Returns?", ended);
    const marker = within(screen.getByTestId("answer")).getByRole("button", { name: /Source 1/ });
    fireEvent.click(marker);
    expect(window.location.hash).toBe("#/");
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
  });
});

describe("[SA-01] item 2: one card per product", () => {
  it("shows one card for two sizes of the same product", async () => {
    respondWith(answer("M [P0004-RST-REL-M] and L [P0004-RST-REL-L] are in stock.", [SHELL_M, SHELL_L]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Sizes?", ended);
    const products = screen.getByRole("group", { name: "Products" });
    expect(within(products).getAllByRole("article")).toHaveLength(1);
  });

  it("still shows no price or stock on a card", async () => {
    respondWith(answer("The Gale [P0004].", [SHELL]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Gale?", ended);
    const card = screen.getByRole("article", { name: "Brindlemoor Gale Rain Jacket" });
    expect(card.textContent ?? "").not.toMatch(/\$|USD|GBP|EUR|in stock|price/i);
  });
});

describe("[SA-01] item 3: the answer's formatting", () => {
  it("renders bold, lists and paragraphs as elements", async () => {
    respondWith(answer("**Warm** and light.\n\n- One\n- Two\n\nThat's all.", []));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Is it warm?", ended);
    const shown = screen.getByTestId("answer");
    expect(within(shown).getByText("Warm").tagName).toBe("STRONG");
    expect(within(shown).getAllByRole("listitem").map((li) => li.textContent)).toEqual(["One", "Two"]);
    expect(shown.textContent).not.toContain("**");
    expect(shown.querySelectorAll("p")).toHaveLength(2);
  });

  it("keeps HTML in the answer as text, and an unclosed ** as written", async () => {
    respondWith(answer('<img src=x onerror="alert(1)"> **open', []));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("x", ended);
    const shown = screen.getByTestId("answer");
    expect(shown.querySelector("img")).toBeNull();
    expect(shown).toHaveTextContent('<img src=x onerror="alert(1)"> **open');
  });
});

describe("[SA-01] item 4: citation markers", () => {
  it("shows each cited source as a small number, never the raw ID", async () => {
    respondWith(answer("Light [P0004]. Returns take 30 days [FAQ-019]. Also light [P0004].", [SHELL, FAQ]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Tell me", ended);
    const shown = screen.getByTestId("answer");
    expect(shown.textContent).not.toMatch(/\[P0004\]|\[FAQ-019\]|P0004|FAQ-019/);
    expect(within(shown).getAllByRole("button").map((b) => b.textContent)).toEqual(["1", "2", "1"]);
    expect(screen.queryByText(/Source P0004/)).toBeNull();
  });

  it("leaves an uncited marker as plain text", async () => {
    respondWith(answer("Warm [P0004] and fireproof [P9999].", [SHELL]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Warm?", ended);
    expect(screen.getByTestId("answer")).toHaveTextContent("fireproof [P9999].");
  });
});

describe("[SA-01] item 5: one list under a product answer", () => {
  it("keeps products out of the grey list, and policies in it", async () => {
    respondWith(answer("Light [P0004]. Returns take 30 days [FAQ-019].", [SHELL, FAQ]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Tell me", ended);
    const sources = screen.getByRole("list", { name: "Sources" });
    expect(sources).toHaveTextContent("Returns (United States)");
    expect(sources).not.toHaveTextContent("Brindlemoor");
    expect(sources).not.toHaveTextContent("P0004");
  });

  it("shows no grey list when only products were cited", async () => {
    respondWith(answer("Light [P0004].", [SHELL]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Tell me", ended);
    expect(screen.queryByRole("list", { name: "Sources" })).toBeNull();
  });
});

describe("[SA-01] item 6: the input box after send", () => {
  it("is empty once a typed question is sent", async () => {
    respondWith(answer("Wash it cold.", []));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("How do I wash this?", ended);
    expect(screen.getByLabelText("Your question")).toHaveValue("");
  });

  it("is empty after a refused card message too, which is not shown back", async () => {
    respondWith(() => Response.json({ isError: true, errorCategory: "validation", isRetryable: false, message: "Please don't share card details in chat." }, { status: 422 }));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("my card is 4111 1111 1111 1111", ended);
    expect(screen.getByLabelText("Your question")).toHaveValue("");
    expect(screen.queryByText(/4111/)).toBeNull();
  });
});

describe("[SA-01] item 7: one money format", () => {
  it("shows the chat cart's amounts as the site does", () => {
    const state: CartState = {
      kind: "ready",
      cart: {
        region: "US",
        lines: [{ variant_id: "P0035-NAV-REG-M", product_id: "P0035", name: "Merino Washable Throw", colour: "Navy", size: "M", fit: "regular", quantity: 1, unit_price: "72.00", line_total: "72.00", currency: "USD", on_hand: 9, in_stock: true }],
        item_count: 1,
        subtotal: "72.00",
        currency: "USD",
      },
    };
    render(<Cart state={state} />);
    const cart = screen.getByRole("region", { name: "Cart" });
    expect(cart).toHaveTextContent("$72.00");
    expect(cart).not.toHaveTextContent("72.00 USD");
    expect(screen.getByTestId("cart-subtotal")).toHaveTextContent("Subtotal: $72.00");
  });
});

describe("[SA-06] [NFR-08] item 27: a second handoff in the same session", () => {
  const queued = (repeat?: boolean) => () =>
    Response.json({ status: "queued", reference: "H000001", notice: "server text", ...(repeat === undefined ? {} : { repeat }) }, { status: 202 });
  const handoff = () => streamOf(frame("handoff", {}), frame("done", {}));

  it("says the request is already with the care team when the gateway says it is a repeat", async () => {
    respondWith(queued(false), handoff, queued(true));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    const status = await screen.findByRole("status", { name: "Handoff" });
    await waitFor(() => expect(status).toHaveTextContent(HANDOFF_QUEUED));
    await ask("I want to talk to a real person", ended);
    await waitFor(() => expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent(HANDOFF_ALREADY));
    expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent("Your reference is H000001.");
    expect(screen.getByRole("status", { name: "Handoff" })).not.toHaveTextContent(HANDOFF_QUEUED);
  });

  it("says so too when the portal already holds the same reference, whatever the gateway says", async () => {
    respondWith(queued(), handoff, queued());
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    await screen.findByRole("status", { name: "Handoff" });
    await ask("talk to a real person", ended);
    await waitFor(() => expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent(HANDOFF_ALREADY));
  });

  it("still tells the shopper it is an AI until a person replies", () => {
    expect(HANDOFF_ALREADY).toMatch(/already/);
    expect(HANDOFF_ALREADY).toMatch(/AI assistant/);
  });
});

describe("[SA-01] item 2 (the user's change at the look): the card's product photo", () => {
  it("shows the product's photo, as the grid does, for a variant card too", async () => {
    respondWith(answer("The Gale in M [P0004-RST-REL-M].", [{ ...SHELL_M, photo: true }]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Gale?", ended);
    const card = screen.getByRole("article", { name: "Brindlemoor Gale Rain Jacket" });
    const image = within(card).getByRole("img", { name: "Brindlemoor Gale Rain Jacket" });
    expect(image.getAttribute("src")).toMatch(/\/P0004\.webp$/);
    expect(within(card).getByTestId("image-box")).toContainElement(image);
  });

  it("keeps the grid's plain box when there is no photo, or the gateway says nothing", async () => {
    respondWith(answer("Gale [P0004] and Squall [P0005].", [{ ...SHELL, photo: false }, { id: "P0005", type: "product", title: "Brindlemoor Squall Rain Jacket" }]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Jackets?", ended);
    for (const card of within(screen.getByRole("group", { name: "Products" })).getAllByRole("article")) {
      expect(within(card).getByTestId("image-box")).toBeInTheDocument();
      expect(within(card).queryByRole("img")).toBeNull();
    }
  });

  it("reads the photo flag only as a boolean", () => {
    const { events } = parseFrames(
      `event: citations\ndata: ${JSON.stringify({ source_ids: ["P0004"], sources: [{ ...SHELL, photo: "yes" }] })}\n\n`,
    );
    expect(events).toEqual([{ type: "citations", sourceIds: ["P0004"], sources: [SHELL] }]);
  });
});

describe("[SA-06] [NFR-08] item 27, security review note: once a person has joined", () => {
  it("keeps saying a person has joined when the shopper types a request again", async () => {
    let joined: () => void = () => {};
    const status = { watch: (_ref: string, onJoined: () => void) => ((joined = onJoined), () => {}) };
    respondWith(
      () => Response.json({ status: "queued", reference: "H000001", notice: "x" }, { status: 202 }),
      () => streamOf(frame("handoff", {}), frame("done", {})),
    );
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} handoffStatus={status} />);
    fireEvent.click(screen.getByRole("button", { name: "Talk to a person" }));
    await screen.findByRole("status", { name: "Handoff" });
    await waitFor(() => expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent(HANDOFF_QUEUED));
    act(() => joined());
    await ask("talk to a real person", ended);
    expect(screen.getByRole("status", { name: "Handoff" })).toHaveTextContent(HANDOFF_JOINED);
    expect(screen.getByRole("status", { name: "Handoff" })).not.toHaveTextContent(HANDOFF_ALREADY);
  });
});

describe("[SA-01] the product-ID end boundary in the card key (the advisor's scoped pass, finding 3)", () => {
  it("makes no product card, and no product link, for an ID that only starts like one", async () => {
    const odd = { id: "P0004x", type: "product", title: "Odd" };
    respondWith(answer("Odd [P0004x].", [odd]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Odd?", ended);
    expect(screen.queryByRole("article")).toBeNull();
    expect(screen.queryByRole("link", { name: "View product" })).toBeNull();
    expect(screen.getByRole("list", { name: "Sources" })).toHaveTextContent("Odd");
  });
});

// Item 4, the user's e2e-scripted run at 975827e: the citation button inherited `.cite`'s
// line-height 0 (through `font: inherit`) and was 0px tall, so Playwright saw it as hidden and the
// click target and focus ring were lost. jsdom does no layout, so the rule itself is checked here;
// chat.e2e.ts measures the button's height in a real browser.
describe("[SA-01] item 4: the citation button has a line box of its own", () => {
  const css = readFileSync(join(import.meta.dirname, "theme.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  const body = (selector: string) => new RegExp(`(?:^|\\n)${selector.replace(".", "\\.")}\\s*\\{([^}]*)\\}`).exec(css)?.[1] ?? "";

  it("gives .cite-link display inline-block and line-height 1, after the font shorthand", () => {
    const rule = body(".cite-link");
    expect(rule).toMatch(/display:\s*inline-block/);
    const lineHeight = rule.lastIndexOf("line-height");
    expect(lineHeight).toBeGreaterThan(-1);
    expect(rule.slice(lineHeight)).toMatch(/^line-height:\s*1\s*;/);
    expect(lineHeight).toBeGreaterThan(rule.lastIndexOf("font:"));
  });

  it("keeps the sup from changing the line spacing", () => {
    expect(body(".cite")).toMatch(/line-height:\s*0/);
  });
});
