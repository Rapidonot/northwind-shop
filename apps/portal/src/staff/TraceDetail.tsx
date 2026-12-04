// OPS-1 part 2 (decision 0029): one trace, inspected, in the layout of docs/design/staff/part2-mockup
// (03-08; the layout only, every value is the trace's own). A header ("← All traces", kind · steps,
// the question, the trace's source or Sample with its outcome), then tabs: Steps, Guardrails (n), Cost &
// speed ("Why this answer" was removed by the user's decision, 2026-12-03: it showed only the first
// search, which misrepresents list and price answers). The player bar sits under the map (`PlayerBar`, 04), so the map and the player
// stay on screen together while a trace plays. Every figure is the gateway's; nothing is computed here
// but counts and sums of what is shown. Text only: nothing renders HTML from data.
import { useState } from "react";
import { duration, usd } from "./format";
import { OutcomePill, SampleBadge } from "./parts";
import { type Playback, SPEEDS } from "./playback";
import type { Guardrail, GuardrailState, LiveStep, LiveTrace, MapNode, SampleTrace, Served, StepStatus, TraceStep } from "./types";

export const STATE_LABEL: Record<GuardrailState, string> = {
  fired: "Fired",
  passed: "Passed",
  didnt_run: "Didn't run",
  not_reported: "Not reported",
};

const STATE_ORDER: GuardrailState[] = ["passed", "fired", "didnt_run", "not_reported"];

/** How many guardrails an item stands for: a grouped line counts each of its members. */
export function guardrailCount(items: Guardrail[]): number {
  return items.reduce((n, g) => n + (g.members?.length ?? 1), 0);
}

const STATUS_LABEL: Record<Exclude<StepStatus, "ok">, string> = {
  failed: "Failed",
  escalated: "Escalated",
  stopped: "Stopped",
};

const KIND_CHIP: Partial<Record<MapNode["kind"], string>> = { mcp: "MCP", code: "Code", fake: "Fake", entry: "Entry point", end: "End" };

/** The map box each guardrail runs in, so playback can light its entry when that box is reached.
 * The card check runs where the request enters, so it follows the trace's entry point. */
export function guardrailNode(key: string, entry: string): string | null {
  if (key === "card") return entry;
  if (key.startsWith("check:")) return "output-check";
  const nodes: Record<string, string> = {
    handoff_trigger: "handoff-trigger",
    query_understanding: "query-understanding",
    source_labels: "northwind-rag",
    rag_filters: "northwind-rag",
    tool_scoping: "shopper-assistant",
    classifier: "shopper-assistant",
  };
  return nodes[key] ?? null;
}

function isLive(trace: LiveTrace | SampleTrace): trace is LiveTrace {
  return trace.sample === false;
}

const title = (byId: Map<string, MapNode>, node: string) => byId.get(node)?.title ?? node;

/** "Model call · 2.8 s · answered": the label, the step's real duration when the gateway sent one,
 * then its detail (the user's replay look, 2026-12-03). */
export function stepText(step: TraceStep | LiveStep): string {
  const took = "duration_ms" in step && typeof step.duration_ms === "number" ? ` · ${duration(step.duration_ms)}` : "";
  const detail = "detail" in step && step.detail ? ` · ${step.detail}` : "";
  return `${step.label}${took}${detail}`;
}

function StepStatusPill({ step }: { step: TraceStep | LiveStep }) {
  if (!("status" in step) || step.status === "ok") return null;
  return <span className={`pill step-status step-status-${step.status}`}>{STATUS_LABEL[step.status]}</span>;
}

export function LiveOutcome({ trace }: { trace: LiveTrace }) {
  if (trace.outcome === "running" || trace.outcome === "aborted") return <span className="pill">{trace.outcome}</span>;
  return <OutcomePill outcome={trace.outcome} />;
}

// ---- the player bar, under the map (04) -----------------------------------------------------------

function BoxDetails({ node, step, onDismiss }: { node: MapNode | undefined; step: TraceStep | LiveStep | undefined; onDismiss: () => void }) {
  const chips = node ? [...node.models.map((m) => `AI · ${m}`), ...(KIND_CHIP[node.kind] ? [KIND_CHIP[node.kind]!] : [])] : [];
  return (
    <div className="player-box">
      {node && step ? (
        <>
          <b>{node.title}</b>
          {chips.map((chip) => (
            <span key={chip} className="tag player-chip">
              {chip}
            </span>
          ))}
          {node.subtitle && <span className="muted">{node.subtitle}</span>}
          <span className="player-step-text">{stepText(step)}</span>
          <StepStatusPill step={step} />
        </>
      ) : (
        <span className="muted">Press Play, or pick a step, to follow this trace on the map.</span>
      )}
      <button type="button" className="link-button player-dismiss" onClick={onDismiss}>
        Dismiss
      </button>
    </div>
  );
}

