import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Chat } from "./Chat";

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

afterEach(() => {
  vi.unstubAllGlobals();
});

// The chat's scrolling box, measured as a browser would: jsdom does no layout, so the test sets it.
function measure(box: HTMLElement, height: { value: number }) {
  Object.defineProperty(box, "clientHeight", { configurable: true, get: () => 300 });
  Object.defineProperty(box, "scrollHeight", { configurable: true, get: () => height.value });
  const scrollTo = vi.fn((options: ScrollToOptions) => {
    box.scrollTop = Math.max(0, (options.top ?? 0) - 300);
  });
  box.scrollTo = scrollTo as unknown as typeof box.scrollTo;
  return scrollTo;
}

function openStream() {
  const encoder = new TextEncoder();
  let push: (text: string) => void = () => {};
  let end: () => void = () => {};
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      push = (text) => controller.enqueue(encoder.encode(frame("token", { text })));
      end = () => {
        controller.enqueue(encoder.encode(frame("citations", { source_ids: [] })));
        controller.enqueue(encoder.encode(frame("done", {})));
        controller.close();
      };
    },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response(body, { headers: { "Content-Type": "text/event-stream" } }))),
  );
  return { push: (text: string) => push(text), end: () => end() };
}

function reducedMotion(reduce: boolean) {
  vi.stubGlobal(
    "matchMedia",
    vi.fn((query: string) => ({ matches: reduce && query.includes("reduce"), media: query, addEventListener() {}, removeEventListener() {} })),
  );
}

function ask(text: string) {
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

// Row #36 PR 2 (the user, 2026-11-29): as an answer streams in, or a new turn, card or handoff notice
// appears, the chat stays at the latest content, but only while the shopper was at or near the
// bottom (within 80 px). Scrolled up, they are not moved, and "Jump to latest" brings them back.
describe("[SA-01] the chat keeps to the latest content", () => {
  it("stays pinned at the bottom while tokens arrive", async () => {
    reducedMotion(false);
    const stream = openStream();
    const { container } = render(<Chat />);
    const box = container.querySelector(".chat-messages") as HTMLElement;
    const height = { value: 300 };
    const scrollTo = measure(box, height);
    ask("How do I care for it?");
    height.value = 600;
    await act(async () => stream.push("Dry clean it only. "));
    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("Dry clean it only."));
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 600, behavior: "smooth" });
    height.value = 900;
    await act(async () => stream.push("Store it flat."));
    await waitFor(() => expect(scrollTo).toHaveBeenLastCalledWith({ top: 900, behavior: "smooth" }));
    expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull();
    await act(async () => stream.end());
  });

  it("does not move a shopper who scrolled up, and Jump to latest brings them back", async () => {
    reducedMotion(false);
    const stream = openStream();
    const { container } = render(<Chat />);
    const box = container.querySelector(".chat-messages") as HTMLElement;
    const height = { value: 1000 };
    const scrollTo = measure(box, height);
    ask("How do I care for it?");
    await act(async () => stream.push("Dry clean it only. "));
    await waitFor(() => expect(scrollTo).toHaveBeenCalled());
    // The shopper scrolls up, well above the last 80 px.
    box.scrollTop = 100;
    fireEvent.scroll(box);
    scrollTo.mockClear();
    height.value = 1400;
    await act(async () => stream.push("Store it flat, away from light."));
    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("away from light"));
    expect(scrollTo).not.toHaveBeenCalled();
    const jump = await screen.findByRole("button", { name: "Jump to latest" });
    fireEvent.click(jump);
    expect(scrollTo).toHaveBeenLastCalledWith({ top: 1400, behavior: "smooth" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Jump to latest" })).toBeNull());
    await act(async () => stream.end());
  });

  it("counts within 80 px of the bottom as at the bottom", async () => {
    reducedMotion(false);
    const stream = openStream();
    const { container } = render(<Chat />);
    const box = container.querySelector(".chat-messages") as HTMLElement;
    const height = { value: 1000 };
    const scrollTo = measure(box, height);
    ask("How do I care for it?");
    await act(async () => stream.push("Dry clean it only. "));
    await waitFor(() => expect(scrollTo).toHaveBeenCalled());
    box.scrollTop = 1000 - 300 - 80; // 80 px above the end: still near
    fireEvent.scroll(box);
    scrollTo.mockClear();
    height.value = 1200;
    await act(async () => stream.push("Store it flat."));
    await waitFor(() => expect(scrollTo).toHaveBeenLastCalledWith({ top: 1200, behavior: "smooth" }));
    await act(async () => stream.end());
  });

  it("jumps without smooth scrolling when the shopper prefers reduced motion", async () => {
    reducedMotion(true);
    const stream = openStream();
    const { container } = render(<Chat />);
    const box = container.querySelector(".chat-messages") as HTMLElement;
    const height = { value: 500 };
    const scrollTo = measure(box, height);
    ask("How do I care for it?");
    await act(async () => stream.push("Dry clean it only. "));
    await waitFor(() => expect(scrollTo).toHaveBeenLastCalledWith({ top: 500, behavior: "auto" }));
    await act(async () => stream.end());
  });
});
