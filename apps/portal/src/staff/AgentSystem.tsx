// OPS-1: the "Agent system" view (docs/design/staff/staff-01-agent-system.png and staff-02-agent-system-traces.png):
// one compact SVG. The nodes and edges are what the gateway generates from the tool scopes and the
// model constants; each box and each elbow route is the layout table's (layout.json, measured from
// the reference). Nothing here names an agent, a tool or a model. The sample traces are sample data.
//
// OPS-1 part 2 (decision 0029): with the demo store, boxes light as each live request reaches them
// (the gateway's stream). One "Inspect a trace" panel lists the recorded traces and the samples in
// two tabs (docs/design/staff/part2-mockup 01, 02); a selected trace replaces the list with its
// detail (03-08), and replays on the map at a chosen speed from the player bar under the map (04),
// which is kept on screen with the map while it plays.
import { useCallback, useEffect, useRef, useState } from "react";
import { KIND_LABEL } from "./format";
import { type Box, chipWidth, edgeKey, LANE_TITLES, MCP_BAR, MIN_WIDTH, nodeText, pathOf, ROUTES, SEPARATORS, SLOTS, TYPE, VIEW_BOX } from "./mapLayout";
import { OutcomePill, SampleBadge } from "./parts";
import { usePlayback } from "./playback";
import { fetchTraces, openStream } from "./staffApi";
import { LiveOutcome, PlayerBar, servedNote, TraceDetail } from "./TraceDetail";
import type { AgentMap, LiveTrace, MapEdge, MapNode, SampleTrace, StreamItem, SystemView, TracesView } from "./types";

/** How long a box stays lit after a live step reaches it. */
export const FLASH_MS = 1500;

const CHIP: Record<MapNode["kind"], string | null> = {
  entry: null,
  ai: null,
  mcp: "MCP",
  code: "Code",
  fake: "Fake",
  eval: null,
  end: null,
};

/** Lit, dimmed, or neither: only a selected trace dims anything. `active` is the step playing now. */
type Light = "active" | "lit" | "dim" | null;

const lightClass = (light: Light) => (light === "active" ? " is-lit is-active" : light === "lit" ? " is-lit" : light === "dim" ? " is-dim" : "");


function Lines({ lines, x, y, size, step, className }: { lines: string[]; x: number; y: number; size: number; step: number; className: string }) {
  return (
    <text className={className} x={x} y={y} fontSize={size}>
      {lines.map((line, i) => (
        <tspan key={i} x={x} dy={i === 0 ? 0 : step}>
          {line}
        </tspan>
      ))}
    </text>
  );
}

export function chipLabels(node: MapNode): string[] {
  return [...node.models.map((m) => `AI · ${m}`), ...(CHIP[node.kind] ? [CHIP[node.kind]!] : [])];
}

function Chips({ node, box, y, right }: { node: MapNode; box: Box; y: number; right: boolean }) {
  const labels = chipLabels(node);
  const widths = labels.map(chipWidth);
  const row = widths.reduce((sum, w) => sum + w + 6, -6);
  const left = right ? box.x + box.w - TYPE.pad - row : box.x + TYPE.pad + (node.kind === "mcp" ? MCP_BAR : 0);
  const xs = widths.map((_, i) => left + widths.slice(0, i).reduce((sum, w) => sum + w + 6, 0));
  return (
    <>
      {labels.map((label, i) => (
        <g key={label} className={`map-chip map-chip-${label.startsWith("AI") ? "ai" : node.kind}`}>
          <rect x={xs[i]} y={y} width={widths[i]} height={TYPE.chipHeight} rx={2} />
          <text x={xs[i]! + widths[i]! / 2} y={y + 13} fontSize={TYPE.chip} textAnchor="middle">
            {label}
          </text>
        </g>
      ))}
    </>
  );
}