export function PlayerBar({
  steps,
  playback,
  byId,
  onDismiss,
  onPlay,
}: {
  steps: (TraceStep | LiveStep)[];
  playback: Playback;
  byId: Map<string, MapNode>;
  onDismiss: () => void;
  onPlay?: () => void;
}) {
  const { position, playing, speed } = playback;
  const current = position >= 0 ? steps[position] : undefined;
  const play = () => {
    onPlay?.();
    playback.play();
  };
  return (
    <div className="player">
      <BoxDetails node={current ? byId.get(current.node) : undefined} step={current} onDismiss={onDismiss} />
      <div className="playback" role="group" aria-label="Replay">
        <div className="player-buttons">
          {playing ? (
            <button type="button" className="btn" onClick={playback.pause}>
              ❚❚ Pause
            </button>
          ) : (
            <button type="button" className="btn" onClick={play} disabled={steps.length === 0}>
              ▶ Play
            </button>
          )}
          <span className="btn-pair">
            <button type="button" className="btn btn-outline" onClick={playback.back} disabled={position <= 0} aria-label="Step back">
              ◀ Step
            </button>
            <button type="button" className="btn btn-outline" onClick={playback.forward} disabled={position >= steps.length - 1} aria-label="Step forward">
              Step ▶
            </button>
          </span>
          <div className="segmented" role="group" aria-label="Speed">
            {SPEEDS.map((s) => (
              <button key={s} type="button" aria-pressed={s === speed} onClick={() => playback.setSpeed(s)}>
                {s}×
              </button>
            ))}
          </div>
        </div>
        <div className="player-progress">
          <ol className="step-dots" aria-label="Steps">
            {steps.map((step, i) => (
              <li key={i}>
                <button
                  type="button"
                  className={i === position ? "step-dot is-current" : i < position ? "step-dot is-done" : "step-dot"}
                  aria-label={`Step ${i + 1}: ${title(byId, step.node)}`}
                  aria-current={i === position ? "step" : undefined}
                  onClick={() => playback.goTo(i)}
                />
              </li>
            ))}
          </ol>
          <span className="mono" aria-live="polite">
            {current ? `Step ${position + 1} of ${steps.length} · ${title(byId, current.node)}` : `Ready · ${steps.length} steps`}
          </span>
        </div>
      </div>
    </div>
  );
}

// ---- the tabs -------------------------------------------------------------------------------------

