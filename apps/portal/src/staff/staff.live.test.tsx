// OPS-1 part 2 (decision 0029): the Agent system view's live parts, on a stubbed gateway.
// - Live highlighting: each streamed step lights its box, briefly; a trace's end refreshes the list.
// - Inspect a trace: one panel, tabs Recorded (n) and Sample data (n); recorded traces listed from
//   /api/staff/traces, none without a demo store. A selected trace replaces the list with its detail.
// - Replay, from the player bar under the map: speed, pause, step and step dots; the current card,
//   box and guardrails follow the step shown, and the map and the player stay on screen together.
// - Guardrails, and cost and speed: tabs ("Why this answer" removed, the user's decision 2026-12-03), as the gateway reported them, labelled.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AgentSystem, FLASH_MS } from "./AgentSystem";
import { FIXTURE } from "./fixtures";
import { MAX_MS, MIN_MS, SAMPLE_GAP_MS, gapBefore } from "./playback";
import { STREAM_URL } from "./staffApi";
import { guardrailCount, guardrailNode, Guardrails, servedNote, STATE_LABEL, stepText } from "./TraceDetail";
import type { Guardrail, LiveTrace, StreamItem, TracesView } from "./types";

const CHAT: LiveTrace = {
  id: "tr-abcdefghijkl",
  entry: "shopper-chat",
  kind: "Chat question",
  title: "How do I wash it?",
  at: "2026-12-03T10:00:00Z",
  refs: [],
  outcome: "ok",
  complete: true,
  no_ai: false,
  served: "replay",
  sample: false,
  message: "How do I wash it?",
  answer: "Wash it cold [FAQ-001].",
  steps: [
    { node: "shopper-chat", label: "The shopper asks", t_ms: 0, seq: 0, status: "ok", ai: false },
    { node: "query-understanding", label: "Rules path", t_ms: 100, seq: 3, status: "ok", ai: false },
    { node: "northwind-rag", label: "First search: 2 sources", t_ms: 400, seq: 5, status: "ok", ai: false },
    { node: "shopper-assistant", label: "Model call", detail: "answered", t_ms: 2400, seq: 7, status: "ok", ai: true },
    { node: "output-check", label: "Checking as the answer streams", detail: "1 blocked", t_ms: 2500, seq: 9, status: "ok", ai: false },
    { node: "answer", label: "The cited answer", t_ms: 2510, seq: 10, status: "ok", ai: false },
  ],
  guardrails: [
    { key: "card", name: "Card numbers refused at the gateway", state: "passed", detail: "no card data in the request", count: 0 },
    { key: "source_labels", name: "Retrieved text labelled as data (NFR-03)", state: "passed", detail: "2 sources, each in its label", count: 0 },
    { key: "check:marker", name: "Citations not from this turn's sources", state: "fired", detail: "blocked 2", count: 2 },
    { key: "check:money", name: "Prices not from the live price check", state: "passed", detail: "checked the whole answer", count: 0 },
    { key: "spend_cap", name: "Spend cap", state: "not_reported", detail: "the LLM proxy cannot report", count: 0 },
  ],
  usage: {
    calls: [
      { label: "Query understanding", model: "Haiku", model_id: "claude-haiku-5-5", input_tokens: 50, output_tokens: 9, cache_read_tokens: 0, cache_write_tokens: 0, cost_usd: 0.0001 },
      { label: "Shopper Assistant", model: "Sonnet", model_id: "claude-sonnet-5-5", input_tokens: 4, output_tokens: 471, cache_read_tokens: 7847, cache_write_tokens: 1076, cost_usd: 0.0081927 },
    ],
    input_tokens: 54,
    output_tokens: 480,
    cache_read_tokens: 7847,
    cache_write_tokens: 1076,
    cache_hit_rate: 0.8,
    cost_usd: 0.0082927,
  },
  timing: { first_word_ms: 2460, total_ms: 2600 },
};

const VIEW: TracesView = { available: true, traces: [CHAT] };

/** A stand-in for the browser's EventSource: the test sends each server-sent event by hand. */
class FakeSource {
  static made: FakeSource[] = [];
  url: string;
  closed = false;
  onerror: (() => void) | null = null;
  private listeners = new Map<string, ((event: MessageEvent<string>) => void)[]>();
  constructor(url: string) {
    this.url = url;
    FakeSource.made.push(this);
  }
  addEventListener(name: string, listener: (event: MessageEvent<string>) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), listener]);
  }
  send(name: string, data: unknown) {
    for (const listener of this.listeners.get(name) ?? []) listener(new MessageEvent(name, { data: JSON.stringify(data) }));
  }
  close() {
    this.closed = true;
  }
}

