// OPS-1: the demo staff console's read-only contract. The gateway serves each view at
// `/api/staff/<view>`, only with DEMO_STAFF_DASHBOARD=1 (404 otherwise). Every string here has been
// through the gateway's card and secret screen, and the console renders it as text only.

export type Outcome = "ok" | "escalated" | "refused" | "error";

/** How a box on the agent map is drawn. `eval` is greyed: it scores offline, with no live arrows.
 * `end` is a plain box that ends a path (the shopper's answer). */
export type NodeKind = "entry" | "ai" | "mcp" | "code" | "fake" | "eval" | "end";

/** Tools shown as one line, such as "+ cart write tools", with their names kept for the tooltip. */
export interface ToolGroup {
  label: string;
  tools: string[];
}

export interface MapNode {
  id: string;
  kind: NodeKind;
  title: string;
  subtitle: string;
  /** "Sonnet" or "Haiku", from the model constant the agent's own module passes; empty if no model. */
  models: string[];
  /** An MCP server's tool names, from the tool scopes; empty for anything else. */
  tools: string[];
  /** Tools listed as one line: northwind-catalog's cart writes, from CART_TOOL_NAMES. */
  collapsed: ToolGroup[];
}

export interface MapEdge {
  from: string;
  to: string;
  label: string | null;
  /** A call scoped to part of a server (query understanding reaches only `eligible_products`). */
  dashed: boolean;
}

/** Nodes and edges only: where each node sits is the portal's layout table (layout.json). */
export interface AgentMap {
  nodes: MapNode[];
  edges: MapEdge[];
  /** The node kinds present, in legend order. */
  legend: NodeKind[];
}

export interface TraceStep {
  node: string;
  label: string;
}

/** A worked example of one entry point's path. Always sample data, never a recorded run. */
export interface SampleTrace {
  id: string;
  entry: string;
  kind: string;
  title: string;
  refs: string[];
  outcome: Outcome;
  no_ai: boolean;
  steps: TraceStep[];
  sample: true;
}

export interface SystemView {
  map: AgentMap;
  traces: SampleTrace[];
}

export interface ActivityEvent {
  /** ISO 8601. */
  time: string;
  actor: string;
  action: string;
  /** The order, case or session reference the event is about. */
  ref: string;
  outcome: Outcome;
  detail: string;
}

/** OPS-1 part 2: what "since" means for a view. Durable: the demo store's first event; otherwise
 * this server's start (in memory). Absent on a gateway from before part 2. */
export interface History {
  durable: boolean;
  since: string;
}

export interface ActivityView {
  started_at: string;
  history?: History;
  /** The newest events, at most 500; `total` counts them all. */
  events: ActivityEvent[];
  total: number;
}

export interface Money {
  minor: number;
  currency: string;
}

export interface Handoff {
  reference: string;
  /** When the handoff was opened; null when that is not known (never a guessed one). */
  time: string | null;
  intent: string;
  order_id: string | null;
  summary: string;
  /** Who wrote the summary: the Care agent (a model) from an untrusted transcript, or code. */
  summary_label: string;
  amount: Money | null;
  status: string;
}

export interface HandoffsView {
  started_at: string;
  history?: History;
  handoffs: Handoff[];
}

export interface OrderRow {
  order_id: string;
  placed_on: string;
  shopper_id: string;
  region: string;
  postal_code: string;
  lines: number;
  units: number;
  status: string;
  escalated: boolean;
  /** The order's exception (fraud_flag, address_error, soft_decline, stock_out), or null. */
  reason: string | null;
  /** `store`: the 1,000 synthetic orders; `demo`: placed with Pay (demo) since the server started. */
  source: "store" | "demo";
}

/** Every part adds up to the whole it sits under: total = escalated + other_exceptions + processed;
 * exceptions = escalated + other_exceptions; escalated_by_reason adds up to escalated. */
export interface OrderCounts {
  total: number;
  /** Orders with a recorded reason or an escalation. */
  exceptions: number;
  escalated: number;
  /** Orders with a recorded reason that did not escalate. */
  other_exceptions: number;
  processed: number;
  /** The escalated orders only, by reason; `unrecorded` when an escalation has no reason. */
  escalated_by_reason: Record<string, number>;
}

