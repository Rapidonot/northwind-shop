// POST /api/chat, read as a stream. EventSource is GET only, so this reads the body with fetch.
import { sessionFetch } from "./session";

export type ErrorCode =
  | "retrieval_failed"
  | "model_unavailable"
  | "replay_miss"
  // H-1: the hosted demo can make no live answer now, and nothing recorded matched.
  | "resting"
  | "internal";

/** A cited source, as the gateway describes it (row #17, SA-02). Title, brand and department come
 * only from trusted sources; a review has its ID and type only. There is no price or stock field. */
export type SourceCard = {
  id: string;
  type: string;
  title?: string;
  brand?: string;
  department?: string;
  /** Row #36, item 2: whether the product has a photo, as the grid's tiles say (product cards). */
  photo?: boolean;
};

export type ChatEvent =
  | { type: "token"; text: string }
  | { type: "reset" }
  | { type: "citations"; sourceIds: string[]; sources: SourceCard[] }
  | { type: "error"; code: ErrorCode }
  // H-1: `code` only from the gateway's hosted refusals (Turnstile, limits), as a known word.
  | { type: "refused"; message: string; code?: RefusalCode }
  // Row #23 (SA-06): the gateway's deterministic trigger read the message as a request for a person.
  // No model saw it; the portal then asks for the handoff itself (`requestHandoff`).
  | { type: "handoff" }
  | { type: "done" };

const GENERIC_REFUSAL = "That message could not be accepted.";

/** H-1: the hosted gateway's refusal codes the chat acts on; any other code is dropped. */
export type RefusalCode = "turnstile_required" | "turnstile_failed" | "session_limit" | "ip_limit";
const REFUSAL_CODES: ReadonlySet<string> = new Set(["turnstile_required", "turnstile_failed", "session_limit", "ip_limit"]);
/** H-1: refusals with the structured envelope: validation (422), hosted check (403), limits (429). */
const REFUSAL_STATUSES: ReadonlySet<number> = new Set([422, 403, 429]);

const CARD_TEXT = ["title", "brand", "department"] as const;

/** A card is kept only with a string `id` and `type`; of the rest, only string fields are copied
 * (row #17, security review L1), so a malformed item can neither crash the chat nor make a card. */
function toCard(item: unknown): SourceCard[] {
  if (typeof item !== "object" || item === null) return [];
  const raw = item as Record<string, unknown>;
  if (typeof raw.id !== "string" || typeof raw.type !== "string") return [];
  const card: SourceCard = { id: raw.id, type: raw.type };
  for (const key of CARD_TEXT) {
    const value = raw[key];
    if (typeof value === "string") card[key] = value;
  }
  if (typeof raw.photo === "boolean") card.photo = raw.photo; // only a boolean, never a URL or text
  return [card];
}

function toEvent(name: string, data: string): ChatEvent | null {
  const body = JSON.parse(data) as Record<string, unknown>;
  switch (name) {
    case "token":
      return { type: "token", text: body.text as string };
    case "reset":
      return { type: "reset" };
    case "citations":
      return {
        type: "citations",
        sourceIds: body.source_ids as string[],
        sources: Array.isArray(body.sources) ? body.sources.flatMap(toCard) : [],
      };
    case "error":
      return { type: "error", code: body.code as ErrorCode };
    case "handoff":
      return { type: "handoff" };
    case "done":
      return { type: "done" };
    default:
      return null;
  }
}

function parseFrame(frame: string): ChatEvent | null {
  let name = "";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (line.startsWith("event:")) name = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  return name && data.length > 0 ? toEvent(name, data.join("\n")) : null;
}

/** Splits off every complete frame; `rest` is the part still waiting for its blank line. */
export function parseFrames(buffer: string): { events: ChatEvent[]; rest: string } {
  const frames = buffer.replaceAll("\r\n", "\n").split("\n\n");
  const rest = frames.pop() ?? "";
  const events = frames.map(parseFrame).filter((event) => event !== null);
  return { events, rest };
}

async function refusal(response: Response): Promise<ChatEvent> {
  try {
    const body = (await response.json()) as { message?: unknown; code?: unknown };
    // Only a string is shown (security review L7): anything else is the fixed text.
    const message = typeof body.message === "string" ? body.message : GENERIC_REFUSAL;
    const code = typeof body.code === "string" && REFUSAL_CODES.has(body.code) ? (body.code as RefusalCode) : undefined;
    return code === undefined ? { type: "refused", message } : { type: "refused", message, code };
  } catch {
    return { type: "refused", message: GENERIC_REFUSAL };
  }
}

