// H-1 (decision 0030): the hosted demo in the portal. The resting banner, the resting wording, the
// Turnstile gate on a hosted session's first message (one-use token, sent as a header) and the
// status parsing. With the demo not hosted (dev, tests, e2e) nothing of this shows.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Chat } from "./Chat";
import { NOT_HOSTED, loadDemoStatus, setDemoStatusForTest, toStatus } from "./demoStatus";
import { resetSessionOrder } from "./session";
import { TURNSTILE_SRC, resetTurnstileLoader } from "./TurnstileCheck";

const frame = (name: string, data: unknown) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

function streamOf(...parts: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const part of parts) controller.enqueue(encoder.encode(part));
      controller.close();
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

type Rendered = { sitekey: string; callback: (token: string) => void; expired: () => void };

/** A stand-in for Cloudflare's widget: records each render and lets the test hand out a token. */
function fakeTurnstile() {
  const renders: Rendered[] = [];
  const remove = vi.fn();
  window.turnstile = {
    render: (_element, options) => {
      renders.push({ sitekey: options.sitekey, callback: options.callback, expired: options["expired-callback"] });
      return `w${renders.length}`;
    },
    remove,
  };
  return { renders, remove };
}

function type(text: string) {
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } });
}

const send = () => screen.getByRole("button", { name: "Send" });

function headersOf(call: unknown): Record<string, string> {
  const [, init] = call as [string, RequestInit];
  return init.headers as Record<string, string>;
}

const HOSTED_LIVE = { hosted: true, live: true, siteKey: "0x4AAAAAAAtest" };

beforeEach(() => {
  resetSessionOrder();
  resetTurnstileLoader();
});

afterEach(() => {
  setDemoStatusForTest(NOT_HOSTED);
  delete window.turnstile;
  vi.unstubAllGlobals();
});

describe("[H-1] demo status", () => {
  it("reads hosted, live and the site key", () => {
    expect(toStatus({ hosted: true, live: true, turnstile_site_key: "0x4AAA_b-1" })).toEqual({
      hosted: true,
      live: true,
      siteKey: "0x4AAA_b-1",
    });
  });

  it("takes only literal booleans", () => {
    expect(toStatus({ hosted: "true", live: true })).toEqual(NOT_HOSTED);
    expect(toStatus({ hosted: true, live: "yes" }).live).toBe(false);
    expect(toStatus(null)).toEqual(NOT_HOSTED);
    expect(toStatus([])).toEqual(NOT_HOSTED);
  });

  it("drops a site key outside Turnstile's alphabet", () => {
    expect(toStatus({ hosted: true, live: true, turnstile_site_key: '"><script>' }).siteKey).toBeNull();
    expect(toStatus({ hosted: true, live: true, turnstile_site_key: "a".repeat(101) }).siteKey).toBeNull();
    expect(toStatus({ hosted: true, live: true, turnstile_site_key: 7 }).siteKey).toBeNull();
  });

  it("is 'not hosted' when the read fails, so the chat is never blocked", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("offline"))));
    await expect(loadDemoStatus()).resolves.toEqual(NOT_HOSTED);
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(json(500, { hosted: true }))));
    await expect(loadDemoStatus()).resolves.toEqual(NOT_HOSTED);
  });

  it("reads GET /api/demo-status", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(json(200, { hosted: true, live: false, turnstile_site_key: null })));
    vi.stubGlobal("fetch", fetchMock);
    await expect(loadDemoStatus()).resolves.toEqual({ hosted: true, live: false, siteKey: null });
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe("/api/demo-status");
  });
});

describe("[H-1] not hosted", () => {
  it("shows no banner and no check, and Send works as before", () => {
    const { renders } = fakeTurnstile();
    render(<Chat />);
    expect(screen.queryByText(/live demo is resting/)).toBeNull();
    expect(screen.queryByRole("group", { name: "Confirm you're a person" })).toBeNull();
    type("Is it warm?");
    expect(send()).toBeEnabled();
    expect(renders).toHaveLength(0);
  });
});

describe("[H-1] resting", () => {
  it("shows the banner while the hosted demo cannot answer live", () => {
    setDemoStatusForTest({ hosted: true, live: false, siteKey: null });
    render(<Chat />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "The live demo is resting. The suggested questions still have recorded answers.",
    );
  });

  it("shows no banner while live", () => {
    setDemoStatusForTest({ hosted: true, live: true, siteKey: null });
    render(<Chat />);
    expect(screen.queryByText(/live demo is resting/)).toBeNull();
  });

  it("words a resting turn apart from a replay miss", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(streamOf(frame("error", { code: "resting" }), frame("done", {})))));
    render(<Chat />);
    type("Something new?");
    fireEvent.click(send());
    expect(
      await screen.findByText(
        "The live demo is resting, and this question has no recorded answer. Try one of the suggested questions.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("This question has no recorded answer yet.")).toBeNull();
  });
});