export interface OrdersView {
  counts: OrderCounts;
  rows: OrderRow[];
}

export interface Hold {
  order_id: string;
  variant_id: string;
  product: string;
  node: string;
  quantity: number;
  status: string;
  expires_at: string;
}

export interface NodeStock {
  on_hand: number;
  held: number;
}

export interface VariantStock {
  product_id: string;
  product: string;
  department: string;
  variant_id: string;
  nodes: Record<string, NodeStock>;
}

export interface StockView {
  started_at: string;
  nodes: string[];
  holds: Hold[];
  variants: VariantStock[];
}

export interface Overview {
  started_at: string;
  history?: History;
  catalog: { products: number; variants: number; orders: number };
  agent_events: { total: number; by_outcome: Partial<Record<Outcome, number>> };
  handoffs: { open: number; by_status: Record<string, number> };
  orders: OrderCounts;
  holds: { count: number; units: number; nodes: string[] };
  latest: ActivityEvent[];
}

// ---- OPS-1 part 2 (decision 0029): live traces from the demo store -------------------------------

export type StepStatus = "ok" | "failed" | "escalated" | "stopped";

/** One step of a recorded trace: the map box it lit, when (ms from the trace's start) and in what
 * order; how it ended, a later event's summary of it (a model call's stop, the output check's
 * count), and whether it ran on an AI node. */
export interface LiveStep extends TraceStep {
  t_ms: number;
  seq: number;
  status: StepStatus;
  detail?: string;
  ai: boolean;
  /** Its real duration: to the next step's start, the last to the trace's end; null while it runs. */
  duration_ms?: number | null;
}

export type GuardrailState = "fired" | "passed" | "didnt_run" | "not_reported";

/** One guardrail on one trace, from the event the code running it emitted; no event is
 * `not_reported`, never `passed`. */
export interface Guardrail {
  key: string;
  name: string;
  state: GuardrailState;
  detail: string;
  count: number;
  /** A grouped line (no model ran): the guardrails it stands for, each counted in the chips. */
  members?: { key: string; name: string }[];
}

export interface CallCost {
  /** The box that made the call, by its title ("Shopper Assistant"). */
  label: string;
  /** The model's family name ("Sonnet"); `model_id` is the full ID. */
  model: string;
  model_id: string;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  /** Null when the model has no price. */
  cost_usd: number | null;
}

export interface TraceUsage {
  calls: CallCost[];
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_write_tokens: number | null;
  cache_hit_rate: number | null;
  cost_usd: number | null;
}

export interface TraceTiming {
  first_word_ms: number | null;
  total_ms: number | null;
}

/** How a trace's model calls were served, as the proxy its calls went to said at the trace's start
 * (the user's live look, item 1). Never inferred: no answer is "unknown", never "replay". */
export type Served = "live" | "replay" | "unknown" | "no_model";

export interface LiveTrace {
  id: string;
  entry: string;
  kind: string;
  title: string;
  at: string | null;
  refs: string[];
  outcome: Outcome | "running" | "aborted";
  complete: boolean;
  no_ai: boolean;
  /** "no_model": no model call on this trace (the user's checkout look, item 6: never null). */
  served: Served;
  sample: false;
  message: string | null;
  answer: string | null;
  steps: LiveStep[];
  guardrails: Guardrail[];
  usage: TraceUsage | null;
  timing: TraceTiming;
}

export interface TracesView {
  /** False when the console has no demo store: nothing is recorded. */
  available: boolean;
  traces: LiveTrace[];
}

/** One streamed event: its trace, and the map step it is, if any. */
export interface StreamItem {
  trace: string;
  seq: number;
  t_ms: number;
  kind: string;
  entry: string;
  step?: TraceStep;
  outcome?: string;
}

export interface StaffViews {
  overview: Overview;
  system: SystemView;
  activity: ActivityView;
  handoffs: HandoffsView;
  orders: OrdersView;
  stock: StockView;
}

export type ViewName = keyof StaffViews;

export type Loaded<T> = { kind: "loading" } | { kind: "ready"; data: T } | { kind: "failed" };

export type Loader = <V extends ViewName>(view: V) => Promise<StaffViews[V] | null>;
