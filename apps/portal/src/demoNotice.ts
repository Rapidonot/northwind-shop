// OPS-1 part 2 (decision 0029 §8): the public-demo notice beside the chat input. The gateway answers
// `/api/demo-notice` exactly when it keeps chat text for the demo staff console, and otherwise with
// `{"notice": null}` (200, so a shop page load logs no error), so the notice and the capture are one
// switch. Read once at start-up
// (main.tsx); the chat only reads what was loaded, so it makes no request of its own.
import { useSyncExternalStore } from "react";

export const DEMO_NOTICE_PATH = "/api/demo-notice";

let notice: string | null = null;
const listeners = new Set<() => void>();

function set(next: string | null): void {
  notice = next;
  for (const listener of listeners) listener();
}

/** Fetch the notice; a null notice, any failure or an error status means no notice. Returns what was set. */
export async function loadDemoNotice(): Promise<string | null> {
  try {
    const res = await fetch(DEMO_NOTICE_PATH, { headers: { accept: "application/json" } });
    if (!res.ok) {
      set(null);
      return null;
    }
    const body = (await res.json()) as { notice?: unknown };
    const text = typeof body.notice === "string" && body.notice.trim() !== "" ? body.notice : null;
    set(text);
    return text;
  } catch {
    set(null);
    return null;
  }
}

export function useDemoNotice(): string | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => notice,
  );
}

/** Tests only. */
export function resetDemoNotice(): void {
  set(null);
}
