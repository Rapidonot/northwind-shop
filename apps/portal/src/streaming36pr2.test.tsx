import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Chat } from "./Chat";

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

afterEach(() => {
  vi.unstubAllGlobals();
});

// Row #36 PR 2 (the advisor's re-look, 2026-11-28): live answers appeared all at once at the end. The
// portal must show each token as it arrives, before the stream ends, earlier turns on screen or not.
describe("[SA-02] the answer streams on screen", () => {
  it("shows the first tokens while the stream is still open", async () => {
    const encoder = new TextEncoder();
    let finish: () => void = () => {};
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(frame("token", { text: "Dry clean it " })));
        controller.enqueue(encoder.encode(frame("token", { text: "only, at a professional cleaner. " })));
        finish = () => {
          controller.enqueue(encoder.encode(frame("token", { text: "Store it flat." })));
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
    render(<Chat />);
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "How do I care for it?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    // Before the stream ends: the first two tokens are already on screen.
    await waitFor(() =>
      expect(screen.getByTestId("answer")).toHaveTextContent("Dry clean it only, at a professional cleaner."),
    );
    expect(screen.getByTestId("answer")).not.toHaveTextContent("Store it flat.");
    finish();
    await waitFor(() => expect(screen.getByTestId("answer")).toHaveTextContent("Store it flat."));
  });
});