/** POST /api/chat. Row #36 PR 2, item 11 (SA-05 partial): `fresh` asks the gateway to drop the
 * exchanges it remembers for this session before the turn; it is sent only as a literal `true`, so
 * any other message's body stays `{"message": …}` exactly. Resolves to whether the gateway took the
 * request (a streamed answer began): a refused or failed request never reached the conversation,
 * so the chat does not count it as a turn the gateway remembers. */
export async function sendMessage(
  message: string,
  onEvent: (event: ChatEvent) => void,
  options: { fresh?: boolean; turnstileToken?: string } = {},
): Promise<boolean> {
  // SA-01: a message sent before the page's first session response waits for it (session.ts).
  // H-1: the Turnstile token, only on a hosted session's first message, as a header.
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (options.turnstileToken !== undefined) headers["X-Turnstile-Token"] = options.turnstileToken;
  const response = await sessionFetch("/api/chat", {
    method: "POST",
    headers,
    body: JSON.stringify(options.fresh === true ? { message, fresh: true } : { message }),
  });
  if (REFUSAL_STATUSES.has(response.status)) {
    onEvent(await refusal(response));
    return false;
  }
  if (!response.ok || !response.body) {
    onEvent({ type: "error", code: "internal" });
    return false;
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let ended = false; // a stream that stops with neither `done` nor `error` is a cut-off answer
  for (;;) {
    const { done, value } = await reader.read();
    if (done) {
      if (!ended) onEvent({ type: "error", code: "internal" });
      return true;
    }
    const { events, rest } = parseFrames(buffer + value);
    buffer = rest;
    for (const event of events) {
      ended ||= event.type === "done" || event.type === "error";
      onEvent(event);
    }
  }
}

/** One turn of the conversation as the shopper saw it, for the handoff summary only (row #23). */
export type HandoffTurn = { role: "shopper" | "assistant"; text: string };

export type HandoffResult =
  | { kind: "queued"; reference: string; repeat?: boolean }
  | { kind: "failed"; message: string; turnsRefused?: boolean; needsCheck?: boolean };

export const HANDOFF_FAILED = "A person can't be reached from here right now. Please try again.";
// Security review L1: the gateway refused the turns themselves (card data across them, say). The
// chat drops them, so "Try again" asks for a person without them and can succeed.
export const HANDOFF_TURNS_REFUSED =
  "Part of this conversation can't be passed on to a person. Try again to ask for a person " +
  "without it.";
// H-1 re-review N11: hosted, the gateway forgot the session's check (a restart, say). The chat
// shows the widget again.
export const HANDOFF_NEEDS_CHECK = "Pass the check again, then ask for a person.";
const REFERENCE = /^H\d{6}$/;

async function refusalCode(response: Response): Promise<string | null> {
  try {
    const body = (await response.json()) as { code?: unknown } | null;
    return body !== null && typeof body === "object" && typeof body.code === "string" ? body.code : null;
  } catch {
    return null;
  }
}

/** POST /api/handoff (row #23, SA-06). Only a well-formed reference counts as queued; anything else
 * is the fixed failure text; a 422 (the turns refused) is its own fixed text. */
export async function requestHandoff(
  turns: HandoffTurn[],
  trigger: "button" | "message",
): Promise<HandoffResult> {
  try {
    const response = await sessionFetch("/api/handoff", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ turns, trigger }),
    });
    if (response.status === 422) {
      return { kind: "failed", message: HANDOFF_TURNS_REFUSED, turnsRefused: turns.length > 0 };
    }
    if (response.status === 403 && (await refusalCode(response)) === "turnstile_required") {
      return { kind: "failed", message: HANDOFF_NEEDS_CHECK, needsCheck: true };
    }
    if (response.status !== 202) return { kind: "failed", message: HANDOFF_FAILED };
    const body = (await response.json()) as { status?: unknown; reference?: unknown; repeat?: unknown };
    if (body.status !== "queued" || typeof body.reference !== "string" || !REFERENCE.test(body.reference)) {
      return { kind: "failed", message: HANDOFF_FAILED };
    }
    // Row #36, item 27: only a literal `true` says the gateway already held this request.
    return { kind: "queued", reference: body.reference, ...(body.repeat === true ? { repeat: true } : {}) };
  } catch {
    return { kind: "failed", message: HANDOFF_FAILED };
  }
}
