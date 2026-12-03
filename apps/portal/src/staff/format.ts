// OPS-1: display helpers for the staff console. Pure functions, so the tests can use them too.
import type { History, Money, NodeKind } from "./types";

/** The order store's exception codes, in the words staff read. An unknown code shows as itself. */
export const REASONS: Record<string, string> = {
  // The seeded orders' exceptions.
  fraud_flag: "Fraud review",
  address_error: "Address problem",
  soft_decline: "Soft decline",
  stock_out: "Out of stock", // the shop's wording, one chip with out_of_stock (the user, 2026-12-03)
  // Pay (demo)'s escalation codes (the checkout's order store).
  fraud_review: "Fraud review",
  out_of_stock: "Out of stock",
  placement_error: "Placement error",
  // An escalated order with no recorded reason (the gateway's order counts).
  unrecorded: "No reason recorded",
};

/** The gateway's code for an escalated order with no recorded reason. */
export const UNRECORDED = "unrecorded";

export function reasonLabel(code: string | null): string {
  if (code === null) return "None";
  return REASONS[code] ?? code;
}

export const KIND_LABEL: Record<NodeKind, string> = {
  entry: "Entry point",
  ai: "AI agent (AI · Sonnet / AI · Haiku)",
  mcp: "MCP server (MCP)",
  code: "Code (not a tool)",
  fake: "Fake service",
  eval: "Eval only (greyed)",
  end: "End of a path",
};

export function count(n: number): string {
  return n.toLocaleString("en-US");
}

export function clock(iso: string | null): string {
  if (iso === null) return "–";
  const at = new Date(iso);
  if (Number.isNaN(at.getTime())) return "–";
  return at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

export function shortClock(iso: string | null): string {
  return iso === null ? "–" : clock(iso).slice(0, 5);
}

export function money(value: Money | null): string {
  if (value === null) return "–";
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency: value.currency }).format(value.minor / 100);
  } catch {
    return `${(value.minor / 100).toFixed(2)} ${value.currency}`;
  }
}

/** "1 (2 units)" for one line of two units. */
export function items(lines: number, units: number): string {
  return `${lines} (${units} ${units === 1 ? "unit" : "units"})`;
}

export function since(iso: string): string {
  return `since this server started at ${shortClock(iso)}`;
}

/** OPS-1 part 2: with the demo store, a view's history starts at its first event, kept across
 * restarts; without it, at this server's start, as before. */
export function sinceHistory(startedAt: string, history?: History): string {
  if (history?.durable) return `since the first event, ${clock(history.since)}`;
  return since(history?.since ?? startedAt);
}

/** A cost in US dollars, to four places; "not priced" for a model with no price. */
export function usd(value: number | null | undefined): string {
  if (value === null || value === undefined) return "not priced";
  return `$${value.toFixed(4)}`;
}

/** A duration; "not reported" when the trace did not measure it. */
export function duration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "not reported";
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}

/** Case-insensitive match of a search box against any of a row's fields. */
export function matches(query: string, fields: (string | null | undefined)[]): boolean {
  const q = query.trim().toLowerCase();
  if (q === "") return true;
  return fields.some((field) => (field ?? "").toLowerCase().includes(q));
}
