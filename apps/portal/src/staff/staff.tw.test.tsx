// OPS-1 part 2, adversarial (test-writer): the console's live parts, probed past the author's tests.
// - Text from a trace (a shopper's message, an answer, a step label, a source snippet) is only ever
//   text: nothing in it becomes an element.
// - A trace with missing or null figures is shown as missing, never as NaN, 0 or a crash.
// - A stream item for a box that is not on the map, or for a trace nobody listed, lights nothing and
//   breaks nothing.
// - The replay's controls at their edges (no steps, before the first, past the last, a new trace).
// - The public-demo notice is text, whatever the gateway sends.
import { act, fireEvent, render, renderHook, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Chat } from "../Chat";
import { loadDemoNotice, resetDemoNotice } from "../demoNotice";
import { AgentSystem } from "./AgentSystem";
import { FIXTURE } from "./fixtures";
import { MAX_MS, MIN_MS, type Timed, gapBefore, usePlayback } from "./playback";
import type { LiveTrace, StreamItem, TracesView } from "./types";

const EVIL = '<img src=x onerror="window.__pwned=1"><script>window.__pwned=2</script>';

function trace(over: Partial<LiveTrace> = {}): LiveTrace {
  return {
    id: "tr-abcdefghijkl",
    entry: "shopper-chat",
    kind: "Chat question",
    title: "A question",
    at: "2026-12-03T10:00:00Z",
    refs: [],
    outcome: "ok",
    complete: true,
    no_ai: false,
    served: "replay",
    sample: false,
    message: "A question",
    answer: "An answer",
    steps: [
      { node: "shopper-chat", label: "The shopper asks", t_ms: 0, seq: 0, status: "ok", ai: false },
      { node: "shopper-assistant", label: "Model call", detail: "answered", t_ms: 50, seq: 1, status: "ok", ai: true },
      { node: "answer", label: "The cited answer", t_ms: 60, seq: 2, status: "ok", ai: false },
    ],
    guardrails: [{ key: "card", name: "Card numbers refused at the gateway", state: "passed", detail: "no card data in the request", count: 0 }],
    usage: null,
    timing: { first_word_ms: null, total_ms: null },
    ...over,
  };
}

class FakeSource {
  static made: FakeSource[] = [];
  onerror: (() => void) | null = null;
  private listeners = new Map<string, ((event: MessageEvent<string>) => void)[]>();
  constructor(public url: string) {
    FakeSource.made.push(this);
  }
  addEventListener(name: string, listener: (event: MessageEvent<string>) => void) {
    this.listeners.set(name, [...(this.listeners.get(name) ?? []), listener]);
  }
  send(name: string, data: unknown) {
    for (const listener of this.listeners.get(name) ?? []) listener(new MessageEvent(name, { data: JSON.stringify(data) }));
  }
  close() {}
}

function gateway(traces: LiveTrace[]) {
  const view: TracesView = { available: true, traces };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => Promise.resolve(url === "/api/staff/traces" ? Response.json(view) : new Response("{}", { status: 404 }))),
  );
  vi.stubGlobal("EventSource", FakeSource);
}

async function open(t: LiveTrace) {
  gateway([t]);
  render(<AgentSystem view={FIXTURE.system} />);
  const recorded = await screen.findByRole("region", { name: "Recorded requests" });
  fireEvent.click(within(recorded).getAllByRole("button").find((b) => b.textContent?.includes(t.kind)) as HTMLElement);
  return recorded;
}