function Node({ node, box, light }: { node: MapNode; box: Box; light: Light }) {
  const t = nodeText(node, box);
  const names = node.tools.length > 0 ? t.tools.length - node.collapsed.length : 0;
  return (
    <g className={`map-node map-node-${node.kind}${lightClass(light)}`} data-node={node.id} aria-current={light === "active" || light === "lit" ? "step" : undefined}>
      <rect className="map-node-box" x={box.x} y={box.y} width={box.w} height={box.h} />
      {node.kind === "mcp" && <rect className="map-node-bar" x={box.x} y={box.y} width={MCP_BAR} height={box.h} />}
      <Lines className={node.kind === "mcp" ? "map-node-title is-mono" : "map-node-title"} lines={t.title} x={t.x} y={t.titleY} size={t.titleSize} step={t.titleSize + 3} />
      {t.sub.length > 0 && <Lines className="map-node-sub" lines={t.sub} x={t.x} y={t.subY} size={TYPE.description} step={TYPE.description + 3} />}
      {t.tools.length > 0 && (
        <text className="map-node-tools" x={t.x} y={t.toolsY} fontSize={TYPE.tools}>
          {t.tools.slice(0, names).map((line, i) => (
            <tspan key={i} x={t.x} dy={i === 0 ? 0 : TYPE.tools + 3}>
              {line}
            </tspan>
          ))}
          {node.collapsed.map((group, i) => (
            <tspan key={group.label} className="map-node-more" x={t.x} dy={names === 0 && i === 0 ? 0 : TYPE.tools + 3}>
              <title>{group.tools.join(", ")}</title>+ {group.label}
            </tspan>
          ))}
        </text>
      )}
      <Chips node={node} box={box} y={t.chipY} right={t.chipsRight} />
    </g>
  );
}

/** A label shared by several edges from one source ("code port") is drawn once, where the layout
 * table gives it a place; every edge keeps its label as its line's tooltip. */
function visibleLabels(edges: readonly MapEdge[]): Set<string> {
  const shown = new Set<string>();
  const groups = new Set<string>();
  for (const edge of edges) {
    if (!edge.label || !ROUTES[edgeKey(edge)]?.label) continue;
    const group = `${edge.from}|${edge.label}`;
    if (groups.has(group)) continue;
    groups.add(group);
    shown.add(edgeKey(edge));
  }
  return shown;
}

function Canvas({ map, lit, active = null }: { map: AgentMap; lit: Set<string> | null; active?: string | null }) {
  const [width, height] = VIEW_BOX;
  const byId = new Map(map.nodes.map((n) => [n.id, n]));
  const labelled = visibleLabels(map.edges);
  const nodeLight = (id: string): Light => (lit === null ? null : id === active ? "active" : lit.has(id) ? "lit" : "dim");
  const edgeLight = (e: MapEdge): Light => (lit === null ? null : lit.has(e.from) && lit.has(e.to) ? "lit" : "dim");
  return (
    <>
      <svg className="map-svg" viewBox={`0 0 ${width} ${height}`} width="100%" style={{ minWidth: MIN_WIDTH }} role="img" aria-label="Agent system map">
        <defs>
          <marker id="map-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" />
          </marker>
        </defs>
        {SEPARATORS.map((y) => (
          <line key={y} className="map-separator" x1={0} x2={width} y1={y} y2={y} />
        ))}
        {LANE_TITLES.map((t) => (
          <text key={t.text} className="map-lane-title" x={t.x} y={t.y} fontSize={TYPE.description}>
            {t.text}
          </text>
        ))}
        {map.edges.map((edge) => {
          const key = edgeKey(edge);
          const route = ROUTES[key];
          if (!route) return null;
          return (
            <g key={key} className={`map-edge${lightClass(edgeLight(edge))}`} data-edge={key}>
              <title>
                {byId.get(edge.from)?.title ?? edge.from} → {byId.get(edge.to)?.title ?? edge.to}
                {edge.label ? ` (${edge.label})` : ""}
              </title>
              <path d={pathOf(route.points)} fill="none" strokeDasharray={edge.dashed ? "5 4" : undefined} markerEnd="url(#map-arrow)" />
              {edge.label && route.label && labelled.has(key) && (
                <text className="map-edge-label" x={route.label.x} y={route.label.y} textAnchor={route.label.anchor} fontSize={TYPE.tools}>
                  {edge.label}
                </text>
              )}
            </g>
          );
        })}
        {map.nodes.map((node) => {
          const box = SLOTS[node.id];
          return box ? <Node key={node.id} node={node} box={box} light={nodeLight(node.id)} /> : null;
        })}
      </svg>
      <ul className="visually-hidden" aria-label="Connections">
        {map.edges.map((edge) => (
          <li key={edgeKey(edge)}>
            {byId.get(edge.from)?.title ?? edge.from} → {byId.get(edge.to)?.title ?? edge.to}
            {edge.label ? ` (${edge.label})` : ""}
          </li>
        ))}
      </ul>
    </>
  );
}