function stubGateway(view: TracesView | null) {
  const fetchMock = vi.fn((url: string) => {
    if (url === "/api/staff/traces") return Promise.resolve(view === null ? new Response("{}", { status: 503 }) : Response.json(view));
    return Promise.resolve(new Response("{}", { status: 404 }));
  });
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("EventSource", FakeSource);
  return fetchMock;
}

const item = (node: string, kind = "step", seq = 1): StreamItem => ({ trace: "tr-zzzzzzzzzzzz", seq, t_ms: 0, kind, entry: "shopper-chat", step: { node, label: node } });
const litNodes = () => new Set([...document.querySelectorAll(".map-node.is-lit")].map((el) => el.getAttribute("data-node")));
const activeNode = () => document.querySelector(".map-node.is-active")?.getAttribute("data-node") ?? null;

beforeEach(() => {
  FakeSource.made = [];
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("[OPS-1] live highlighting", () => {
  it("lights each streamed step's box, then lets it go", async () => {
    stubGateway(VIEW);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("region", { name: "Recorded requests" });
    expect(screen.getByRole("status")).toHaveTextContent("Live");
    const [source] = FakeSource.made;
    expect(source?.url).toBe(STREAM_URL);
    act(() => source?.send("hello", { offset: 120 }));
    act(() => source?.send("trace", { offset: 300, events: [item("shopper-chat", "start", 0), item("northwind-rag")] }));
    expect(litNodes()).toEqual(new Set(["shopper-chat", "northwind-rag"]));
    act(() => vi.advanceTimersByTime(FLASH_MS + 10));
    expect(litNodes().size).toBe(0);
  });

  it("refreshes the recorded list when a trace ends, and resumes from its offset after bye", async () => {
    const fetchMock = stubGateway(VIEW);
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("region", { name: "Recorded requests" });
    const [source] = FakeSource.made;
    act(() => source?.send("trace", { offset: 512, events: [{ trace: "tr-zzzzzzzzzzzz", seq: 4, t_ms: 9, kind: "end", entry: "shopper-chat", outcome: "ok" }] }));
    await vi.waitFor(() => expect(fetchMock.mock.calls.filter(([url]) => url === "/api/staff/traces").length).toBe(2));
    act(() => source?.send("bye", { offset: 512 }));
    expect(source?.closed).toBe(true);
    expect(FakeSource.made[1]?.url).toBe(`${STREAM_URL}?offset=512`);
  });

  it("only reads: every request is a GET to the staff API", async () => {
    const fetchMock = stubGateway(VIEW);
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("region", { name: "Recorded requests" });
    for (const call of fetchMock.mock.calls) {
      expect(((call as unknown[])[1] as RequestInit | undefined)?.method ?? "GET").toBe("GET");
      expect(String((call as unknown[])[0])).toMatch(/^\/api\/staff\//);
    }
  });

  it("with no demo store shows no recorded list, no Live mark and opens no stream", async () => {
    stubGateway({ available: false, traces: [] });
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("region", { name: "Trace one action" });
    await act(async () => {});
    expect(screen.queryByRole("region", { name: "Recorded requests" })).not.toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(FakeSource.made).toEqual([]);
  });

  it("drops the Live mark when the stream fails", async () => {
    stubGateway(VIEW);
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("status");
    act(() => FakeSource.made[0]?.onerror?.());
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(FakeSource.made).toHaveLength(1); // no reconnect loop
  });
});

const HANDOFF: LiveTrace = {
  ...CHAT,
  id: "tr-hhhhhhhhhhhh",
  entry: "talk-to-person",
  kind: "Talk to a person",
  title: "Talk to a person",
  refs: ["H000001"],
  outcome: "escalated",
  no_ai: false,
  served: "unknown",
  message: null,
  answer: null,
  steps: [
    { node: "talk-to-person", label: "The shopper presses Talk to a person", t_ms: 0, seq: 0, status: "ok", ai: false },
    { node: "handoff-desk", label: "Handoff H000001 opened", t_ms: 5, seq: 3, status: "ok", ai: false },
    { node: "care-subagent", label: "Run: failed · Summary: failed", t_ms: 30, seq: 4, status: "failed", ai: true },
    { node: "case-queue", label: "Case H000001 queued", t_ms: 40, seq: 6, status: "ok", ai: false },
  ],
  guardrails: [{ key: "card", name: "Card numbers refused at the gateway", state: "passed", detail: "no card data in the request", count: 0 }],
  usage: null,
  timing: { first_word_ms: null, total_ms: 41 },
};

describe("[OPS-1] inspect a trace: the lists and one trace's detail", () => {
  async function openChat(view: TracesView = VIEW) {
    stubGateway(view);
    render(<AgentSystem view={FIXTURE.system} />);
    const recorded = await screen.findByRole("region", { name: "Recorded requests" });
    fireEvent.click(within(recorded).getByRole("button", { name: /How do I wash it\?/ }));
    return recorded;
  }
  const openTab = (region: HTMLElement, name: string | RegExp) => fireEvent.click(within(region).getByRole("tab", { name }));

  it("lists recorded traces and samples in one panel's two tabs, recorded first", async () => {
    stubGateway(VIEW);
    render(<AgentSystem view={FIXTURE.system} />);
    const panel = await screen.findByRole("region", { name: "Inspect a trace" });
    await within(panel).findByRole("region", { name: "Recorded requests" });
    const tabs = within(panel).getAllByRole("tab").map((t) => [t.textContent, t.getAttribute("aria-selected")]);
    expect(tabs).toEqual([
      ["Recorded (1)", "true"],
      [`Sample data (${FIXTURE.system.traces.length})`, "false"],
    ]);
    const row = within(panel).getByRole("button", { name: /How do I wash it\?/ });
    expect(row).toHaveTextContent("Chat question");
    expect(row).toHaveTextContent("6 steps");
    openTab(panel, /Sample data/);
    expect(within(panel).queryByRole("region", { name: "Recorded requests" })).not.toBeInTheDocument();
    expect(within(panel).getByRole("region", { name: "Trace one action" })).toBeInTheDocument();
  });

  it("replaces the list with the trace's header and tabs, and goes back with All traces", async () => {
    const recorded = await openChat();
    expect(within(recorded).getByRole("heading", { level: 3 })).toHaveTextContent("How do I wash it?");
    expect(within(recorded).getByText("Chat question · 6 steps")).toBeInTheDocument();
    expect(within(recorded).getByText("Replay")).toBeInTheDocument();
    expect(within(recorded).getAllByRole("tab").map((t) => t.textContent)).toEqual(["Steps", "Guardrails (5)", "Cost & speed"]);
    expect(within(recorded).queryByRole("button", { name: /How do I wash it\?/ })).not.toBeInTheDocument();
    fireEvent.click(within(recorded).getByRole("button", { name: "← All traces" }));
    expect(within(recorded).getByRole("button", { name: /How do I wash it\?/ })).toBeInTheDocument();
    expect(document.querySelector(".is-lit, .is-dim")).toBeNull();
  });

  it("shows the answer as shown on top, then numbered step cards with each step's summary", async () => {
    const recorded = await openChat();
    const answer = recorded.querySelector(".answer-box");
    expect(answer).toHaveTextContent("Answer as shown");
    expect(answer?.querySelector(".trace-text")?.textContent).toBe("Wash it cold [FAQ-001].");
    const cards = within(recorded).getAllByRole("listitem");
    expect(cards.map((c) => [c.querySelector(".step-num")?.textContent, c.querySelector(".trace-step-node")?.textContent, c.querySelector(".trace-step-label")?.textContent])).toEqual([
      ["1.", "Shopper chat", "The shopper asks"],
      ["2.", "Query understanding", "Rules path"],
      ["3.", "northwind-rag", "First search: 2 sources"],
      ["4.", "Shopper Assistant", "Model call · answered"],
      ["5.", "Output check", "Checking as the answer streams · 1 blocked"],
      ["6.", "Answer", "The cited answer"],
    ]);
    // Shown whole until played: the last step is the active one.
    expect(cards[5]).toHaveTextContent("Active");
    expect(cards.filter((c) => c.textContent?.includes("Active"))).toHaveLength(1);
  });

  it("says model calls are replayed: tiles for recorded cost, cache hit rate and replay timing, then each call", async () => {
    const recorded = await openChat();
    expect(within(recorded).getByText(/replayed from recordings/)).toBeInTheDocument();
    openTab(recorded, "Cost & speed");
    const cost = within(recorded).getByRole("region", { name: "Cost and speed" });
    const tiles = [...cost.querySelectorAll(".cost-tile")].map((t) => t.textContent);
    expect(tiles).toEqual(["Recorded cost$0.0083", "Prompt cache hit rate80%", "Replay timingfirst word 2.5 s · total 2.6 s"]);
    expect(within(cost).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Call", "Model", "Input (uncached)", "Cache R/W", "Output", "Cost"]);
    const rows = within(cost).getAllByRole("row").slice(1);
    expect(rows.map((r) => [...r.querySelectorAll("td")].map((td) => td.textContent))).toEqual([
      ["Query understanding", "Haiku", "50", "0/0", "9", "$0.0001"],
      ["Shopper Assistant", "Sonnet", "4", "7,847/1,076", "471", "$0.0082"],
    ]);
  });

  // The user's live look (2026-12-03), item 1: a live question showed "Recorded", "Recorded cost",
  // "Replay timing" and "replay spends nothing". Labels come from the trace's own `served`.
  it("labels a live trace live: badge, Live cost, Live timing and the runner's buffering", async () => {
    const LIVE_CHAT: LiveTrace = { ...CHAT, served: "live" };
    const recorded = await openChat({ ...VIEW, traces: [LIVE_CHAT] });
    expect(recorded.querySelector(".trace-source")?.textContent).toBe("Live");
    expect(recorded).not.toHaveTextContent(/replayed from recordings/);
    expect(recorded).toHaveTextContent(/Model calls here are live/);
    openTab(recorded, "Cost & speed");
    const cost = within(recorded).getByRole("region", { name: "Cost and speed" });
    const tiles = [...cost.querySelectorAll(".cost-tile")].map((t) => t.textContent);
    expect(tiles).toEqual(["Live cost$0.0083", "Prompt cache hit rate80%", "Live timingfirst word 2.5 s · total 2.6 s"]);
    expect(cost).toHaveTextContent(/runner's buffering/);
    expect(cost).not.toHaveTextContent(/Recorded|Replay|replay spends nothing/);
  });

  it("a trace with no model call says so, never Live (the user's checkout look, item 6)", async () => {
    const NO_MODEL: LiveTrace = { ...CHAT, no_ai: true, served: "no_model", usage: null };
    const recorded = await openChat({ ...VIEW, traces: [NO_MODEL] });
    expect(recorded.querySelector(".trace-source")?.textContent).toBe("No model call");
    expect(servedNote([NO_MODEL])).toBe("");
    expect(servedNote([NO_MODEL, { ...CHAT, id: "tr-two", served: "live" }])).toMatch(/Model calls here are live/);
  });

  it("a visitor's long unbroken word wraps inside its card, title and answer box (the user's console sweep, item 13)", async () => {
    const word = "x".repeat(300);
    const LONG: LiveTrace = { ...CHAT, title: word, message: word, answer: `Answer ${word}` };
    stubGateway({ ...VIEW, traces: [LONG] });
    render(<AgentSystem view={FIXTURE.system} />);
    const recorded = await screen.findByRole("region", { name: "Recorded requests" });
    const card = recorded.querySelector(".trace-card")!;
    expect(card.querySelector(".trace-title")?.textContent).toBe(word);
    fireEvent.click(card);
    for (const cls of ["trace-question", "answer-box", "trace-text"]) expect(recorded.querySelector(`.${cls}`), cls).not.toBeNull();
    const holders = ["trace-card", "trace-title", "trace-question", "answer-box", "trace-text"];
    const css = readFileSync(join(import.meta.dirname, "..", "theme.css"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ selectors: (m[1] ?? "").split(",").map((x) => x.trim()), body: m[2] ?? "" }));
    for (const cls of holders) {
      const own = rules.filter((r) => r.selectors.some((sel) => new RegExp(`\\.${cls}$`).test(sel)));
      expect(own.some((r) => /overflow-wrap:\s*anywhere/.test(r.body)), `${cls}: overflow-wrap: anywhere`).toBe(true);
      expect(own.some((r) => /min-width:\s*0/.test(r.body)), `${cls}: min-width: 0`).toBe(true);
    }
  });

  it("never says replay when the proxy did not say: unknown is labelled unknown", async () => {
    const UNKNOWN_CHAT: LiveTrace = { ...CHAT, served: "unknown" };
    const recorded = await openChat({ ...VIEW, traces: [UNKNOWN_CHAT] });
    expect(recorded.querySelector(".trace-source")?.textContent).toBe("Live or replay: not known");
    expect(recorded).not.toHaveTextContent(/replayed from recordings/);
    openTab(recorded, "Cost & speed");
    const cost = within(recorded).getByRole("region", { name: "Cost and speed" });
    const tiles = [...cost.querySelectorAll(".cost-tile")].map((t) => t.textContent);
    expect(tiles).toEqual(["Cost$0.0083", "Prompt cache hit rate80%", "Timingfirst word 2.5 s · total 2.6 s"]);
    expect(cost).toHaveTextContent(/did not say whether/);
    expect(cost).not.toHaveTextContent(/Recorded|Replay|replay spends nothing|Live/);
  });

  it("a list with live and replayed traces makes no replay claim for all of them", () => {
    const blurb = servedNote([{ ...CHAT, served: "replay" }, { ...CHAT, id: "tr-two", served: "live" }]);
    expect(blurb).not.toMatch(/Model calls are replayed/);
    expect(blurb).toMatch(/some live and some replayed/);
    expect(servedNote([{ ...CHAT, served: "replay" }])).toMatch(/replayed from recordings/);
    expect(servedNote([{ ...CHAT, served: "live" }])).toMatch(/live/);
    expect(servedNote([{ ...CHAT, served: "no_model" }])).toBe("");
  });

  it("shows each guardrail's own state under summary chips, never passed for not reported", async () => {
    const recorded = await openChat();
    openTab(recorded, "Guardrails (5)");
    const panel = within(recorded).getByRole("region", { name: "Guardrails" });
    expect([...panel.querySelectorAll(".guardrail-chips .pill")].map((c) => c.textContent)).toEqual(["3 Passed", "1 Fired", "1 Not reported"]);
    const rows = within(panel).getAllByRole("listitem");
    expect(rows.map((r) => [r.querySelector(".guardrail-name")?.textContent, r.querySelector(".guardrail-state")?.textContent])).toEqual([
      ["Card numbers refused at the gateway", "Passed"],
      ["Retrieved text labelled as data (NFR-03)", "Passed"],
      ["Citations not from this turn's sources", "Fired ×2"],
      ["Prices not from the live price check", "Passed"],
      ["Spend cap", "Not reported"],
    ]);
    // Where each runs, then what it reported.
    expect(rows[2]?.querySelector(".guardrail-detail")?.textContent).toBe("Output check · blocked 2");
    expect(rows[4]?.querySelector(".guardrail-detail")?.textContent).toBe("the LLM proxy cannot report");
    expect(STATE_LABEL.not_reported).toBe("Not reported");
  });

  // The user's decision (2026-12-03): "Why this answer" showed only the first search, which
  // misrepresents list and price answers, so the tab is removed entirely.
  it("has no Why this answer tab or panel on any trace", async () => {
    const recorded = await openChat();
    expect(within(recorded).queryByRole("tab", { name: /Why this answer/ })).not.toBeInTheDocument();
    for (const tab of within(recorded).getAllByRole("tab")) fireEvent.click(tab);
    expect(within(recorded).queryByRole("region", { name: "Why this answer" })).not.toBeInTheDocument();
    expect(recorded).not.toHaveTextContent(/Why this answer|Dense and keyword ranks/);
  });

  it("shows a handoff's failed Care run as failed, its applicable guardrails only, and no cost as not reported", async () => {
    stubGateway({ ...VIEW, traces: [HANDOFF] });
    render(<AgentSystem view={FIXTURE.system} />);
    const recorded = await screen.findByRole("region", { name: "Recorded requests" });
    const row = within(recorded).getByRole("button", { name: /Talk to a person/ });
    expect(row).not.toHaveTextContent("No AI on this path");
    expect(row).toHaveTextContent("H000001 · 4 steps");
    fireEvent.click(row);
    expect(within(recorded).getAllByRole("tab").map((t) => t.textContent)).toEqual(["Steps", "Guardrails (1)", "Cost & speed"]);
    const cares = within(recorded).getAllByRole("listitem").filter((li) => li.querySelector(".trace-step-node")?.textContent === "Care agent");
    expect(cares).toHaveLength(1); // the run and the summary, one step with both results
    const [care] = cares;
    expect(care?.querySelector(".trace-step-label")?.textContent).toBe("Run: failed · Summary: failed");
    expect(care).toHaveClass("is-failed");
    expect(care?.querySelector(".step-status")?.textContent).toBe("Failed");
    openTab(recorded, "Cost & speed");
    const cost = within(recorded).getByRole("region", { name: "Cost and speed" });
    expect(cost).toHaveTextContent(/^Not reported/);
    expect(cost).not.toHaveTextContent("no cost");
  });

  it("says no cost only when no AI step ran", async () => {
    const quiet: LiveTrace = { ...HANDOFF, no_ai: true, steps: HANDOFF.steps.filter((s) => s.node !== "care-subagent") };
    stubGateway({ ...VIEW, traces: [quiet] });
    render(<AgentSystem view={FIXTURE.system} />);
    const recorded = await screen.findByRole("region", { name: "Recorded requests" });
    const row = within(recorded).getByRole("button", { name: /Talk to a person/ });
    expect(row).toHaveTextContent("No AI on this path");
    fireEvent.click(row);
    openTab(recorded, "Cost & speed");
    expect(within(recorded).getByRole("region", { name: "Cost and speed" })).toHaveTextContent("No model call on this request: no cost.");
  });
});

describe("[OPS-1] replay: speed, pause and step", () => {
  it("waits each step's recorded gap divided by the speed, kept readable", () => {
    const steps = CHAT.steps;
    expect(gapBefore(steps, 1, 1)).toBe(MIN_MS); // 100 ms is shown for MIN_MS
    expect(gapBefore(steps, 2, 1)).toBe(300);
    expect(gapBefore(steps, 2, 0.5)).toBe(600);
    expect(gapBefore(steps, 2, 0.25)).toBe(1200);
    expect(gapBefore(steps, 3, 1)).toBe(MAX_MS); // 2 s, over the cap (the user's replay look)
    expect(gapBefore([{ node: "a", t_ms: 0 }, { node: "b", t_ms: 60_000 }], 1, 1)).toBe(MAX_MS);
    expect(gapBefore([{ node: "a" }, { node: "b" }], 1, 0.5)).toBe(SAMPLE_GAP_MS / 0.5);
  });

  // The user's replay look (2026-12-03): at 0.1× a 2.8 s model call froze the map for ~30 s on the
  // box before it. Replay is paced by step: each step's on-screen time is capped at 1.5 s at 1×,
  // scaled by speed, and the real duration is shown as text on the step.
  it("paces by step: a long model call is capped at 1.5 s at 1×, and its real time is shown", () => {
    expect(MAX_MS).toBe(1500);
    const steps = [
      { node: "northwind-rag", t_ms: 60, duration_ms: 0 },
      { node: "shopper-assistant", t_ms: 60, duration_ms: 2814 },
      { node: "answer", t_ms: 2874, duration_ms: 10 },
    ];
    expect(gapBefore(steps, 2, 1)).toBe(1500); // the model step's 2.8 s, capped
    expect(gapBefore(steps, 2, 0.1)).toBe(15_000); // slow, never the 28 s it took
    expect(gapBefore(steps, 1, 1)).toBe(MIN_MS); // the step before holds no time
    expect(stepText({ node: "shopper-assistant", label: "Model call", detail: "answered", t_ms: 60, seq: 4, status: "ok", ai: true, duration_ms: 2814 })).toBe("Model call · 2.8 s · answered");
    expect(stepText({ node: "answer", label: "The cited answer", t_ms: 1, seq: 9, status: "ok", ai: false, duration_ms: null })).toBe("The cited answer");
  });

  it("plays step by step on the map and the list, pauses, and steps back and forward", async () => {
    stubGateway(VIEW);
    vi.useFakeTimers({ shouldAdvanceTime: false });
    render(<AgentSystem view={FIXTURE.system} />);
    await act(async () => {
      await vi.runOnlyPendingTimersAsync();
    });
    const recorded = screen.getByRole("region", { name: "Recorded requests" });
    fireEvent.click(within(recorded).getByRole("button", { name: /How do I wash it\?/ }));
    const controls = screen.getByRole("group", { name: "Replay" });
    // Shown whole until played.
    expect(within(controls).getByText("Step 6 of 6 · Answer")).toBeInTheDocument();

    fireEvent.click(within(controls).getByRole("button", { name: "1×" }));
    fireEvent.click(within(controls).getByRole("button", { name: "▶ Play" }));
    act(() => vi.advanceTimersByTime(0));
    expect(activeNode()).toBe("shopper-chat");
    expect(litNodes()).toEqual(new Set(["shopper-chat"]));
    const current = () => within(recorded).getAllByRole("listitem").find((li) => li.getAttribute("aria-current") === "step" && li.classList.contains("trace-step"));
    expect(current()).toHaveTextContent("The shopper asks");
    expect(current()).toHaveTextContent("Active");
    // The player shows the box playing now.
    expect(document.querySelector(".player-box")).toHaveTextContent("Shopper chat");

    act(() => vi.advanceTimersByTime(MIN_MS)); // 100 ms recorded, shown for MIN_MS
    expect(activeNode()).toBe("query-understanding");
    act(() => vi.advanceTimersByTime(299));
    expect(activeNode()).toBe("query-understanding");
    act(() => vi.advanceTimersByTime(1));
    expect(activeNode()).toBe("northwind-rag");
    // Its guardrail entries light with its box, on the Guardrails tab; the replay goes on.
    fireEvent.click(within(recorded).getByRole("tab", { name: "Guardrails (5)" }));
    expect(activeNode()).toBe("northwind-rag");
    const panel = within(recorded).getByRole("region", { name: "Guardrails" });
    const highlighted = () => within(panel).getAllByRole("listitem").filter((li) => li.classList.contains("is-current")).map((li) => li.querySelector(".guardrail-name")?.textContent);
    expect(highlighted()).toEqual(["Retrieved text labelled as data (NFR-03)"]);

    fireEvent.click(within(controls).getByRole("button", { name: "❚❚ Pause" }));
    act(() => vi.advanceTimersByTime(10_000));
    expect(activeNode()).toBe("northwind-rag");

    fireEvent.click(within(controls).getByRole("button", { name: "Step forward" }));
    expect(activeNode()).toBe("shopper-assistant");
    fireEvent.click(within(controls).getByRole("button", { name: "Step forward" }));
    expect(activeNode()).toBe("output-check");
    expect(highlighted()).toEqual(["Citations not from this turn's sources", "Prices not from the live price check"]);
    fireEvent.click(within(controls).getByRole("button", { name: "Step back" }));
    expect(activeNode()).toBe("shopper-assistant");
    expect(within(controls).getByText("Step 4 of 6 · Shopper Assistant")).toBeInTheDocument();
  });

  it("jumps to a step from its dot or its card, stopped", async () => {
    stubGateway(VIEW);
    render(<AgentSystem view={FIXTURE.system} />);
    const recorded = await screen.findByRole("region", { name: "Recorded requests" });
    fireEvent.click(within(recorded).getByRole("button", { name: /How do I wash it\?/ }));
    const controls = screen.getByRole("group", { name: "Replay" });
    fireEvent.click(within(controls).getByRole("button", { name: "Step 3: northwind-rag" }));
    expect(activeNode()).toBe("northwind-rag");
    expect(within(controls).getByText("Step 3 of 6 · northwind-rag")).toBeInTheDocument();
    expect(litNodes()).toEqual(new Set(["shopper-chat", "query-understanding", "northwind-rag"]));
    const cards = within(recorded).getAllByRole("listitem");
    fireEvent.click(within(cards[4]!).getByRole("button"));
    expect(activeNode()).toBe("output-check");
    expect(within(controls).getByRole("button", { name: "▶ Play" })).toBeInTheDocument();
  });

  it("keeps the player under the map, and brings the two into view together on Play", async () => {
    stubGateway(VIEW);
    const scrolled = vi.fn();
    const proto = HTMLElement.prototype as unknown as { scrollIntoView?: (arg?: unknown) => void };
    const before = proto.scrollIntoView;
    proto.scrollIntoView = scrolled;
    try {
      render(<AgentSystem view={FIXTURE.system} />);
      const recorded = await screen.findByRole("region", { name: "Recorded requests" });
      fireEvent.click(within(recorded).getByRole("button", { name: /How do I wash it\?/ }));
      const map = document.querySelector(".map");
      const player = screen.getByRole("group", { name: "Replay" }).closest(".player");
      expect(map).toHaveClass("is-tracing");
      expect(player?.parentElement).toBe(map);
      expect(player?.previousElementSibling).toHaveClass("map-scroll");
      expect(recorded.contains(player!)).toBe(false);
      fireEvent.click(screen.getByRole("button", { name: "▶ Play" }));
      expect(scrolled).toHaveBeenCalledTimes(1);
      expect(scrolled.mock.contexts[0]).toBe(map);
    } finally {
      proto.scrollIntoView = before;
    }
  });

  it("plays slower at 0.25×", async () => {
    stubGateway(VIEW);
    vi.useFakeTimers({ shouldAdvanceTime: false });
    render(<AgentSystem view={FIXTURE.system} />);
    await act(async () => {
      await vi.runOnlyPendingTimersAsync();
    });
    const recorded = screen.getByRole("region", { name: "Recorded requests" });
    fireEvent.click(within(recorded).getByRole("button", { name: /How do I wash it\?/ }));
    const controls = screen.getByRole("group", { name: "Replay" });
    fireEvent.click(within(controls).getByRole("button", { name: "0.25×" }));
    fireEvent.click(within(controls).getByRole("button", { name: "▶ Play" }));
    act(() => vi.advanceTimersByTime(0));
    act(() => vi.advanceTimersByTime(MIN_MS * 4 - 1));
    expect(activeNode()).toBe("shopper-chat");
    act(() => vi.advanceTimersByTime(1));
    expect(activeNode()).toBe("query-understanding");
  });

  it("plays slower still at 0.1×", async () => {
    stubGateway(VIEW);
    vi.useFakeTimers({ shouldAdvanceTime: false });
    render(<AgentSystem view={FIXTURE.system} />);
    await act(async () => {
      await vi.runOnlyPendingTimersAsync();
    });
    const recorded = screen.getByRole("region", { name: "Recorded requests" });
    fireEvent.click(within(recorded).getByRole("button", { name: /How do I wash it\?/ }));
    const controls = screen.getByRole("group", { name: "Replay" });
    expect(within(within(controls).getByRole("group", { name: "Speed" })).getAllByRole("button").map((b) => b.textContent)).toEqual(["0.1×", "0.25×", "0.5×", "1×"]);
    fireEvent.click(within(controls).getByRole("button", { name: "0.1×" }));
    fireEvent.click(within(controls).getByRole("button", { name: "▶ Play" }));
    act(() => vi.advanceTimersByTime(0));
    act(() => vi.advanceTimersByTime(MIN_MS * 10 - 1));
    expect(activeNode()).toBe("shopper-chat");
    act(() => vi.advanceTimersByTime(1));
    expect(activeNode()).toBe("query-understanding");
    expect(gapBefore(CHAT.steps, 3, 0.1)).toBe(15_000); // 2 s recorded, capped at 1.5 s (the user's replay look): 15 s
  });

  it("replays a sample trace too, evenly spaced", async () => {
    stubGateway(null);
    vi.useFakeTimers({ shouldAdvanceTime: false });
    render(<AgentSystem view={FIXTURE.system} />);
    const samples = screen.getByRole("region", { name: "Trace one action" });
    const sample = FIXTURE.system.traces[0]!;
    fireEvent.click(within(samples).getAllByRole("button")[0]!);
    const controls = screen.getByRole("group", { name: "Replay" });
    fireEvent.click(within(controls).getByRole("button", { name: "1×" }));
    fireEvent.click(within(controls).getByRole("button", { name: "▶ Play" }));
    act(() => vi.advanceTimersByTime(0));
    expect(activeNode()).toBe(sample.steps[0]!.node);
    act(() => vi.advanceTimersByTime(SAMPLE_GAP_MS));
    expect(within(controls).getByText(new RegExp(`^Step 2 of ${sample.steps.length} · `))).toBeInTheDocument();
  });
});

describe("[OPS-1] which box each guardrail belongs to", () => {
  it("maps each guardrail to the box that runs it", () => {
    expect(guardrailNode("card", "pay-demo")).toBe("pay-demo");
    expect(guardrailNode("check:anything_new", "shopper-chat")).toBe("output-check");
    expect(guardrailNode("source_labels", "shopper-chat")).toBe("northwind-rag");
    expect(guardrailNode("spend_cap", "shopper-chat")).toBeNull();
  });
});

describe("[OPS-1] four guardrail states: Fired, Passed, Didn't run, Not reported (the user's look, 2026-12-03)", () => {
  const members = [
    { key: "tool_scoping", name: "Tool scoping (NFR-01)" },
    { key: "classifier", name: "Classifier refusal" },
    { key: "check:money", name: "Prices not from the live price check" },
    { key: "spend_cap", name: "Spend cap" },
  ];
  const items: Guardrail[] = [
    { key: "card", name: "Card numbers refused at the gateway", state: "passed", detail: "no card data in the request", count: 0 },
    { key: "handoff_trigger", name: "Request for a person (handoff trigger)", state: "fired", detail: "read as a request for a person; no model call", count: 0 },
    { key: "query_understanding", name: "Query understanding filters", state: "didnt_run", detail: "the handoff trigger passed the shopper to a person", count: 0 },
    {
      key: "model_guardrails",
      name: "Model and output-check guardrails",
      state: "didnt_run",
      detail: "no model answer on this request (the handoff trigger passed the shopper to a person)",
      count: members.length,
      members,
    },
  ];

  it("labels the new state and counts a grouped line's members in the chips", () => {
    render(<Guardrails items={items} entry="shopper-chat" activeNode={null} byId={new Map()} />);
    const panel = screen.getByRole("region", { name: "Guardrails" });
    expect([...panel.querySelectorAll(".guardrail-chips .pill")].map((c) => c.textContent)).toEqual(["1 Passed", "1 Fired", "5 Didn't run"]);
    expect(STATE_LABEL.didnt_run).toBe("Didn't run");
    expect(guardrailCount(items)).toBe(7);
  });

  it("shows the no-model guardrails as one collapsible line that names what answered instead", () => {
    render(<Guardrails items={items} entry="shopper-chat" activeNode={null} byId={new Map()} />);
    const panel = screen.getByRole("region", { name: "Guardrails" });
    const group = panel.querySelector(".guardrail-group") as HTMLElement;
    expect(group.querySelector("summary")?.textContent).toContain("Model and output-check guardrails");
    expect(group.querySelector(".guardrail-state")?.textContent).toBe("Didn't run · 4");
    expect(group.querySelector(".guardrail-detail")?.textContent).toBe("no model answer on this request (the handoff trigger passed the shopper to a person)");
    expect([...group.querySelectorAll(".guardrail-members li")].map((li) => li.textContent)).toEqual(members.map((m) => m.name));
    expect(group.querySelector("details")?.open).toBe(false);
    expect(panel.querySelector(".guardrail-list")).not.toHaveTextContent("Not reported");
  });
});
