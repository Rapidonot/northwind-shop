import { type FormEvent, useEffect, useRef, useState } from "react";
import { AiDisclosure } from "./AiDisclosure";
import { AnswerText, numbering } from "./answerText";
import { mightBeCardData } from "./cardGuard";
import {
  type ChatEvent,
  type ErrorCode,
  type HandoffTurn,
  requestHandoff,
  type SourceCard,
  sendMessage,
} from "./chatStream";
import { HandoffNotice, type HandoffState, type HandoffStatus, NO_STAFF_YET } from "./HandoffNotice";
import { ProductImage } from "./ProductTile";
import { href } from "./router";

const ERROR_TEXT: Record<ErrorCode, string> = {
  retrieval_failed: "Search isn't available right now, so I can't answer that.",
  model_unavailable: "The assistant isn't available right now. Please try again.",
  replay_miss: "This question has no recorded answer yet.",
  internal: "Something went wrong. Please try again.",
};

function errorText(code: ErrorCode): string {
  return Object.hasOwn(ERROR_TEXT, code) ? ERROR_TEXT[code] : ERROR_TEXT.internal;
}

type Turn = { answer: string; sources: string[]; cards: SourceCard[]; notice: string | null };

const EMPTY: Turn = { answer: "", sources: [], cards: [], notice: null };

// Row #17 (SA-02): "every product claim shows a source link". The prompt and the output check put
// an [ID] marker on every product claim. Row #36 (items 1, 2, 4 and 5): each cited marker shows as a
// small number that scrolls the chat to its product card or its source entry, never the address
// (the portal routes on it); a cited product shows once, as a card linking to its page, whichever
// of its variants was cited; the grey list holds only what is not a product. An uncited marker stays
// plain text.
const PRODUCT_TYPES: ReadonlySet<string> = new Set(["product", "variant"]);
const TYPE_LABEL: Record<string, string> = {
  product: "Product",
  variant: "Product option",
  document: "Guide or policy",
  review: "Shopper review",
};
const PRODUCT_ID = /^P\d{4}(?=$|-)/;

/** The product a product or variant ID belongs to (`P0004-RST-REL-M` is `P0004`); any other ID is
 * its own key. */
const sourceKey = (id: string) => PRODUCT_ID.exec(id)?.[0] ?? id;
const elementId = (id: string) => `chat-source-${sourceKey(id)}`;