export function Legend({ kinds }: { kinds: AgentMap["legend"] }) {
  return (
    <ul className="legend" aria-label="Legend">
      {kinds.map((kind) => (
        <li key={kind}>
          <span className={`legend-key legend-key-${kind}`} aria-hidden="true" />
          {KIND_LABEL[kind]}
        </li>
      ))}
    </ul>
  );
}

function TraceCard({ trace, selected, onSelect }: { trace: SampleTrace | LiveTrace; selected: boolean; onSelect: () => void }) {
  return (
    <button type="button" className={selected ? "trace-card is-selected" : "trace-card"} aria-pressed={selected} onClick={onSelect}>
      <span className="trace-card-head">
        <span className="trace-kind">{trace.kind}</span>
        <span className="trace-pills">
          {trace.no_ai && <span className="pill pill-strong">No AI on this path</span>}
          {trace.sample ? <OutcomePill outcome={trace.outcome} /> : <LiveOutcome trace={trace} />}
        </span>
      </span>
      <span className="trace-title">{trace.title}</span>
      <span className="trace-meta">{[...trace.refs, `${trace.steps.length} steps`].join(" · ")}</span>
    </button>
  );
}

type Selected = { live: boolean; id: string } | null;

/** The live view: recorded traces, refreshed when one ends, and the boxes lit by each live step. */
function useLive(): { traces: TracesView | null; flash: Set<string>; streaming: boolean } {
  const [traces, setTraces] = useState<TracesView | null>(null);
  const [flash, setFlash] = useState<Set<string>>(() => new Set());
  const [streaming, setStreaming] = useState(false);
  const timers = useRef<ReturnType<typeof setTimeout>[]>([]);

  const refresh = useCallback(() => {
    void fetchTraces().then((next) => {
      if (next !== null) setTraces(next);
    });
  }, []);

  useEffect(() => {
    let alive = true;
    let close = () => {};
    void fetchTraces().then((next) => {
      if (!alive || next === null) return;
      setTraces(next);
      if (!next.available || typeof EventSource === "undefined") return;
      setStreaming(true);
      close = openStream({
        onItems: (items: StreamItem[]) => {
          const nodes = items.flatMap((item) => (item.step ? [item.step.node] : []));
          if (nodes.length > 0) {
            setFlash((now) => new Set([...now, ...nodes]));
            const timer = setTimeout(() => {
              setFlash((now) => {
                const next = new Set(now);
                for (const node of nodes) next.delete(node);
                return next;
              });
            }, FLASH_MS);
            timers.current.push(timer);
          }
          if (items.some((item) => item.kind === "end")) refresh();
        },
        onClosed: () => setStreaming(false),
      });
    });
    const pending = timers.current;
    return () => {
      alive = false;
      close();
      for (const timer of pending) clearTimeout(timer);
    };
  }, [refresh]);

  return { traces, flash, streaming };
}

type ListTab = "recorded" | "sample";

