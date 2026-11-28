import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Chat } from "./Chat";
import { parseFrames } from "./chatStream";

// Row #17 (SA-02): "every product claim shows a source link". Each [ID] marker the gateway cites
// becomes a link to that source's entry, and cited products show as inline cards. Row #36 (items 1,
// 2, 4, 5): the link is a small number that scrolls the chat to that source's card or entry, never a
// change of address; a card links to its product's page. Card text comes
// only from the gateway's card fields: never a price or stock figure (hard rule 2), and nothing
// from a review's text (hard rule 6).

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

function respond(...frames: string[]) {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(new TextEncoder().encode(frames.join("")));
      controller.close();
    },
  });
  const response = new Response(body, { headers: { "Content-Type": "text/event-stream" } });
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(response)));
}

function ask(text: string) {
  render(<Chat />);
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

const RUG = {
  id: "P0178",
  type: "product",
  title: "Larchpell Larch Area Rug",
  brand: "Larchpell",
  department: "Living",
};
const REVIEW = { id: "R01080", type: "review" };
const FAQ = { id: "FAQ-019", type: "document", title: "Returns (United States)" };

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** The element a citation button scrolls to when clicked. */
function target(button: HTMLElement): Element | undefined {
  const scroll = vi.mocked(Element.prototype.scrollIntoView);
  fireEvent.click(button);
  return scroll.mock.contexts.at(-1) as Element | undefined;
}

describe("[SA-02] source links and product cards", () => {
  it("reads the cards from the citations event, and none when an older gateway sends none", () => {
    const { events } = parseFrames(
      frame("citations", { source_ids: ["P0178"], sources: [RUG] }) +
        frame("citations", { source_ids: ["FAQ-001"] }),
    );
    expect(events).toEqual([
      { type: "citations", sourceIds: ["P0178"], sources: [RUG] },
      { type: "citations", sourceIds: ["FAQ-001"], sources: [] },
    ]);
  });

  it("links every cited marker to a source entry that exists", async () => {
    respond(
      frame("token", { text: "A flatweave rug [P0178]. Returns take 30 days [FAQ-019]. " }),
      frame("token", { text: "One reviewer found it warm [R01080]." }),
      frame("citations", { source_ids: ["P0178", "FAQ-019", "R01080"], sources: [RUG, FAQ, REVIEW] }),
      frame("done", {}),
    );
    ask("Tell me about the rug");
    const answer = screen.getByTestId("answer");
    const links = await within(answer).findAllByRole("button");
    expect(links.map((link) => link.textContent)).toEqual(["1", "2", "3"]);
    // Each scrolls to its own source, which exists: the card, then the two entries.
    expect(target(links[0] as HTMLElement)).toBe(screen.getByRole("article", { name: "Larchpell Larch Area Rug" }));
    expect(target(links[1] as HTMLElement)).toHaveTextContent("Returns (United States)");
    expect(target(links[2] as HTMLElement)).toHaveTextContent("Shopper review");
    // The answer reads as it streamed, each marker a number.
    expect(answer).toHaveTextContent("A flatweave rug 1. Returns take 30 days 2. One reviewer found it warm 3.");
  });

  it("leaves a marker the gateway did not cite as plain text", async () => {
    respond(
      frame("token", { text: "It is warm [P0178] and fireproof [P9999]." }),
      frame("citations", { source_ids: ["P0178"], sources: [RUG] }),
      frame("done", {}),
    );
    ask("Is it warm?");
    const answer = screen.getByTestId("answer");
    const links = await within(answer).findAllByRole("button");
    expect(links.map((link) => link.textContent)).toEqual(["1"]);
    expect(answer).toHaveTextContent("fireproof [P9999].");
  });

  it("shows a cited product as an inline card with its name, brand, department and product link", async () => {
    respond(
      frame("token", { text: "A flatweave rug [P0178]." }),
      frame("citations", { source_ids: ["P0178"], sources: [RUG] }),
      frame("done", {}),
    );
    ask("Tell me about the rug");
    const card = await screen.findByRole("article", { name: "Larchpell Larch Area Rug" });
    expect(card).toHaveTextContent("Larchpell");
    expect(card).toHaveTextContent("Living");
    expect(within(card).getByRole("link", { name: "View product" })).toHaveAttribute("href", "#/p/P0178");
    expect(card.textContent ?? "").not.toMatch(/\$|USD|GBP|EUR|in stock|price/i);
  });

  it("shows a review as a source entry with no product card and no review text", async () => {
    respond(
      frame("token", { text: "One reviewer found it warm [R01080]." }),
      frame("citations", { source_ids: ["R01080"], sources: [REVIEW] }),
      frame("done", {}),
    );
    ask("Is it warm?");
    const sources = await screen.findByRole("list", { name: "Sources" });
    expect(within(sources).getByText(/Shopper review/)).toBeInTheDocument();
    expect(sources).not.toHaveTextContent("R01080"); // row #36, item 4: no raw ID
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("names each source's type and title in the Sources list", async () => {
    respond(
      frame("token", { text: "Returns take 30 days [FAQ-019]." }),
      frame("citations", { source_ids: ["FAQ-019"], sources: [FAQ] }),
      frame("done", {}),
    );
    ask("Can I return it?");
    const sources = await screen.findByRole("list", { name: "Sources" });
    expect(sources).toHaveTextContent("Guide or policy: Returns (United States)");
    expect(sources).not.toHaveTextContent("FAQ-019"); // row #36, item 4: no raw ID
  });

  // Security review L1 (row #17): items inside `sources` are checked too, so a malformed card can
  // neither crash the chat (which would take the AI disclosure with it) nor make a card.
  it.each([
    ["a null item", [null]],
    ["a number", [3]],
    ["a numeric id", [{ id: 1, type: "product", title: "X" }]],
    ["an object title", [{ ...RUG, title: {} }]],
  ])("drops %s in sources, keeps the answer and the AI disclosure", async (_name, sources) => {
    respond(
      frame("token", { text: "A flatweave rug [P0178]." }),
      frame("citations", { source_ids: ["P0178"], sources }),
      frame("done", {}),
    );
    ask("Tell me about the rug");
    expect(await within(screen.getByTestId("answer")).findByRole("button", { name: "Source 1" })).toHaveTextContent("1");
    expect(screen.getByText(/chatting with an AI assistant/)).toBeInTheDocument();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("keeps a card's string fields and drops any other", () => {
    const { events } = parseFrames(
      frame("citations", {
        source_ids: ["P0178"],
        sources: [{ id: "P0178", type: "product", title: "Rug", brand: 7, department: null }],
      }),
    );
    expect(events).toEqual([
      { type: "citations", sourceIds: ["P0178"], sources: [{ id: "P0178", type: "product", title: "Rug" }] },
    ]);
  });

  // Security review note (row #17): a group marker's cited IDs each get their own link. Row #36: as
  // one set of numbers; a part that was not cited stays as text, so nothing else is hidden.
  it("shows a group marker as its numbers, keeping any uncited part as text", async () => {
    respond(
      frame("token", { text: "Warm [P0178,R01080] and flat [P0178 ,  P9999]." }),
      frame("citations", { source_ids: ["P0178", "R01080"], sources: [RUG, REVIEW] }),
      frame("done", {}),
    );
    ask("Is it warm?");
    const answer = screen.getByTestId("answer");
    await within(answer).findAllByRole("button");
    expect(answer.textContent).toBe("Warm 1,2 and flat 1 [P9999].");
    const targets = within(answer).getAllByRole("button").map((link) => link.getAttribute("data-source"));
    expect(targets).toEqual(["P0178", "R01080", "P0178"]);
  });
});
