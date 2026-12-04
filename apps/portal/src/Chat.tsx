import { type FormEvent, Fragment, useEffect, useRef, useState } from "react";
import { AiDisclosure } from "./AiDisclosure";
import { useDemoNotice } from "./demoNotice";
import { useDemoStatus } from "./demoStatus";
import { TurnstileCheck } from "./TurnstileCheck";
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
import { useStickToLatest } from "./stickToLatest";

const ERROR_TEXT: Record<ErrorCode, string> = {
  retrieval_failed: "Search isn't available right now, so I can't answer that.",
  model_unavailable: "The assistant isn't available right now. Please try again.",
  replay_miss: "This question has no recorded answer yet.",
  resting:
    "The live demo is resting, and this question has no recorded answer. Try one of the suggested questions.",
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
/** Row #36 PR 2, item 11: anchors are per turn, so a citation scrolls to its own turn's card or
 * entry, and no two turns on screen share an element ID. */
const elementId = (serial: number, id: string) => `chat-source-${serial}-${sourceKey(id)}`;

function ProductCard({ card, number, anchor }: { card: SourceCard; number: number; anchor: string }) {
  const detail = [card.brand, card.department].filter(Boolean).join(" · ");
  const product = sourceKey(card.id);
  return (
    <article aria-label={card.title} id={anchor} className="chat-card">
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

/** A turn on screen. `asked` is null for a message that might be card data, or was refused
 * (hard rule 1: never shown back). `accepted`: the gateway took the request, so it may remember it;
 * a refused or failed request never reached the conversation. */
type Shown = { serial: number; asked: string | null; turn: Turn; accepted: boolean };

const holdsSomething = (shown: Shown) =>
  shown.asked !== null || shown.turn.answer !== "" || shown.turn.notice !== null || shown.turn.sources.length > 0;

/** One turn's question, checked answer, product cards and source list. Only the latest turn keeps
 * the labels, test ID and live region a single turn always had; an earlier one is labelled as such,
 * so nothing on screen is announced or named twice. */
function TurnView({ shown, latest }: { shown: Shown; latest: boolean }) {
  const { serial, asked, turn } = shown;
  const anchor = (id: string) => elementId(serial, id);
  const onCite = (id: string) =>
    document.getElementById(anchor(id))?.scrollIntoView({ block: "nearest", behavior: "smooth" });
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
  const answered = turn.answer !== "" || products.length > 0 || turn.sources.length > 0;
  return (
    <div className="chat-turn" data-turn={holdsSomething(shown) ? serial : undefined}>
      {asked !== null && (
        <p className="chat-asked" aria-label={latest ? "Your message" : "Your earlier message"}>
          {asked}
        </p>
      )}
      <div className={answered ? "chat-answer" : "chat-answer is-empty"}>
        <div
          data-testid={latest ? "answer" : "earlier-answer"}
          className="chat-text"
          aria-live={latest ? "polite" : undefined}
        >
          <AnswerText text={turn.answer} citations={{ cited, number, onCite }} />
        </div>
        {products.length > 0 && (
          <div role="group" aria-label={latest ? "Products" : "Earlier product cards"} className="chat-products">
            {products.map((card) => (
              <ProductCard key={sourceKey(card.id)} card={card} number={number(card.id)} anchor={anchor(card.id)} />
            ))}
          </div>
        )}
        {others.length > 0 && (
          <ul aria-label={latest ? "Sources" : "Earlier source list"} className="chat-sources">
            {others.map((sourceId) => {
              const label = sourceLabel(cards.get(sourceId));
              const n = number(sourceId);
              return (
                <li key={sourceId} id={anchor(sourceId)}>
                  {n > 0 && <span className="cite-number">{n}</span>}
                  <span>{label ?? sourceId}</span>
                </li>
              );
            })}
          </ul>
        )}
      </div>
      {turn.notice && (
        <p role={latest ? "alert" : undefined} className="chat-notice">
          {turn.notice}
        </p>
      )}
    </div>
  );
}

// Row #23 (SA-06): the turns a handoff sends, as the shopper saw them; never shown again.
export const MAX_HANDOFF_TURNS = 10;
// Each at most what the gateway takes (`MAX_TURN_CHARS`), or a long answer would make every later
// handoff a refusal no retry could fix (test-writer finding, row #23).
export const MAX_HANDOFF_TURN_CHARS = 2000;
// Row #36 PR 2, item 11 (SA-05 partial): the turns the chat keeps on screen, the latest included;
// the same number a handoff sends. The gateway remembers fewer (the last 3 exchanges).
export const MAX_SCREEN_TURNS = MAX_HANDOFF_TURNS;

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
  // OPS-1 part 2: shown exactly when the gateway keeps chat text for the demo staff console.
  const demoNotice = useDemoNotice();
  // H-1: the hosted demo's status. Hosted, a session's first message needs a Turnstile token;
  // `checked` is set once the gateway has taken a message from this page's session.
  const demoStatus = useDemoStatus();
  const [checkToken, setCheckToken] = useState<string | null>(null);
  const [checked, setChecked] = useState(false);
  const [checkRound, setCheckRound] = useState(0);
  const needsCheck = demoStatus.hosted && !checked;
  const waitingForCheck = needsCheck && checkToken === null;
  const [asked, setAsked] = useState<string | null>(null);
  const [turn, setTurn] = useState<Turn>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [handoff, setHandoffState] = useState<HandoffState>({ kind: "idle" });
  // Row #36 PR 2, item 11: the turns before the latest, oldest first, and the latest's serial.
  const [earlier, setEarlier] = useState<Shown[]>([]);
  const [serial, setSerial] = useState(0);
  // The serial of the turn the handoff notice sits under; 0 is above every turn.
  const [handoffAfter, setHandoffAfter] = useState<number | null>(null);
  const handoffNow = useRef<HandoffState>({ kind: "idle" });
  const setHandoff = (next: HandoffState) => {
    handoffNow.current = next;
    setHandoffState(next);
  };
  const history = useRef<HandoffTurn[]>([]);
  const lastTrigger = useRef<"button" | "message">("button");
  const unwatch = useRef<() => void>(() => {});
  // What is on screen now, read synchronously: a suggestion empties the chat and asks in one go.
  const earlierNow = useRef<Shown[]>([]);
  const latest = useRef<Shown>({ serial: 0, asked: null, turn: EMPTY, accepted: false });
  const nextSerial = useRef(1);

  useEffect(() => () => unwatch.current(), []);

  function remember(...turns: HandoffTurn[]) {
    const kept = turns
      .filter((t) => t.text !== "")
      .map((t) => ({ ...t, text: t.text.slice(0, MAX_HANDOFF_TURN_CHARS) }));
    history.current = [...history.current, ...kept].slice(-MAX_HANDOFF_TURNS);
  }

  /** The turn a handoff started now sits under: the latest, or the last earlier one. */
  function lastShownSerial(): number {
    if (holdsSomething(latest.current)) return latest.current.serial;
    return earlierNow.current.at(-1)?.serial ?? 0;
  }

  async function startHandoff(trigger: "button" | "message") {
    // Row #36, item 27: a request already with the care team is not announced as a new one.
    const current = handoffNow.current;
    if (trigger === "message" && current.kind === "joined") return; // a person is already here
    if (trigger === "message" && (current.kind === "queued" || current.kind === "already")) {
      setHandoffAfter(lastShownSerial());
      setHandoff({ kind: "already", reference: current.reference });
      return;
    }
    lastTrigger.current = trigger;
    setHandoffAfter(lastShownSerial());
    setHandoff({ kind: "requesting" });
    const sent = history.current;
    const result = await requestHandoff(sent, trigger);
    if (result.kind === "failed") {
      // Security review L1: drop the refused turns. Only those (re-review N4): a turn remembered
      // while the request was in flight was never part of it.
      if (result.turnsRefused) history.current = history.current.filter((t) => !sent.includes(t));
      if (result.needsCheck) {
        // H-1 re-review N11: the gateway no longer knows this session as checked. A fresh widget.
        setChecked(false);
        setCheckToken(null);
        setCheckRound((round) => round + 1);
      }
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
    if (message.trim() === "" || busy || waitingForCheck) return; // as the disabled Send button already says
    // Row #36, item 6: the box is emptied once a question is sent, card data or not.
    const question = message;
    setMessage("");
    await ask(question);
  }

  /** SA-01 PR 2: a fresh conversation, as the recordings were made. Nothing of the last one is kept:
   * the turns on screen, the question box and the turns a handoff would send. Row #36 PR 2, item
   * 11: with the screen empty, the next message is sent `fresh`, so the gateway forgets the
   * session's exchanges too. */
  function newConversation() {
    unwatch.current();
    unwatch.current = () => {};
    history.current = [];
    setHandoff({ kind: "idle" });
    setHandoffAfter(null);
    setMessage("");
    earlierNow.current = [];
    setEarlier([]);
    latest.current = { serial: nextSerial.current++, asked: null, turn: EMPTY, accepted: false };
    setSerial(latest.current.serial);
    setAsked(null);
    setTurn(EMPTY);
  }

  async function suggest(question: string) {
    newConversation();
    await ask(question);
  }

  async function ask(question: string) {
    setBusy(true);
    // Row #36 PR 2, item 11: the turn on screen joins the earlier ones, at most MAX_SCREEN_TURNS in
    // all, the oldest dropped first.
    const kept = holdsSomething(latest.current) ? [...earlierNow.current, latest.current] : earlierNow.current;
    earlierNow.current = kept.slice(-(MAX_SCREEN_TURNS - 1));
    setEarlier(earlierNow.current);
    // Fresh when no turn on screen reached the gateway's conversation: first load, a reload, New
    // conversation, a suggestion, or only refused messages so far.
    const fresh = !earlierNow.current.some((shown) => shown.accepted);
    // Shown back only if it can't be card data; a refused message is dropped from the screen too.
    const now: Shown = {
      serial: nextSerial.current++,
      asked: mightBeCardData(question) ? null : question,
      turn: EMPTY,
      accepted: false,
    };
    latest.current = now;
    setSerial(now.serial);
    setAsked(now.asked);
    setTurn(EMPTY);
    let shown = "";
    let refused = false;
    let handedOff = false;
    let checkAgain = false;
    const token = needsCheck && checkToken !== null ? checkToken : undefined;
    if (token !== undefined) setCheckToken(null); // one use only
    const show = (chatEvent: ChatEvent) => {
      now.turn = apply(now.turn, chatEvent);
      setTurn(now.turn);
    };
    try {
      now.accepted = await sendMessage(
        question,
        (chatEvent) => {
          if (chatEvent.type === "token") shown += chatEvent.text;
          else if (chatEvent.type === "reset") shown = "";
          else if (chatEvent.type === "refused") {
            refused = true;
            checkAgain ||= chatEvent.code === "turnstile_required" || chatEvent.code === "turnstile_failed";
          }
          else if (chatEvent.type === "handoff") handedOff = true;
          show(chatEvent);
        },
        token === undefined ? { fresh } : { fresh, turnstileToken: token },
      );
      if (now.accepted) setChecked(true);
    } catch {
      show({ type: "error", code: "internal" });
    } finally {
      // A refused message was never sent, so it is never part of a handoff either (hard rule 1).
      if (checkAgain) {
        // H-1: a fresh widget for a fresh token.
        setChecked(false);
        setCheckRound((round) => round + 1);
      }
      if (refused) {
        now.asked = null;
        setAsked(null);
      } else remember({ role: "shopper", text: question }, { role: "assistant", text: shown });
      setBusy(false);
      onTurnEnd?.();
    }
    if (handedOff) await startHandoff("message");
  }

  const handoffOpen =
    handoff.kind === "requesting" || handoff.kind === "queued" || handoff.kind === "joined" || handoff.kind === "already";

  const current: Shown = { serial, asked, turn, accepted: false };
  // SA-01 PR 2 (look round 1): the suggestions show only while the chat is empty. "New
  // conversation" empties it again, so a recorded question is always a fresh conversation's first.
  const empty =
    earlier.length === 0 && asked === null && turn.answer === "" && turn.notice === null && handoff.kind === "idle" && !busy;

  // Row #36 PR 2, item 11: the handoff notice stays under the turn that started it, and later turns
  // go below it. Above every turn when it started before any, or when that turn has left the screen;
  // under the latest when nothing placed it yet (as before).
  const onScreen = [...earlier.map((shown) => shown.serial), ...(holdsSomething(current) ? [serial] : [])];
  const noticeAt = handoffAfter === null ? "latest" : onScreen.includes(handoffAfter) ? handoffAfter : 0;
  const notice = (
    <div className="chat-handoff">
      <HandoffNotice state={handoff} onRetry={() => void startHandoff(lastTrigger.current)} />
    </div>
  );
  // Row #36 PR 2 (the user, 2026-11-29): new content keeps the chat at its latest, while the
  // shopper is at or near the bottom; scrolled up, they stay put and can jump back.
  const version = [
    earlier.length,
    serial,
    turn.answer.length,
    turn.cards.length,
    turn.sources.length,
    turn.notice === null ? "" : "notice",
    handoff.kind,
    asked === null ? "" : "asked",
  ].join(":");
  const { ref: latestRef, onScroll: onLatestScroll, away, jump: jumpToLatest } = useStickToLatest(version);

  return (
    <section aria-label="Chat" className="chat" aria-busy={busy}>
      <div className="chat-intro">
        <AiDisclosure />
        {/* Row #12 (RAG-09): the assistant looks up price and stock live, through its catalog tools. */}
        <p className="chat-note">{PRICE_NOTE}</p>
      </div>
      <div className="chat-messages" ref={latestRef} onScroll={onLatestScroll}>
        {noticeAt === 0 && notice}
        {earlier.map((shown) => (
          <Fragment key={shown.serial}>
            <TurnView shown={shown} latest={false} />
            {noticeAt === shown.serial && notice}
          </Fragment>
        ))}
        <TurnView key={serial} shown={current} latest />
        {(noticeAt === "latest" || (noticeAt === serial && noticeAt !== 0)) && notice}
      </div>
      {away && (
        <button type="button" className="btn btn-outline chat-jump" onClick={jumpToLatest}>
          Jump to latest
        </button>
      )}
      <div className="chat-bottom">
        {empty && suggestions.length > 0 && (
          <div className="chat-suggestions" role="group" aria-label="Suggested questions">
            {suggestions.map((question) => (
              <button
                key={question}
                type="button"
                className="btn btn-outline suggestion"
                disabled={busy || handoffOpen || waitingForCheck}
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
        {demoStatus.hosted && !demoStatus.live && (
          <p className="chat-resting" role="status">
            The live demo is resting. The suggested questions still have recorded answers.
          </p>
        )}
        {needsCheck && demoStatus.siteKey !== null && (
          <TurnstileCheck key={checkRound} siteKey={demoStatus.siteKey} onToken={setCheckToken} />
        )}
        {demoNotice !== null && (
          <p className="chat-demo-notice" role="note" aria-label="Public demo notice">
            {demoNotice}
          </p>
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
          <button
            type="submit"
            className="btn btn-short chat-send"
            disabled={busy || message.trim() === "" || waitingForCheck}
          >
            Send
          </button>
        </form>
        <button
          type="button"
          className="btn btn-outline chat-talk"
          // H-1: hosted, a person is asked for only from a session that passed the check (the
          // gateway refuses the handoff otherwise), so after a first accepted message.
          disabled={handoffOpen || needsCheck}
          onClick={() => void startHandoff("button")}
        >
          Talk to a person
        </button>
      </div>
    </section>
  );
}