function scrollToSource(id: string) {
  document.getElementById(elementId(id))?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function ProductCard({ card, number }: { card: SourceCard; number: number }) {
  const detail = [card.brand, card.department].filter(Boolean).join(" · ");
  const product = sourceKey(card.id);
  return (
    <article aria-label={card.title} id={elementId(card.id)} className="chat-card">
      {/* Row #36, item 2 (the user's change at the look): the grid's own image, and its plain box
          when the product has no photo. */}
      <ProductImage id={product} name={card.title ?? product} photo={card.photo === true} size="tile" />
      <div className="chat-card-main">
        {number > 0 && <span className="cite-number">{number}</span>}
        <strong>{card.title}</strong>
        {detail && <span className="muted"> {detail}</span>}{" "}
        <a href={href({ page: "product", id: product })}>View product</a>
      </div>
    </article>
  );
}

function sourceLabel(card: SourceCard | undefined): string | null {
  if (!card) return null;
  const type = Object.hasOwn(TYPE_LABEL, card.type) ? TYPE_LABEL[card.type] : "Source";
  return card.title && card.type !== "review" ? `${type}: ${card.title}` : (type ?? null);
}

function apply(turn: Turn, event: ChatEvent): Turn {
  switch (event.type) {
    case "token":
      return { ...turn, answer: turn.answer + event.text };
    case "reset":
      return { ...turn, answer: "" };
    case "citations":
      return { ...turn, sources: event.sourceIds, cards: event.sources };
    case "error":
      return { ...turn, notice: errorText(event.code) };
    case "refused":
      return { ...turn, notice: event.message };
    case "handoff":
    case "done":
      return turn;
  }
}

export const PRICE_NOTE = "Ask me for a price or stock check: I look them up live.";

// Row #23 (SA-06): the turns a handoff sends, as the shopper saw them; never shown again.
export const MAX_HANDOFF_TURNS = 10;
// Each at most what the gateway takes (`MAX_TURN_CHARS`), or a long answer would make every later
// handoff a refusal no retry could fix (test-writer finding, row #23).
export const MAX_HANDOFF_TURN_CHARS = 2000;

/** `onTurnEnd` (row #16): called when a turn has ended, however it ended, so the cart can be read
 * again. `handoffStatus` (row #23): tells the chat when a person has taken over; by default no one
 * ever does, because no staff side exists yet. `suggestions` (SA-01 PR 2): questions offered as
 * buttons while the chat is empty; a click sends the question exactly as written, as the first
 * message of a fresh conversation. "New conversation" empties the chat again. */
export function Chat({
  onTurnEnd,
  handoffStatus = NO_STAFF_YET,
  suggestions = [],
}: { onTurnEnd?: () => void; handoffStatus?: HandoffStatus; suggestions?: readonly string[] } = {}) {
  const [message, setMessage] = useState("");
  const [asked, setAsked] = useState<string | null>(null);
  const [turn, setTurn] = useState<Turn>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [handoff, setHandoffState] = useState<HandoffState>({ kind: "idle" });
  const handoffNow = useRef<HandoffState>({ kind: "idle" });
  const setHandoff = (next: HandoffState) => {
    handoffNow.current = next;
    setHandoffState(next);
  };
  const history = useRef<HandoffTurn[]>([]);
  const lastTrigger = useRef<"button" | "message">("button");
  const unwatch = useRef<() => void>(() => {});

  useEffect(() => () => unwatch.current(), []);

  function remember(...turns: HandoffTurn[]) {
    const kept = turns
      .filter((t) => t.text !== "")
      .map((t) => ({ ...t, text: t.text.slice(0, MAX_HANDOFF_TURN_CHARS) }));
    history.current = [...history.current, ...kept].slice(-MAX_HANDOFF_TURNS);
  }

  async function startHandoff(trigger: "button" | "message") {
    // Row #36, item 27: a request already with the care team is not announced as a new one.
    const current = handoffNow.current;
    if (trigger === "message" && current.kind === "joined") return; // a person is already here
    if (trigger === "message" && (current.kind === "queued" || current.kind === "already")) {
      setHandoff({ kind: "already", reference: current.reference });
      return;
    }
    lastTrigger.current = trigger;
    setHandoff({ kind: "requesting" });
    const sent = history.current;
    const result = await requestHandoff(sent, trigger);
    if (result.kind === "failed") {
      // Security review L1: drop the refused turns. Only those (re-review N4): a turn remembered
      // while the request was in flight was never part of it.
      if (result.turnsRefused) history.current = history.current.filter((t) => !sent.includes(t));
      setHandoff({ kind: "failed", message: result.message });
      return;
    }
    setHandoff(result.repeat ? { kind: "already", reference: result.reference } : { kind: "queued", reference: result.reference });
    unwatch.current();
    unwatch.current = handoffStatus.watch(result.reference, () =>
      setHandoff({ kind: "joined", reference: result.reference }),
    );
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (message.trim() === "" || busy) return; // as the disabled Send button already says
    // Row #36, item 6: the box is emptied once a question is sent, card data or not.
    const question = message;
    setMessage("");
    await ask(question);
  }

  /** SA-01 PR 2: a fresh conversation, as the recordings were made. Nothing of the last one is kept:
   * the shown turn, the question box and the turns a handoff would send. The gateway keeps no
   * conversation (`/api/chat` takes one message), so this is all a new conversation needs. */
  function newConversation() {
    unwatch.current();
    unwatch.current = () => {};
    history.current = [];
    setHandoff({ kind: "idle" });
    setMessage("");
    setAsked(null);
    setTurn(EMPTY);
  }

  async function suggest(question: string) {
    newConversation();
    await ask(question);
  }

  async function ask(question: string) {
    setBusy(true);
    setTurn(EMPTY);
    // Shown back only if it can't be card data; a refused message is dropped from the screen too.
    setAsked(mightBeCardData(question) ? null : question);
    let shown = "";
    let refused = false;
    let handedOff = false;
    try {
      await sendMessage(question, (chatEvent) => {
        if (chatEvent.type === "token") shown += chatEvent.text;
        else if (chatEvent.type === "reset") shown = "";
        else if (chatEvent.type === "refused") refused = true;
        else if (chatEvent.type === "handoff") handedOff = true;
        setTurn((current) => apply(current, chatEvent));
      });
    } catch {
      setTurn((current) => apply(current, { type: "error", code: "internal" }));
    } finally {
      // A refused message was never sent, so it is never part of a handoff either (hard rule 1).
      if (refused) setAsked(null);
      else remember({ role: "shopper", text: question }, { role: "assistant", text: shown });
      setBusy(false);
      onTurnEnd?.();
    }
    if (handedOff) await startHandoff("message");
  }

  const handoffOpen =
    handoff.kind === "requesting" || handoff.kind === "queued" || handoff.kind === "joined" || handoff.kind === "already";

  // Only a cited source gets a card or an entry. A product shows once, as its first cited card.
  const cited = new Set(turn.sources);
  const cards = new Map(
    turn.cards.filter((card) => cited.has(card.id)).map((card) => [card.id, card]),
  );
  const products = [
    ...new Map(
      [...cards.values()]
        // Only a real product or variant ID makes a card, and so a link to a product page.
        .filter((card) => PRODUCT_TYPES.has(card.type) && card.title && PRODUCT_ID.test(card.id))
        .map((card) => [sourceKey(card.id), card] as const)
        .reverse(),
    ).values(),
  ].reverse();
  // A product shown as a card is not listed again; one with no card (an older gateway, a malformed
  // entry) stays in the list, so every cited source is still reachable.
  const carded = new Set(products.map((card) => sourceKey(card.id)));
  const others = turn.sources.filter((id) => !carded.has(sourceKey(id)));
  const number = numbering(turn.answer, cited, sourceKey);

  // SA-01 PR 2 (look round 1): the suggestions show only while the chat is empty. "New
  // conversation" empties it again, so a recorded question is always a fresh conversation's first.
  const empty = asked === null && turn.answer === "" && turn.notice === null && handoff.kind === "idle" && !busy;
  const answered = turn.answer !== "" || products.length > 0 || turn.sources.length > 0;

  return (
    <section aria-label="Chat" className="chat" aria-busy={busy}>
      <div className="chat-intro">
        <AiDisclosure />
        {/* Row #12 (RAG-09): the assistant looks up price and stock live, through its catalog tools. */}
        <p className="chat-note">{PRICE_NOTE}</p>
      </div>
      <div className="chat-messages">
        {asked !== null && (
          <p className="chat-asked" aria-label="Your message">
            {asked}
          </p>
        )}
        <div className={answered ? "chat-answer" : "chat-answer is-empty"}>
          <div data-testid="answer" className="chat-text" aria-live="polite">
            <AnswerText text={turn.answer} citations={{ cited, number, onCite: scrollToSource }} />
          </div>
          {products.length > 0 && (
            <div role="group" aria-label="Products" className="chat-products">
              {products.map((card) => (
                <ProductCard key={sourceKey(card.id)} card={card} number={number(card.id)} />
              ))}
            </div>
          )}
          {others.length > 0 && (
            <ul aria-label="Sources" className="chat-sources">
              {others.map((sourceId) => {
                const label = sourceLabel(cards.get(sourceId));
                const n = number(sourceId);
                return (
                  <li key={sourceId} id={elementId(sourceId)}>
                    {n > 0 && <span className="cite-number">{n}</span>}
                    <span>{label ?? sourceId}</span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        {turn.notice && (
          <p role="alert" className="chat-notice">
            {turn.notice}
          </p>
        )}
        <div className="chat-handoff">
          <HandoffNotice state={handoff} onRetry={() => void startHandoff(lastTrigger.current)} />
        </div>
      </div>
      <div className="chat-bottom">
        {empty && suggestions.length > 0 && (
          <div className="chat-suggestions" role="group" aria-label="Suggested questions">
            {suggestions.map((question) => (
              <button
                key={question}
                type="button"
                className="btn btn-outline suggestion"
                disabled={busy || handoffOpen}
                onClick={() => void suggest(question)}
              >
                {question}
              </button>
            ))}
          </div>
        )}
        {!empty && suggestions.length > 0 && (
          <button type="button" className="btn btn-outline chat-new" disabled={busy} onClick={newConversation}>
            New conversation
          </button>
        )}
        <form className="chat-form" onSubmit={(event) => void submit(event)}>
          <label className="chat-field">
            <span className="visually-hidden">Your question</span>
            <input
              value={message}
              placeholder="Ask about shells, sizing or care…"
              onChange={(event) => setMessage(event.target.value)}
            />
          </label>
          <button type="submit" className="btn btn-short chat-send" disabled={busy || message.trim() === ""}>
            Send
          </button>
        </form>
        <button
          type="button"
          className="btn btn-outline chat-talk"
          disabled={handoffOpen}
          onClick={() => void startHandoff("button")}
        >
          Talk to a person
        </button>
      </div>
    </section>
  );
}