describe("[H-1] Turnstile", () => {
  it("holds Send and the suggestions until the widget gives a token", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    render(<Chat />);
    type("Is it warm?");
    expect(send()).toBeDisabled();
    for (const button of screen.queryAllByRole("button", { name: /\?$/ })) expect(button).toBeDisabled();
    await waitFor(() => expect(renders).toHaveLength(1));
    expect(renders[0]?.sitekey).toBe("0x4AAAAAAAtest");
    act(() => renders[0]?.callback("tok-1"));
    expect(send()).toBeEnabled();
  });

  it("an expired token holds Send again", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    render(<Chat />);
    type("Is it warm?");
    await waitFor(() => expect(renders).toHaveLength(1));
    act(() => renders[0]?.callback("tok-1"));
    expect(send()).toBeEnabled();
    act(() => renders[0]?.expired());
    expect(send()).toBeDisabled();
  });

  it("sends the token once, as a header, and not with the next message", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    const fetchMock = vi.fn(() => Promise.resolve(streamOf(frame("token", { text: "Yes." }), frame("done", {}))));
    vi.stubGlobal("fetch", fetchMock);
    render(<Chat />);
    await waitFor(() => expect(renders).toHaveLength(1));
    act(() => renders[0]?.callback("tok-1"));
    type("Is it warm?");
    fireEvent.click(send());
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(headersOf(fetchMock.mock.calls[0])["X-Turnstile-Token"]).toBe("tok-1");
    // The token never rides in the body.
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(init.body as string).not.toContain("tok-1");
    // Accepted: the widget goes away and the next message needs no token.
    await waitFor(() => expect(screen.queryByRole("group", { name: "Confirm you're a person" })).toBeNull());
    type("And in the rain?");
    await waitFor(() => expect(send()).toBeEnabled());
    fireEvent.click(send());
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(headersOf(fetchMock.mock.calls[1])["X-Turnstile-Token"]).toBeUndefined();
    expect(renders).toHaveLength(1);
  });

  it("a Turnstile refusal shows its message and asks for a fresh check", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        json(403, {
          isError: true,
          errorCategory: "permission",
          isRetryable: true,
          message: "Please confirm you're a person, then send again.",
          code: "turnstile_failed",
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<Chat />);
    await waitFor(() => expect(renders).toHaveLength(1));
    act(() => renders[0]?.callback("tok-1"));
    type("Is it warm?");
    fireEvent.click(send());
    expect(await screen.findByText("Please confirm you're a person, then send again.")).toBeInTheDocument();
    await waitFor(() => expect(renders).toHaveLength(2));
    type("Is it warm?");
    expect(send()).toBeDisabled();
    act(() => renders[1]?.callback("tok-2"));
    expect(send()).toBeEnabled();
  });

  it("a limit refusal shows its message and asks for no new check", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    const limit = "This chat has reached the demo's message limit. Start a new chat tomorrow.";
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        json(429, { isError: true, errorCategory: "business", isRetryable: false, message: limit, code: "session_limit" }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<Chat />);
    await waitFor(() => expect(renders).toHaveLength(1));
    act(() => renders[0]?.callback("tok-1"));
    type("Is it warm?");
    fireEvent.click(send());
    expect(await screen.findByText(limit)).toBeInTheDocument();
    expect(renders).toHaveLength(1);
  });

  it("loads Cloudflare's script once, in explicit mode, when no widget is there yet", async () => {
    setDemoStatusForTest(HOSTED_LIVE);
    const added: HTMLScriptElement[] = [];
    const append = vi.spyOn(document.head, "appendChild").mockImplementation((node) => {
      added.push(node as HTMLScriptElement);
      return node;
    });
    try {
      const first = render(<Chat />);
      first.unmount();
      render(<Chat />);
      await waitFor(() => expect(added).toHaveLength(1));
      expect(added[0]?.src).toBe(TURNSTILE_SRC);
      expect(TURNSTILE_SRC).toMatch(/^https:\/\/challenges\.cloudflare\.com\/turnstile\/v0\/api\.js\?render=explicit$/);
    } finally {
      append.mockRestore();
    }
  });
});

describe("[H-1] Talk to a person, hosted", () => {
  const talk = () => screen.getByRole("button", { name: "Talk to a person" });

  it("waits for a session that passed the check (the gateway refuses the handoff before)", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(streamOf(frame("token", { text: "Yes." }), frame("done", {})))));
    render(<Chat />);
    expect(talk()).toBeDisabled();
    await waitFor(() => expect(renders).toHaveLength(1));
    act(() => renders[0]?.callback("tok-1"));
    expect(talk()).toBeDisabled(); // a token alone is not a checked session
    type("Is it warm?");
    fireEvent.click(send());
    await waitFor(() => expect(talk()).toBeEnabled());
  });

  it("shows the check again when the gateway no longer knows the session as checked (re-review N11)", async () => {
    const { renders } = fakeTurnstile();
    setDemoStatusForTest(HOSTED_LIVE);
    const fetchMock = vi.fn((url: string) =>
      Promise.resolve(
        url.endsWith("/api/handoff")
          ? json(403, { isError: true, errorCategory: "permission", code: "turnstile_required", message: "x" })
          : streamOf(frame("token", { text: "Yes." }), frame("done", {})),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<Chat />);
    await waitFor(() => expect(renders).toHaveLength(1));
    act(() => renders[0]?.callback("tok-1"));
    type("Is it warm?");
    fireEvent.click(send());
    await waitFor(() => expect(talk()).toBeEnabled());
    fireEvent.click(talk());
    expect(await screen.findByText("Pass the check again, then ask for a person.")).toBeInTheDocument();
    await waitFor(() => expect(renders).toHaveLength(2)); // a fresh widget
    expect(talk()).toBeDisabled();
    expect(send()).toBeDisabled(); // no token yet: the next message waits for the widget
  });

  it("is there at once when not hosted", () => {
    render(<Chat />);
    expect(talk()).toBeEnabled();
  });
});
