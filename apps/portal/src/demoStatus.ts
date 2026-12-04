// H-1 (decision 0030): the hosted demo's status, from `GET /api/demo-status` (200 in every mode).
// `hosted` false (dev, tests, e2e): no banner and no Turnstile. Hosted: `live` says whether a live
// answer can be made now (false shows the "resting" banner), and `siteKey` is Turnstile's public
// site key. Read once at start-up (main.tsx), as the demo notice is. Anything unexpected is "not
// hosted", so a failed read never blocks the chat.
import { useSyncExternalStore } from "react";

export const DEMO_STATUS_PATH = "/api/demo-status";

export type DemoStatus = { hosted: boolean; live: boolean; siteKey: string | null };

export const NOT_HOSTED: DemoStatus = { hosted: false, live: false, siteKey: null };
const SITE_KEY = /^[0-9A-Za-z_-]{1,100}$/;

let status: DemoStatus = NOT_HOSTED;
const listeners = new Set<() => void>();

function set(next: DemoStatus): void {
  status = next;
  for (const listener of listeners) listener();
}

/** Only literal booleans count, and a site key only in Turnstile's own alphabet. */
export function toStatus(body: unknown): DemoStatus {
  if (typeof body !== "object" || body === null) return NOT_HOSTED;
  const raw = body as Record<string, unknown>;
  if (raw.hosted !== true) return NOT_HOSTED;
  const key = raw.turnstile_site_key;
  return {
    hosted: true,
    live: raw.live === true,
    siteKey: typeof key === "string" && SITE_KEY.test(key) ? key : null,
  };
}

export async function loadDemoStatus(): Promise<DemoStatus> {
  try {
    const res = await fetch(DEMO_STATUS_PATH, { headers: { accept: "application/json" } });
    const next = res.ok ? toStatus(await res.json()) : NOT_HOSTED;
    set(next);
    return next;
  } catch {
    set(NOT_HOSTED);
    return NOT_HOSTED;
  }
}

export function useDemoStatus(): DemoStatus {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => status,
  );
}

/** Tests only. */
export function setDemoStatusForTest(next: DemoStatus): void {
  set(next);
}