export function StepList({ steps, position, byId, onPick }: { steps: (TraceStep | LiveStep)[]; position: number; byId: Map<string, MapNode>; onPick: (index: number) => void }) {
  return (
    <ol className="step-cards">
      {steps.map((step, index) => {
        const state = index === position ? " is-current" : index > position ? " is-ahead" : "";
        const failed = "status" in step && step.status !== "ok" ? ` is-${step.status}` : "";
        return (
          <li key={`${step.node}-${index}`} className={`trace-step step-card${state}${failed}`} aria-current={index === position ? "step" : undefined}>
            <button type="button" className="step-card-button" onClick={() => onPick(index)}>
              <span className="step-card-head">
                <span className="step-num mono">{index + 1}.</span>
                <span className="trace-step-node">{title(byId, step.node)}</span>
                <StepStatusPill step={step} />
                {index === position && <span className="step-active">Active</span>}
              </span>
              <span className="trace-step-label">{stepText(step)}</span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

function Chips({ items }: { items: Guardrail[] }) {
  const counts = STATE_ORDER.map((state) => [state, guardrailCount(items.filter((g) => g.state === state))] as const).filter(([, n]) => n > 0);
  return (
    <p className="guardrail-chips" aria-label="Guardrail summary">
      {counts.map(([state, n]) => (
        <span key={state} className={`pill guardrail-state-${state}`}>
          {n} {STATE_LABEL[state]}
        </span>
      ))}
    </p>
  );
}

export function Guardrails({ items, entry, activeNode, byId }: { items: Guardrail[]; entry: string; activeNode: string | null; byId: Map<string, MapNode> }) {
  return (
    <section className="trace-panel" aria-label="Guardrails">
      <Chips items={items} />
      <p className="muted">
        The guardrails that apply to this kind of request. Each state is what the guardrail itself reported. Didn't run: it could not run on this request. Not reported: it should have reported and didn't. Never passed without a report.
      </p>
      <ul className="guardrail-list">
        {items.map((item) => {
          const node = guardrailNode(item.key, entry);
          const active = activeNode !== null && node === activeNode;
          if (item.members) {
            return (
              <li key={item.key} className={`guardrail guardrail-group guardrail-${item.state}`}>
                <details>
                  <summary>
                    <span className="guardrail-name">{item.name}</span>
                    <span className={`pill guardrail-state guardrail-state-${item.state}`}>
                      {STATE_LABEL[item.state]} · {item.members.length}
                    </span>
                    <span className="guardrail-detail muted">{item.detail}</span>
                  </summary>
                  <ul className="guardrail-members">
                    {item.members.map((member) => (
                      <li key={member.key}>{member.name}</li>
                    ))}
                  </ul>
                </details>
              </li>
            );
          }
          return (
            <li key={item.key} className={`guardrail guardrail-${item.state}${active ? " is-current" : ""}`} aria-current={active ? "step" : undefined}>
              <span className="guardrail-name">{item.name}</span>
              <span className={`pill guardrail-state guardrail-state-${item.state}`}>
                {STATE_LABEL[item.state]}
                {item.state === "fired" && item.count > 1 ? ` ×${item.count}` : ""}
              </span>
              <span className="guardrail-detail muted">{[node ? title(byId, node) : null, item.detail || null].filter(Boolean).join(" · ")}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <div className="cost-tile">
      <span className="muted">{label}</span>
      <b className="mono">{value}</b>
    </div>
  );
}

/** A token count; "not reported" when the call did not report it (never NaN or a crash). */
function tokens(n: number | null | undefined): string {
  return typeof n === "number" && Number.isFinite(n) ? n.toLocaleString("en-US") : "not reported";
}

// The user's live look (2026-12-03), item 1: every label comes from the trace's own `served`.
export const SERVED_BADGE: Record<Served, string> = { live: "Live", replay: "Replay", unknown: "Live or replay: not known", no_model: "No model call" };
const COST_LABEL: Record<Served, string> = { live: "Live cost", replay: "Recorded cost", unknown: "Cost", no_model: "Cost" };
const TIMING_LABEL: Record<Served, string> = { live: "Live timing", replay: "Replay timing", unknown: "Timing", no_model: "Timing" };
const COST_NOTE: Record<Served, string> = {
  no_model: "No model call on this request.",
  live: "Live calls: what they spent. In dev-scratch every call goes through the runner, so live timing includes the runner's buffering.",
  replay: "The recorded calls' own figures; replay spends nothing. Replay timing is the replay's, not a live model's speed.",
  unknown: "The proxy did not say whether these calls were live or replayed, so these figures are labelled neither.",
};

/** The list's note on how its traces' model calls were served: never a replay claim over a live
 * trace. Empty when no trace in the list made a model call. */
export function servedNote(traces: LiveTrace[]): string {
  const modes = new Set(traces.map((t) => t.served).filter((s) => s !== "no_model"));
  if (modes.size === 0) return "";
  if (modes.size > 1) return "These traces' model calls were not all served the same way (some live and some replayed, or not known): each trace's Cost & speed says which.";
  const [only] = [...modes];
  if (only === "replay") return "Model calls are replayed from recordings: cost is the recorded cost and times are replay timing.";
  if (only === "live") return "Model calls here are live: cost is what they spent, and times include the dev-scratch runner's buffering.";
  return "Not known whether these model calls were live or replayed.";
}

export function CostAndSpeed({ trace }: { trace: LiveTrace }) {
  const { usage, timing } = trace;
  return (
    <section className="trace-panel" aria-label="Cost and speed">
      <div className="cost-tiles">
        {usage === null ? (
          <p className="muted cost-none">
            {trace.no_ai ? "No model call on this request: no cost." : "Not reported: the model calls on this path do not report their cost to the trace yet."}
          </p>
        ) : (
          <>
            <Tile label={COST_LABEL[trace.served]} value={usd(usage.cost_usd)} />
            <Tile label="Prompt cache hit rate" value={usage.cache_hit_rate == null ? "not reported" : `${Math.round(usage.cache_hit_rate * 100)}%`} />
          </>
        )}
        <div className="cost-tile cost-tile-wide">
          <span className="muted">{TIMING_LABEL[trace.served]}</span>
          <b className="mono">
            first word {duration(timing.first_word_ms)} · total {duration(timing.total_ms)}
          </b>
        </div>
      </div>
      {usage !== null && (
        <>
          <p className="muted">{COST_NOTE[trace.served]}</p>
          <table className="cost-table">
            <thead>
              <tr>
                <th scope="col">Call</th>
                <th scope="col">Model</th>
                <th scope="col" className="num">
                  Input (uncached)
                </th>
                <th scope="col" className="num">
                  Cache R/W
                </th>
                <th scope="col" className="num">
                  Output
                </th>
                <th scope="col" className="num">
                  Cost
                </th>
              </tr>
            </thead>
            <tbody>
              {usage.calls.map((call, i) => (
                <tr key={i}>
                  <td>{call.label}</td>
                  <td title={call.model_id || undefined}>{call.model || "unknown"}</td>
                  <td className="num mono">{tokens(call.input_tokens)}</td>
                  <td className="num mono">
                    {tokens(call.cache_read_tokens)}/{tokens(call.cache_write_tokens)}
                  </td>
                  <td className="num mono">{tokens(call.output_tokens)}</td>
                  <td className="num mono">
                    <b>{usd(call.cost_usd)}</b>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

// ---- the detail -----------------------------------------------------------------------------------

type Tab = "steps" | "guardrails" | "cost";

function tabsFor(trace: LiveTrace | SampleTrace): { id: Tab; label: string }[] {
  if (!isLive(trace)) return [{ id: "steps", label: "Steps" }];
  return [
    { id: "steps", label: "Steps" },
    { id: "guardrails", label: `Guardrails (${guardrailCount(trace.guardrails)})` },
    { id: "cost", label: "Cost & speed" },
  ];
}

export function TraceDetail({
  trace,
  playback,
  byId,
  onBack,
}: {
  trace: LiveTrace | SampleTrace;
  playback: Playback;
  byId: Map<string, MapNode>;
  onBack: () => void;
}) {
  const [tab, setTab] = useState<Tab>("steps");
  const tabs = tabsFor(trace);
  const shown = tabs.some((t) => t.id === tab) ? tab : "steps";
  const activeNode = playback.position >= 0 ? (trace.steps[playback.position]?.node ?? null) : null;
  const meta = [trace.kind, ...trace.refs, `${trace.steps.length} steps`].join(" · ");
  return (
    <div className="trace-detail">
      <div className="trace-detail-head">
        <button type="button" className="link-button" onClick={onBack}>
          ← All traces
        </button>
        <span className="trace-pills">
          {trace.no_ai && <span className="pill pill-strong">No AI on this path</span>}
          {isLive(trace) ? (
            <>
              <span className="trace-source mono">{SERVED_BADGE[trace.served]}</span>
              <LiveOutcome trace={trace} />
            </>
          ) : (
            <>
              <SampleBadge />
              <OutcomePill outcome={trace.outcome} />
            </>
          )}
        </span>
      </div>
      <p className="trace-meta">{meta}</p>
      <h3 className="trace-question">{trace.title}</h3>
      {isLive(trace) && trace.outcome === "running" && <p className="muted">Still running.</p>}
      {tabs.length > 1 && (
        <div className="detail-tabs" role="tablist" aria-label="Trace detail">
          {tabs.map((t) => (
            <button key={t.id} type="button" role="tab" aria-selected={t.id === shown} className={t.id === shown ? "detail-tab is-selected" : "detail-tab"} onClick={() => setTab(t.id)}>
              {t.label}
            </button>
          ))}
        </div>
      )}
      <div className="detail-body">
        {shown === "steps" && (
          <>
            {isLive(trace) && trace.answer !== null && (
              <div className="answer-box">
                <h4>Answer as shown</h4>
                <p className="trace-text">{trace.answer}</p>
              </div>
            )}
            <StepList steps={trace.steps} position={playback.position} byId={byId} onPick={playback.goTo} />
          </>
        )}
        {isLive(trace) && shown === "guardrails" && <Guardrails items={trace.guardrails} entry={trace.entry} activeNode={activeNode} byId={byId} />}
        {isLive(trace) && shown === "cost" && <CostAndSpeed trace={trace} />}
      </div>
    </div>
  );
}
