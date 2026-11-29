import { useLayoutEffect, useRef, useState } from "react";

/** Row #36 PR 2 (the user, 2026-11-29): how close to the bottom still counts as at the bottom. */
export const NEAR_BOTTOM_PX = 80;

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function scrollToEnd(box: HTMLElement) {
  const top = box.scrollHeight;
  if (typeof box.scrollTo === "function") box.scrollTo({ top, behavior: prefersReducedMotion() ? "auto" : "smooth" });
  else box.scrollTop = top;
}

/** Keeps a scrolling box at its latest content while the reader is at or near its bottom.
 *
 * `version` changes whenever content is added (a token, a turn, a card, a notice). The box then
 * scrolls to its end, but only if the reader was within `NEAR_BOTTOM_PX` of it. Only a scroll up away
 * from the bottom unpins it, so a smooth scroll's own movement never does. Reduced motion: no smooth
 * scrolling. `away` says the reader has scrolled up, for a "Jump to latest" button; `jump` goes back. */
export function useStickToLatest(version: string) {
  const ref = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const lastTop = useRef(0);
  const [away, setAway] = useState(false);

  function onScroll() {
    const box = ref.current;
    if (!box) return;
    const near = box.scrollHeight - box.scrollTop - box.clientHeight <= NEAR_BOTTOM_PX;
    const up = box.scrollTop < lastTop.current;
    lastTop.current = box.scrollTop;
    if (near) {
      pinned.current = true;
      setAway(false);
    } else if (up) {
      pinned.current = false;
      setAway(true);
    }
  }

  useLayoutEffect(() => {
    const box = ref.current;
    if (!box || !pinned.current) return;
    scrollToEnd(box);
    lastTop.current = box.scrollTop;
  }, [version]);

  function jump() {
    const box = ref.current;
    if (!box) return;
    pinned.current = true;
    setAway(false);
    scrollToEnd(box);
    lastTop.current = box.scrollTop;
  }

  return { ref, onScroll, away, jump };
}