beforeEach(() => {
  FakeSource.made = [];
  (window as unknown as Record<string, unknown>).__pwned = undefined;
});
afterEach(() => {
  act(() => resetDemoNotice());
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("[OPS-1] text from a trace is only text", () => {
  it("shows markup in a message, answer, label and guardrail detail as characters", async () => {
    const t = trace({
      title: EVIL,
      message: EVIL,
      answer: EVIL,
      steps: [{ node: "shopper-chat", label: EVIL, t_ms: 0, seq: 0, status: "ok", ai: false }],
      guardrails: [{ key: "card", name: EVIL, state: "passed", detail: EVIL, count: 0 }],
    });
    const recorded = await open(t);
    for (const tab of ["Steps", /Guardrails/, "Cost & speed"]) {
      fireEvent.click(within(recorded).getByRole("tab", { name: tab }));
      expect(recorded.querySelector("img, script, [onerror]")).toBeNull();
    }
    expect(document.body.querySelector("img[src='x'], script")).toBeNull();
    expect((window as unknown as Record<string, unknown>).__pwned).toBeUndefined();
    expect(recorded.textContent).toContain("<img src=x");
  });
});

describe("[OPS-1] missing figures are shown as missing", () => {
  it("shows a usage with null cost and no cache hit rate as not reported, never NaN", async () => {
    const t = trace({
      usage: { calls: [], input_tokens: null, output_tokens: null, cache_read_tokens: null, cache_write_tokens: null, cache_hit_rate: null, cost_usd: null } as unknown as LiveTrace["usage"],
    });
    const recorded = await open(t);
    fireEvent.click(within(recorded).getByRole("tab", { name: "Cost & speed" }));
    const cost = within(recorded).getByRole("region", { name: "Cost and speed" });
    expect(cost.textContent).not.toMatch(/NaN|undefined|null/);
    expect(cost).toHaveTextContent("not reported");
  });

  it("does not crash on a recorded call with no token counts", async () => {
    const t = trace({
      usage: { calls: [{ label: "Shopper Assistant", model: "Sonnet", model_id: "m", cost_usd: 0.001 }], cost_usd: 0.001, cache_hit_rate: null } as unknown as LiveTrace["usage"],
    });
    const recorded = await open(t);
    fireEvent.click(within(recorded).getByRole("tab", { name: "Cost & speed" }));
    expect(within(recorded).getByRole("region", { name: "Cost and speed" }).textContent).not.toMatch(/NaN|undefined/);
  });

  it("says Not reported, not no cost, for an AI path with no usage", async () => {
    const recorded = await open(trace({ no_ai: false, usage: null }));
    fireEvent.click(within(recorded).getByRole("tab", { name: "Cost & speed" }));
    const cost = within(recorded).getByRole("region", { name: "Cost and speed" });
    expect(cost).toHaveTextContent(/Not reported/);
    expect(cost).not.toHaveTextContent("no cost");
  });
});

describe("[OPS-1] the stream's edges", () => {
  const item = (node: string, over: Partial<StreamItem> = {}): StreamItem => ({ trace: "tr-nobodylisted", seq: 1, t_ms: 0, kind: "step", entry: "shopper-chat", step: { node, label: "x" }, ...over });

  it("lights nothing for a box the map does not have, and keeps working", async () => {
    gateway([trace()]);
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("region", { name: "Recorded requests" });
    const source = FakeSource.made.at(-1)!;
    act(() => source.send("trace", { offset: 5, events: [item("not-a-box-on-the-map"), item("", { step: undefined }), item("shopper-chat")] }));
    const lit = [...document.querySelectorAll(".map-node.is-lit")].map((el) => el.getAttribute("data-node"));
    expect(lit).toEqual(["shopper-chat"]);
  });

  it("ignores a malformed frame instead of throwing", async () => {
    gateway([trace()]);
    render(<AgentSystem view={FIXTURE.system} />);
    await screen.findByRole("region", { name: "Recorded requests" });
    const source = FakeSource.made.at(-1)!;
    expect(() => act(() => source.send("trace", { offset: 1 }))).not.toThrow();
    expect(() => act(() => source.send("trace", null))).not.toThrow();
    expect(screen.getByRole("region", { name: "Recorded requests" })).toBeInTheDocument();
  });
});

describe("[OPS-1] replay controls at their edges", () => {
  const steps: Timed[] = [
    { node: "a", t_ms: 0 },
    { node: "b", t_ms: 10 },
    { node: "c", t_ms: 20_000 },
  ];

  it("keeps a gap readable: never under the floor, never over the ceiling, whatever the clock did", () => {
    expect(gapBefore(steps, 1, 1)).toBe(MIN_MS);
    expect(gapBefore(steps, 2, 1)).toBe(MAX_MS);
    expect(gapBefore([{ node: "a", t_ms: 500 }, { node: "b", t_ms: 100 }], 1, 1)).toBe(MIN_MS); // backwards
    expect(gapBefore(steps, 2, 0.25)).toBe(MAX_MS / 0.25);
    expect(gapBefore(steps, 99, 1)).toBeGreaterThanOrEqual(MIN_MS);
  });

  it("does not start with no steps, and Forward and Back stay in range", () => {
    const { result } = renderHook(() => usePlayback([], "k"));
    act(() => result.current.play());
    expect(result.current.playing).toBe(false);
    act(() => result.current.forward());
    act(() => result.current.back());
    expect(result.current.position).toBeLessThanOrEqual(0);
  });

  it("starts from the first step on Play at the end, and Forward past the last stays on it", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => usePlayback(steps, "k"));
    expect(result.current.position).toBe(2); // shown whole
    act(() => result.current.forward());
    expect(result.current.position).toBe(2);
    act(() => result.current.play());
    expect(result.current.position).toBe(-1); // from the first step
    expect(result.current.playing).toBe(true);
    act(() => result.current.pause());
    expect(result.current.playing).toBe(false);
    act(() => vi.advanceTimersByTime(60_000));
    expect(result.current.position).toBe(-1); // paused: nothing moves
  });

  it("stops at the last step by itself and shows nothing past it", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => usePlayback(steps, "k"));
    act(() => result.current.play());
    for (let i = 0; i < 6; i++) act(() => vi.advanceTimersByTime(MAX_MS));
    expect(result.current.position).toBe(2);
    expect(result.current.playing).toBe(false);
  });

  it("a different trace starts over, whole and stopped, at the same speed", () => {
    vi.useFakeTimers();
    const { result, rerender } = renderHook(({ s, k }: { s: Timed[]; k: string }) => usePlayback(s, k), { initialProps: { s: steps, k: "one" } });
    act(() => result.current.setSpeed(0.25));
    act(() => result.current.play());
    rerender({ s: steps.slice(0, 2), k: "two" });
    expect(result.current.playing).toBe(false);
    expect(result.current.position).toBe(1);
    expect(result.current.speed).toBe(0.25);
  });

  it("goTo clamps an index outside the trace", () => {
    const { result } = renderHook(() => usePlayback(steps, "k"));
    act(() => result.current.goTo(99));
    expect(result.current.position).toBe(2);
    act(() => result.current.goTo(-9));
    expect(result.current.position).toBe(0);
  });
});

