// H-1 (decision 0030): Cloudflare Turnstile before a hosted session's first chat message. The widget
// gives a one-use token; the chat sends it once, in `X-Turnstile-Token`, and the gateway checks it
// with Cloudflare. Explicit rendering, so the widget appears only where the chat asks for it.
import { useEffect, useRef } from "react";

export const TURNSTILE_SRC = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";

type Options = {
  sitekey: string;
  callback: (token: string) => void;
  "expired-callback": () => void;
  "error-callback": () => void;
};

type Turnstile = { render: (element: HTMLElement, options: Options) => string; remove: (id: string) => void };

declare global {
  interface Window {
    turnstile?: Turnstile;
  }
}

let loading: Promise<Turnstile> | null = null;

/** The script, added once; resolves when `window.turnstile` is there. */
export function loadTurnstile(): Promise<Turnstile> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  if (loading) return loading;
  loading = new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = TURNSTILE_SRC;
    script.async = true;
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error("turnstile")));
    script.onerror = () => {
      loading = null;
      reject(new Error("turnstile"));
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** Tests only. */
export function resetTurnstileLoader(): void {
  loading = null;
}

export function TurnstileCheck({ siteKey, onToken }: { siteKey: string; onToken: (token: string | null) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const latest = useRef(onToken);
  useEffect(() => {
    latest.current = onToken;
  });

  useEffect(() => {
    let id: string | null = null;
    let gone = false;
    loadTurnstile()
      .then((turnstile) => {
        if (gone || !box.current) return;
        id = turnstile.render(box.current, {
          sitekey: siteKey,
          callback: (token) => latest.current(token),
          "expired-callback": () => latest.current(null),
          "error-callback": () => latest.current(null),
        });
      })
      .catch(() => latest.current(null));
    return () => {
      gone = true;
      if (id !== null) window.turnstile?.remove(id);
    };
  }, [siteKey]);

  return (
    <div className="chat-check" role="group" aria-label="Confirm you're a person">
      <p className="chat-note">Please confirm you're a person to start the chat.</p>
      <div ref={box} />
    </div>
  );
}