function Body({
  view,
  live,
  selected,
  onSelect,
}: {
  view: SystemView;
  live: ReturnType<typeof useLive>;
  selected: Selected;
  onSelect: (next: Selected) => void;
}) {
  const { map, traces } = view;
  const byId = new Map(map.nodes.map((node) => [node.id, node]));
  const available = live.traces?.available === true;
  const recorded = available ? live.traces!.traces : [];
  const trace: SampleTrace | LiveTrace | null =
    selected === null ? null : selected.live ? (recorded.find((t) => t.id === selected.id) ?? null) : (traces.find((t) => t.id === selected.id) ?? null);
  const [chosen, setChosen] = useState<ListTab | null>(null);
  const tab: ListTab = trace !== null ? (trace.sample ? "sample" : "recorded") : available ? (chosen ?? "recorded") : "sample";
  const stage = useRef<HTMLDivElement>(null);

  const steps = trace?.steps ?? [];
  const traceKey = trace === null ? null : `${trace.sample ? "sample" : "live"}:${trace.id}`;
  const playback = usePlayback(steps, traceKey);
  const shown = trace === null ? [] : steps.slice(0, playback.position + 1);
  const lit = trace !== null ? new Set(shown.map((step) => step.node)) : live.flash.size > 0 ? live.flash : null;
  const active = trace !== null && playback.position >= 0 ? (steps[playback.position]?.node ?? null) : null;
  const pick = (next: Selected) => onSelect(selected !== null && next !== null && selected.live === next.live && selected.id === next.id ? null : next);
  // Keep the map and the player on screen together while a trace plays.
  const keepInView = () => stage.current?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });

  const list =
    tab === "recorded" ? (
      <section className="trace-tab" aria-label="Recorded requests">
        <p className="muted trace-tab-note">
          Requests to this demo, newest first, from the demo store.{" "}
          {servedNote(recorded)}
        </p>
        {trace !== null ? (
          <TraceDetail key={traceKey} trace={trace} playback={playback} byId={byId} onBack={() => onSelect(null)} />
        ) : recorded.length === 0 ? (
          <p className="trace-hint">Nothing recorded yet. Ask the assistant a question, press Talk to a person, or Pay (demo), and it appears here.</p>
        ) : (
          <div className="trace-rows">
            {recorded.map((t) => (
              <TraceCard key={t.id} trace={t} selected={false} onSelect={() => pick({ live: true, id: t.id })} />
            ))}
          </div>
        )}
      </section>
    ) : (
      <section className="trace-tab" aria-label="Trace one action">
        <p className="muted trace-tab-note">
          Trace one action <SampleBadge />: pick a representative scenario to replay on the architecture map.
        </p>
        {trace !== null ? (
          <TraceDetail key={traceKey} trace={trace} playback={playback} byId={byId} onBack={() => onSelect(null)} />
        ) : (
          <div className="trace-rows">
            {traces.map((t) => (
              <TraceCard key={t.id} trace={t} selected={false} onSelect={() => pick({ live: false, id: t.id })} />
            ))}
          </div>
        )}
      </section>
    );

  return (
    <>
      <header className="view-head">
        <div>
          <h1>Agent system</h1>
          <p className="muted">Read-only architecture: AI agents, MCP servers, deterministic code and fake services, generated from the code.</p>
        </div>
      </header>
      <div className={trace ? "map is-tracing" : "map"} ref={stage}>
        <div className="map-legend-bar">
          <Legend kinds={map.legend} />
          {live.streaming && (
            <span className="pill pill-strong live-pill" role="status">
              Live
            </span>
          )}
          {trace ? (
            <button type="button" className="btn btn-outline" onClick={() => onSelect(null)}>
              Full architecture
            </button>
          ) : (
            <span className="muted">Full architecture</span>
          )}
        </div>
        <div className="map-scroll">
          <Canvas map={map} lit={lit} active={active} />
        </div>
        {trace && <PlayerBar steps={steps} playback={playback} byId={byId} onDismiss={() => onSelect(null)} onPlay={keepInView} />}
      </div>
      <p className="callout">Money and stock are decided by code, never by a model.</p>
      <section className="traces inspect" aria-label="Inspect a trace">
        <div className="inspect-head">
          <h2>Inspect a trace</h2>
          <div className="segmented inspect-tabs" role="tablist" aria-label="Trace lists">
            {available && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "recorded"}
                onClick={() => {
                  setChosen("recorded");
                  if (trace?.sample) onSelect(null);
                }}
              >
                Recorded ({recorded.length})
              </button>
            )}
            <button
              type="button"
              role="tab"
              aria-selected={tab === "sample"}
              onClick={() => {
                setChosen("sample");
                if (trace && !trace.sample) onSelect(null);
              }}
            >
              Sample data ({traces.length})
            </button>
          </div>
        </div>
        {list}
        {trace === null && tab === "sample" && <p className="trace-hint">Select an action above to highlight its path on the diagram, replay it step by step and inspect it.</p>}
      </section>
    </>
  );
}

export function AgentSystem({ view }: { view: SystemView }) {
  const [selected, setSelected] = useState<Selected>(null);
  const live = useLive();
  return <Body view={view} live={live} selected={selected} onSelect={setSelected} />;
}