describe("[OPS-1] the public-demo notice is text", () => {
  it("shows markup the gateway sends as characters, and ignores a non-text notice", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(Response.json({ notice: EVIL }))));
    render(<Chat />);
    await act(async () => {
      await loadDemoNotice();
    });
    const note = screen.getByRole("note", { name: "Public demo notice" });
    expect(note.querySelector("img, script")).toBeNull();
    expect(note.textContent).toContain("<img src=x");
    act(() => resetDemoNotice());
    for (const body of [{ notice: 5 }, { notice: { text: "x" } }, { notice: null }, [], "text"]) {
      vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(Response.json(body))));
      await act(async () => {
        expect(await loadDemoNotice()).toBeNull();
      });
      expect(screen.queryByRole("note", { name: "Public demo notice" })).not.toBeInTheDocument();
    }
  });

  it("a notice that arrives and then fails to reload is withdrawn, so capture and notice stay one switch", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(Response.json({ notice: "n" }))));
    render(<Chat />);
    await act(async () => {
      await loadDemoNotice();
    });
    expect(screen.getByRole("note", { name: "Public demo notice" })).toBeInTheDocument();
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response("{}", { status: 404 }))));
    await act(async () => {
      await loadDemoNotice();
    });
    expect(screen.queryByRole("note", { name: "Public demo notice" })).not.toBeInTheDocument();
  });
});
