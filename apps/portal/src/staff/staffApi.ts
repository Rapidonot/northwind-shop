// OPS-1: reads for the demo staff console. GET only: the console changes nothing.
import type { StaffViews, StreamItem, TracesView, ViewName } from "./types";

export const STAFF_API = "/api/staff";

/** What the gate learns from the first read: the console exists, or it does not (404 with the flag
 * off, exactly like an unknown path), or the gateway could not be reached. */
export type Gate = { kind: "checking" } | { kind: "on"; overview: StaffViews["overview"] } | { kind: "off" } | { kind: "unavailable" };

export async function checkGate(): Promise<Gate> {
  try {
    const res = await fetch(`${STAFF_API}/overview`, { headers: { accept: "application/json" } });
    if (res.status === 404) return { kind: "off" };
    if (!res.ok) return { kind: "unavailable" };
    return { kind: "on", overview: (await res.json()) as StaffViews["overview"] };
  } catch {
    return { kind: "unavailable" };
  }
}

/** One view's read; null when it failed, so the view can say so instead of showing nothing. */
export async function fetchView<V extends ViewName>(view: V): Promise<StaffViews[V] | null> {
  try {
    const res = await fetch(`${STAFF_API}/${view}`, { headers: { accept: "application/json" } });
    if (!res.ok) return null;
    return (await res.json()) as StaffViews[V];
  } catch {
    return null;
  }
}

/** OPS-1 part 2: the newest live traces from the demo store; null when the read failed. */
export async function fetchTraces(): Promise<TracesView | null> {
  try {
    const res = await fetch(`${STAFF_API}/traces`, { headers: { accept: "application/json" } });
    if (!res.ok) return null;
    return (await res.json()) as TracesView;
  } catch {
    return null;
  }
}

export const STREAM_URL = `${STAFF_API}/stream`;

export interface StreamHandlers {
  onItems: (items: StreamItem[]) => void;
  /** No store (409) or the stream failed: live highlighting is off. */
  onClosed: () => void;
}

/** Live highlighting: the gateway's server-sent events. Each connection ends after a few minutes
 * (`bye`), and the next resumes from the offset it was last sent, so nothing is missed or repeated.
 * Returns the close function. */
export function openStream(handlers: StreamHandlers, make: (url: string) => EventSource = (url) => new EventSource(url)): () => void {
  let source: EventSource | null = null;
  let offset: number | null = null;
  let stopped = false;

  const connect = () => {
    if (stopped) return;
    const es = make(offset === null ? STREAM_URL : `${STREAM_URL}?offset=${offset}`);
    source = es;
    const at = (event: MessageEvent<string>): unknown => {
      try {
        return JSON.parse(event.data) as unknown;
      } catch {
        return null;
      }
    };
    es.addEventListener("hello", (event) => {
      const data = at(event as MessageEvent<string>) as { offset?: number } | null;
      if (data && typeof data.offset === "number") offset = data.offset;
    });
    es.addEventListener("trace", (event) => {
      const data = at(event as MessageEvent<string>) as { offset?: number; events?: StreamItem[] } | null;
      if (!data) return;
      if (typeof data.offset === "number") offset = data.offset;
      if (Array.isArray(data.events)) handlers.onItems(data.events);
    });
    es.addEventListener("bye", (event) => {
      const data = at(event as MessageEvent<string>) as { offset?: number } | null;
      if (data && typeof data.offset === "number") offset = data.offset;
      es.close();
      connect();
    });
    es.onerror = () => {
      // A 409 (no store) or a dropped connection: stop, and say live highlighting is off.
      es.close();
      if (!stopped) {
        stopped = true;
        handlers.onClosed();
      }
    };
  };

  connect();
  return () => {
    stopped = true;
    source?.close();
  };
}
