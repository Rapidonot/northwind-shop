import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import questions from "../e2e/questions.json" with { type: "json" };
import { Chat, MAX_SCREEN_TURNS } from "./Chat";
import { HANDOFF_QUEUED } from "./HandoffNotice";
import { SUGGESTIONS } from "./suggestions";

// Row #36 PR 2, item 11 (SA-05 partial; plan docs/reviews/2026-11-28-36-plan.md, approved by the
// user 2026-11-28). With memory on the gateway, the chat keeps the earlier turns on screen, and the
// portal sends `fresh: true` whenever its screen holds no earlier turn, so the gateway drops what it
// remembered: what the assistant remembers is what the shopper can see. Failing first on base
// 1e9b409.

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

const FAQ = { id: "FAQ-019", type: "document", title: "Returns (United States)" };

function answer(text: string, sources: object[] = []) {
  return () =>
    streamOf(
      frame("token", { text }),
      frame("citations", { source_ids: sources.map((s) => (s as { id: string }).id), sources }),
      frame("done", {}),
    );
}

type Call = { url: string; body: unknown };

/** Answers each request from the queue; every request is kept with its parsed JSON body. */
function respondWith(...responses: (() => Response)[]) {
  const queue = [...responses];
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      calls.push({ url, body: typeof init?.body === "string" ? JSON.parse(init.body) : null });
      if (url.startsWith("/api/products")) return Promise.resolve(Response.json({ region: "US", total: 0, products: [] }));
      const next = queue.shift();
      return next ? Promise.resolve(next()) : Promise.reject(new Error("no response queued"));
    }),
  );
  return calls;
}

const chatBodies = (calls: Call[]) => calls.filter((c) => c.url === "/api/chat").map((c) => c.body);

async function ask(text: string, ended: ReturnType<typeof vi.fn>) {
  const calls = ended.mock.calls.length;
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => expect(ended.mock.calls.length).toBe(calls + 1));
}

/** `a` comes before `b` in the document. */
const before = (a: Element, b: Element) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;

/** The on-screen block of the turn that asked `question`. */
const turnOf = (question: string) => {
  const block = screen.getByText(question).closest("[data-turn]");
  if (!block) throw new Error(`no turn block for ${question}`);
  return block as HTMLElement;
};

let scrolled: Element[] = [];

