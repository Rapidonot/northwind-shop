// OPS-1 part 2 (decision 0029 §8): the public-demo notice beside the chat input. The gateway sends it
// exactly when it keeps chat text for the demo staff console (and `{"notice": null}` otherwise), so the
// notice and the capture are one switch; the chat shows what was loaded and asks for nothing itself.
import { act, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Chat } from "./Chat";
import { DEMO_NOTICE_PATH, loadDemoNotice, resetDemoNotice } from "./demoNotice";
import { since, sinceHistory } from "./staff/format";

const NOTICE = "This is a public demo. What you type here is shown on the public staff dashboard; don't enter personal information.";

afterEach(() => {
  act(() => resetDemoNotice());
  vi.unstubAllGlobals();
});

describe("[OPS-1] the chat's public-demo notice", () => {
  it("shows the gateway's notice beside the input when it sends one", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json({ notice: NOTICE })));
    vi.stubGlobal("fetch", fetchMock);
    render(<Chat />);
    expect(screen.queryByRole("note", { name: "Public demo notice" })).not.toBeInTheDocument();
    await act(async () => {
      await loadDemoNotice();
    });
    expect(screen.getByRole("note", { name: "Public demo notice" })).toHaveTextContent(NOTICE);
    expect(fetchMock.mock.calls.map((call) => String((call as unknown[])[0]))).toEqual([DEMO_NOTICE_PATH]);
  });

  it.each([
    ["a null notice (the console is off, or keeps no text)", () => Promise.resolve(Response.json({ notice: null }))],
    ["a 404 (a gateway from before PR #69's fix)", () => Promise.resolve(new Response('{"detail":"Not Found"}', { status: 404 }))],
    ["a failed read", () => Promise.reject(new Error("down"))],
    ["an empty notice", () => Promise.resolve(Response.json({ notice: "  " }))],
  ])("shows nothing on %s", async (_, answer) => {
    vi.stubGlobal("fetch", vi.fn(answer));
    render(<Chat />);
    await act(async () => {
      expect(await loadDemoNotice()).toBeNull();
    });
    expect(screen.queryByRole("note", { name: "Public demo notice" })).not.toBeInTheDocument();
  });

  it("is never fetched by the chat itself", () => {
    const fetchMock = vi.fn(() => Promise.resolve(new Response("{}", { status: 404 })));
    vi.stubGlobal("fetch", fetchMock);
    render(<Chat />);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("[OPS-1] what 'since' means for the stores' views", () => {
  it("says since the first event when the history is durable, since the server started otherwise", () => {
    const started = "2026-12-03T09:00:00Z";
    expect(sinceHistory(started, { durable: true, since: "2026-11-30T08:15:00Z" })).toMatch(/^since the first event, /);
    expect(sinceHistory(started, { durable: false, since: started })).toBe(since(started));
    expect(sinceHistory(started)).toBe(since(started));
  });
});
