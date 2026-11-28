import type { ReactNode } from "react";

// Row #36, items 3 and 4: the assistant's answer as a safe subset of markdown, built as React nodes
// only: bold (`**…**`), bullet and numbered lists, and blank-line paragraphs. Nothing is ever parsed
// as HTML (no innerHTML anywhere: eslint bans it), so `<img onerror=…>` in an answer stays text.
// Citation markers become small numbered buttons, one number per cited source in order of first
// use; a marker the gateway did not cite stays exactly as streamed.

const MARKER = /\[([^[\]]+)\]/g;
const BOLD = /\*\*([^*\n]+?)\*\*/g;
const LIST_ITEM = /^\s*(?:([-*+])|(\d{1,3})[.)])\s+(.*)$/;

// A group's parts, as the server reads them (`output_check.citation_parts`, row #30, M1).
export const citationParts = (group: string) =>
  group
    .split(/[,;]/)
    .map((id) => id.trim())
    .filter((id) => id !== "");

export type Citations = {
  cited: ReadonlySet<string>;
  /** The number shown for a cited source ID; the same number for every marker of that source. */
  number: (id: string) => number;
  onCite: (id: string) => void;
};

/** One number per distinct cited source, in order of first use in `answer`. Products count once,
 * whichever variant of them was cited (`sourceKey`). */
export function numbering(answer: string, cited: ReadonlySet<string>, sourceKey: (id: string) => string) {
  const order = new Map<string, number>();
  for (const match of answer.matchAll(MARKER)) {
    for (const id of citationParts(match[1] ?? "")) {
      if (!cited.has(id)) continue;
      const key = sourceKey(id);
      if (!order.has(key)) order.set(key, order.size + 1);
    }
  }
  return (id: string) => order.get(sourceKey(id)) ?? 0;
}

/** A cited marker becomes one superscript of numbers, "1" or "1,2" for a group, each a button to
 * its source; a part of the group that was not cited stays as text after it, in brackets, so nothing
 * the model wrote is hidden but the cited IDs themselves. */
function markers(text: string, key: string, citations: Citations): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(MARKER)) {
    const parts = citationParts(match[1] ?? "");
    const shown = parts.filter((id) => citations.cited.has(id));
    if (shown.length === 0) continue;
    const rest = parts.filter((id) => !citations.cited.has(id));
    out.push(text.slice(last, match.index));
    const buttons: ReactNode[] = [];
    shown.forEach((id, n) => {
      const number = citations.number(id);
      if (n > 0) buttons.push(",");
      buttons.push(
        <button
          key={n}
          type="button"
          className="cite-link"
          aria-label={`Source ${number}`}
          data-source={id}
          onClick={() => citations.onCite(id)}
        >
          {number}
        </button>,
      );
    });
    out.push(
      <sup key={`${key}-${match.index}`} className="cite">
        {buttons}
      </sup>,
    );
    if (rest.length > 0) out.push(` [${rest.join(", ")}]`);
    last = match.index + match[0].length;
  }
  out.push(text.slice(last));
  return out;
}

function inline(text: string, key: string, citations: Citations): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(BOLD)) {
    out.push(...markers(text.slice(last, match.index), `${key}-t${last}`, citations));
    out.push(<strong key={`${key}-b${match.index}`}>{markers(match[1] ?? "", `${key}-s${match.index}`, citations)}</strong>);
    last = match.index + match[0].length;
  }
  out.push(...markers(text.slice(last), `${key}-t${last}`, citations));
  return out;
}

/** The answer as paragraphs and lists. Within a blank-line block, each run of list lines is a list
 * and each run of other lines a paragraph whose single line breaks are kept (`pre-wrap`). */
export function AnswerText({ text, citations }: { text: string; citations: Citations }) {
  const out: ReactNode[] = [];
  text.split(/\n[ \t]*\n/).forEach((block, b) => {
    const lines = block.split("\n").filter((line) => line.trim() !== "");
    let run: { list: boolean; lines: string[] } | null = null;
    const runs: { list: boolean; lines: string[] }[] = [];
    for (const line of lines) {
      const list = LIST_ITEM.test(line);
      if (run === null || run.list !== list) {
        run = { list, lines: [] };
        runs.push(run);
      }
      run.lines.push(line);
    }
    runs.forEach((each, r) => {
      const key = `${b}-${r}`;
      if (!each.list) {
        out.push(<p key={key}>{inline(each.lines.join("\n"), key, citations)}</p>);
        return;
      }
      const items = each.lines.map((line) => LIST_ITEM.exec(line));
      const children = items.map((item, n) => <li key={n}>{inline(item?.[3] ?? "", `${key}-${n}`, citations)}</li>);
      out.push(items[0]?.[2] !== undefined ? <ol key={key}>{children}</ol> : <ul key={key}>{children}</ul>);
    });
  });
  return <>{out}</>;
}