beforeEach(() => {
  scrolled = [];
  Element.prototype.scrollIntoView = vi.fn(function (this: Element) {
    scrolled.push(this);
  });
  window.location.hash = "#/";
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("[SA-05] item 11: earlier turns stay on screen", () => {
  it("keeps both turns, each question with its answer, in order", async () => {
    respondWith(answer("Answer one."), answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("First question?", ended);
    await ask("Second question?", ended);
    const first = turnOf("First question?");
    const second = turnOf("Second question?");
    expect(within(first).getByText("Answer one.")).toBeInTheDocument();
    expect(within(second).getByText("Answer two.")).toBeInTheDocument();
    expect(before(first, second)).toBe(true);
  });

  it("gives each turn its own source anchors, and a citation scrolls within its own turn", async () => {
    respondWith(answer("Returns take 30 days [FAQ-019].", [FAQ]), answer("Still 30 days [FAQ-019].", [FAQ]));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("Returns?", ended);
    await ask("And again?", ended);
    const ids = [...document.querySelectorAll("[id]")].map((element) => element.id);
    expect(new Set(ids).size).toBe(ids.length);
    const first = turnOf("Returns?");
    expect(within(first).getAllByRole("listitem").length).toBeGreaterThan(0); // its own source list
    fireEvent.click(within(first).getByRole("button", { name: /Source 1/ }));
    expect(scrolled).toHaveLength(1);
    expect(first.contains(scrolled[0] ?? null)).toBe(true);
    expect(turnOf("And again?").contains(scrolled[0] ?? null)).toBe(false);
  });

  it("keeps the handoff notice under the turn that started it, with later turns below it", async () => {
    const handoff = () => streamOf(frame("handoff", {}), frame("done", {}));
    const queued = () => Response.json({ status: "queued", reference: "H000001" }, { status: 202 });
    respondWith(answer("Answer one."), handoff, queued, answer("Answer three."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("First question?", ended);
    await ask("I want to talk to a real person", ended);
    const status = await screen.findByRole("status", { name: "Handoff" });
    await waitFor(() => expect(status).toHaveTextContent(HANDOFF_QUEUED));
    await ask("Meanwhile, is it warm?", ended);
    const notice = screen.getByRole("status", { name: "Handoff" });
    expect(notice).toHaveTextContent(HANDOFF_QUEUED);
    expect(before(turnOf("I want to talk to a real person"), notice)).toBe(true);
    expect(before(notice, turnOf("Meanwhile, is it warm?"))).toBe(true);
    expect(screen.getByText("Answer one.")).toBeInTheDocument();
  });

  it("never puts a card-refused message back on screen, in this turn or as an earlier one", async () => {
    const card = "4111 1111 1111 1111";
    const refused = () =>
      Response.json(
        { isError: true, errorCategory: "validation", isRetryable: false, message: "Please don't share card details in chat. Your message was not sent." },
        { status: 422 },
      );
    respondWith(refused, answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask(`My card is ${card}`, ended);
    await ask("Second question?", ended);
    expect(document.body.textContent ?? "").not.toContain("4111");
    expect(screen.getByText(/Your message was not sent/)).toBeInTheDocument();
    expect(screen.getByText("Answer two.")).toBeInTheDocument();
  });

  it(`holds at most ${MAX_SCREEN_TURNS} turns, dropping the oldest`, async () => {
    expect(MAX_SCREEN_TURNS).toBe(10);
    const count = MAX_SCREEN_TURNS + 1;
    respondWith(...Array.from({ length: count }, (_, i) => answer(`Answer ${i + 1}.`)));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    for (let i = 1; i <= count; i += 1) await ask(`Question ${i}?`, ended);
    expect(screen.queryByText("Question 1?")).toBeNull();
    expect(screen.queryByText("Answer 1.")).toBeNull();
    for (let i = 2; i <= count; i += 1) expect(screen.getByText(`Question ${i}?`)).toBeInTheDocument();
    expect(document.querySelectorAll("[data-turn]")).toHaveLength(MAX_SCREEN_TURNS);
  });

  it("New conversation empties the screen", async () => {
    respondWith(answer("Answer one."), answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} suggestions={SUGGESTIONS} />);
    await ask("First question?", ended);
    await ask("Second question?", ended);
    fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.queryByText("First question?")).toBeNull();
    expect(screen.queryByText("Answer two.")).toBeNull();
    expect(document.querySelectorAll("[data-turn]")).toHaveLength(0);
    expect(screen.getByRole("group", { name: "Suggested questions" })).toBeInTheDocument();
  });
});

describe("[SA-05] item 11: `fresh` when the screen holds no earlier turn", () => {
  it("sends fresh on the first message and leaves it out of the next", async () => {
    const calls = respondWith(answer("Answer one."), answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("First question?", ended);
    await ask("Second question?", ended);
    expect(chatBodies(calls)).toEqual([{ message: "First question?", fresh: true }, { message: "Second question?" }]);
  });

  it("sends fresh again after New conversation", async () => {
    const calls = respondWith(answer("Answer one."), answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} suggestions={SUGGESTIONS} />);
    await ask("First question?", ended);
    fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
    await ask("Second question?", ended);
    expect(chatBodies(calls)).toEqual([{ message: "First question?", fresh: true }, { message: "Second question?", fresh: true }]);
  });

  it("sends a suggestion chip as fresh, even after an answer", async () => {
    const calls = respondWith(answer("Answer one."), answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} suggestions={SUGGESTIONS} />);
    await ask("First question?", ended);
    fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
    fireEvent.click(screen.getByRole("button", { name: questions.care }));
    await waitFor(() => expect(ended).toHaveBeenCalledTimes(2));
    expect(chatBodies(calls)[1]).toEqual({ message: questions.care, fresh: true });
  });

  it("sends fresh after a reload, when the screen starts empty", async () => {
    const calls = respondWith(answer("Answer one."), answer("Answer two."));
    const ended = vi.fn();
    const first = render(<Chat onTurnEnd={ended} />);
    await ask("First question?", ended);
    first.unmount();
    render(<Chat onTurnEnd={ended} />);
    await ask("Second question?", ended);
    expect(chatBodies(calls)).toEqual([{ message: "First question?", fresh: true }, { message: "Second question?", fresh: true }]);
  });

  it("still sends fresh after a refused message, which the gateway never took", async () => {
    const refused = () =>
      Response.json({ isError: true, errorCategory: "validation", isRetryable: false, message: "That message could not be accepted." }, { status: 422 });
    const calls = respondWith(refused, answer("Answer two."));
    const ended = vi.fn();
    render(<Chat onTurnEnd={ended} />);
    await ask("First question?", ended);
    await ask("Second question?", ended);
    expect(chatBodies(calls)).toEqual([{ message: "First question?", fresh: true }, { message: "Second question?", fresh: true }]);
  });
});
